"""Transcrição com Whisper (faster-whisper) e montagem de legendas sincronizadas.

Por que fica sincronizado:
- o VAD (detector de voz) corta música e silêncio antes do Whisper, o que evita
  tempos "esticados" e alucinações;
- pedimos o tempo de CADA PALAVRA (word_timestamps) e montamos as legendas a partir
  delas, cortando nas pausas reais da fala, e não em blocos de 30 s.
"""
import importlib.util
import os
import re
import time

# Frases que o Whisper costuma "inventar" em silêncio ou música (ajuste no config).
ALUCINACOES_PADRAO = [
    "시청해주셔서 감사합니다", "시청해 주셔서 감사합니다", "구독과 좋아요", "자막 제공",
    "MBC 뉴스", "thanks for watching", "thank you for watching", "please subscribe",
    "subtitles by", "legendas pela comunidade", "obrigado por assistir",
]

FIM_DE_FRASE = (".", "?", "!", "…", "。", "？", "！")
PAUSA_LEVE = (",", "、", "，", ";", ":")


# ------------------------------------------------------------------ Whisper

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")  # aviso inofensivo no Windows


def carregar_audio(caminho, taxa=16000):
    """Extrai o áudio com o ffmpeg (mono, 16 kHz) direto para a memória.

    Não usamos o leitor interno do faster-whisper porque versões novas do PyAV
    quebraram a compatibilidade com ele (erro "metadata_errors")."""
    import shutil
    import subprocess

    import numpy as np

    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg não encontrado; ele é necessário para ler o áudio do vídeo.")
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(caminho),
           "-vn", "-ac", "1", "-ar", str(taxa), "-f", "s16le", "-"]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg não conseguiu ler o áudio: {r.stderr.decode(errors='ignore')[:300]}")
    return np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768.0

def _preparar_cuda_windows():
    """No Windows, as DLLs do CUDA instaladas pelo pip (nvidia-cublas-cu12, nvidia-cudnn-cu12)
    não entram no caminho de busca sozinhas. Adicionamos as pastas delas aqui."""
    if os.name != "nt":
        return
    for pacote in ("nvidia.cublas", "nvidia.cudnn"):
        try:
            spec = importlib.util.find_spec(pacote)
        except ModuleNotFoundError:
            continue
        for base in (spec.submodule_search_locations or []) if spec else []:
            pasta_bin = os.path.join(base, "bin")
            if os.path.isdir(pasta_bin):
                os.add_dll_directory(pasta_bin)
                os.environ["PATH"] = pasta_bin + os.pathsep + os.environ.get("PATH", "")


def carregar_modelo(nome, dispositivo="auto", precisao="auto"):
    _preparar_cuda_windows()
    from faster_whisper import WhisperModel

    tentativas = []
    if dispositivo in ("auto", "cuda"):
        tentativas.append(("cuda", "int8_float16" if precisao == "auto" else precisao))
    if dispositivo in ("auto", "cpu"):
        tentativas.append(("cpu", "int8" if precisao == "auto" else precisao))
    ultimo = None
    for disp, prec in tentativas:
        try:
            modelo = WhisperModel(nome, device=disp, compute_type=prec)
            return modelo, disp, prec
        except Exception as e:  # CUDA/cuDNN ausente, falta de VRAM...
            ultimo = e
            print(f"  Não deu para usar {disp} ({prec}): {str(e)[:150]}")
    raise RuntimeError(f"Não consegui carregar o Whisper: {ultimo}")


def transcrever_palavras(modelo, audio, idioma=None, cfg=None, dicas=None):
    """Roda o Whisper e devolve (palavras, info). palavras: [{inicio, fim, texto, prob}] em ms."""
    cfg = cfg or {}
    segmentos, info = modelo.transcribe(
        audio,
        language=idioma,                     # None = detecta sozinho
        task="transcribe",
        beam_size=cfg.get("beam_size", 5),
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={
            "min_silence_duration_ms": cfg.get("vad_silencio_min_ms", 400),
            "speech_pad_ms": cfg.get("vad_margem_ms", 200),
        },
        condition_on_previous_text=False,    # evita repetir frases em loop
        no_speech_threshold=0.6,
        log_prob_threshold=-1.0,
        compression_ratio_threshold=2.4,
        hallucination_silence_threshold=cfg.get("silencio_alucinacao_s", 2.0),
        initial_prompt=dicas or None,        # nomes próprios ajudam muito
    )
    duracao = info.duration or 1
    palavras = []
    ultimo_print = 0
    for seg in segmentos:
        if seg.no_speech_prob > 0.8 and seg.avg_logprob < -0.8:
            continue  # quase certeza de que não é fala
        for w in seg.words or []:
            txt = w.word
            if not txt.strip():
                continue
            palavras.append({"inicio": int(w.start * 1000), "fim": int(w.end * 1000),
                             "texto": txt, "prob": round(w.probability, 3)})
        if time.time() - ultimo_print > 5:
            print(f"    {seg.end / duracao * 100:5.1f}%  ({_hms(seg.end)} de {_hms(duracao)})")
            ultimo_print = time.time()
    return palavras, info


def _hms(seg):
    seg = int(seg)
    return f"{seg // 3600:02d}:{seg % 3600 // 60:02d}:{seg % 60:02d}"


# ------------------------------------------------------- limpeza das palavras

def corrigir_palavras_esticadas(palavras, max_ms_por_letra=180, minimo_ms=250):
    """O Whisper às vezes faz a 1ª palavra depois de um silêncio "começar" cedo demais.
    Se uma palavra curta dura muito, puxamos o início dela para perto do fim."""
    for w in palavras:
        letras = len(w["texto"].strip())
        limite = max(minimo_ms, letras * max_ms_por_letra)
        if w["fim"] - w["inicio"] > limite * 2:
            w["inicio"] = w["fim"] - limite
    return palavras


def remover_alucinacoes(palavras, frases):
    """Tira trechos conhecidos de alucinação e repetições em loop."""
    if not palavras:
        return palavras
    # compara sem espaços, porque o Whisper varia o espaçamento ("시청해 주셔서")
    pedacos = [re.sub(r"\s+", "", w["texto"]).lower() for w in palavras]
    texto = "".join(pedacos)
    remover = set()
    for frase in frases:
        f = re.sub(r"\s+", "", frase).lower()
        if not f:
            continue
        pos = texto.find(f)
        while pos != -1:
            acum = 0
            for i, p in enumerate(pedacos):
                if acum + len(p) > pos and acum < pos + len(f):
                    remover.add(i)
                acum += len(p)
            pos = texto.find(f, pos + len(f))
    limpas = [w for i, w in enumerate(palavras) if i not in remover]

    # a mesma palavra mais de 3 vezes seguidas é loop do Whisper: mantém 3
    saida, rep = [], 0
    for w in limpas:
        chave = re.sub(r"[\s,.!?]+", "", w["texto"]).lower()
        if saida and re.sub(r"[\s,.!?]+", "", saida[-1]["texto"]).lower() == chave:
            rep += 1
        else:
            rep = 0
        if rep >= 3:
            continue
        saida.append(w)
    return saida


# --------------------------------------------------- montagem das legendas

def _juntar(ws):
    return re.sub(r"\s+", " ", "".join(w["texto"] for w in ws)).strip()


def montar_legendas(palavras, cfg):
    """Agrupa palavras em legendas respeitando pausas, pontuação, tamanho e duração."""
    max_chars = cfg.get("max_linhas", 2) * cfg.get("max_caracteres_linha", 42)
    max_dur = cfg.get("duracao_max_ms", 6000)
    pausa_corte = cfg.get("pausa_corte_ms", 600)
    min_chars_frase = cfg.get("min_caracteres_para_cortar_na_pontuacao", 8)

    legendas, atual = [], []
    for w in palavras:
        if atual:
            anterior = atual[-1]
            texto_atual = _juntar(atual)
            candidato = _juntar(atual + [w])
            fim_frase = anterior["texto"].strip().endswith(FIM_DE_FRASE)
            pausa_leve = anterior["texto"].strip().endswith(PAUSA_LEVE)
            cortar = (
                w["inicio"] - anterior["fim"] >= pausa_corte
                or len(candidato) > max_chars
                or w["fim"] - atual[0]["inicio"] > max_dur
                or (fim_frase and len(texto_atual) >= min_chars_frase)
                or (pausa_leve and len(texto_atual) >= max_chars * 0.6)
            )
            if cortar:
                legendas.append(atual)
                atual = []
        atual.append(w)
    if atual:
        legendas.append(atual)

    # evita "órfãs": legenda de 1 palavra curta grudada na anterior sem pausa
    juntas = []
    for grupo in legendas:
        if (juntas and len(_juntar(grupo)) <= 4
                and grupo[0]["inicio"] - juntas[-1][-1]["fim"] < 300
                and len(_juntar(juntas[-1] + grupo)) <= max_chars):
            juntas[-1] = juntas[-1] + grupo
        else:
            juntas.append(grupo)
    return juntas


def tempos_das_legendas(grupos, cfg):
    """Converte grupos de palavras em (inicio, fim, texto) com folgas de leitura."""
    folga_fim = cfg.get("folga_fim_ms", 250)
    duracao_min = cfg.get("duracao_min_ms", 1000)
    intervalo = cfg.get("intervalo_min_ms", 80)
    saida = []
    for i, g in enumerate(grupos):
        ini, fim = g[0]["inicio"], g[-1]["fim"] + folga_fim
        if fim - ini < duracao_min:
            fim = ini + duracao_min
        if i + 1 < len(grupos):
            prox = grupos[i + 1][0]["inicio"]
            fim = min(fim, prox - intervalo)
            fim = max(fim, g[-1]["fim"])  # nunca corta antes da última palavra acabar
        saida.append({"inicio": ini, "fim": fim, "texto": _juntar(g),
                      "prob_min": min(w["prob"] for w in g)})
    return saida
