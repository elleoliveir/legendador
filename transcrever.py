#!/usr/bin/env python3
"""Gera legenda sincronizada a partir do áudio do vídeo (Whisper local).

Exemplos:
  python transcrever.py --video entrada/ep01.mkv --idioma ko
  python transcrever.py --video entrada/ep01.mkv --idioma ko --dicas "Kim Ji-won, Seul, Hanbit" --corrigir
  python transcrever.py --video entrada/ep01.mkv --idioma ko --traduzir --modo soft
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import pysubs2

from nucleo import transcricao as tr
from nucleo.qa import quebrar_linhas
from nucleo.util import carregar_env, terminal_utf8

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))
from traduzir import ler_yaml, ms  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Gera legenda sincronizada a partir do áudio.")
    ap.add_argument("--video", required=True, help="vídeo ou áudio (mkv, mp4, mp3, wav...)")
    ap.add_argument("--idioma", help="idioma falado: ko, en, pt... (padrão: o do config; 'auto' detecta)")
    ap.add_argument("--modelo", help="modelo Whisper (padrão: o do config)")
    ap.add_argument("--dispositivo", choices=["auto", "cuda", "cpu"])
    ap.add_argument("--dicas", help="nomes próprios/termos do vídeo, separados por vírgula")
    ap.add_argument("--corrigir", action="store_true", help="passa a transcrição por um agente corretor")
    ap.add_argument("--traduzir", action="store_true", help="em seguida, traduz para PT-BR")
    ap.add_argument("--modo", choices=["soft", "hard", "nenhum"], help="repassado ao tradutor")
    ap.add_argument("--nome", help="nome do episódio (padrão: nome do vídeo)")
    ap.add_argument("--refazer", action="store_true", help="ignora a transcrição salva e roda o Whisper de novo")
    ap.add_argument("--config", default=str(RAIZ / "config.yaml"))
    args = ap.parse_args()

    carregar_env(RAIZ / ".env")
    cfg = ler_yaml(args.config)
    tcfg = cfg.get("transcricao", {})
    qa_cfg = cfg["qa"]
    mcfg = {**tcfg, **qa_cfg}

    idioma = args.idioma or tcfg.get("idioma", "ko")
    idioma_whisper = None if idioma == "auto" else idioma
    nome = args.nome or Path(args.video).stem
    pasta_trab = RAIZ / "trabalho" / nome
    pasta_trab.mkdir(parents=True, exist_ok=True)
    pasta_saida = RAIZ / "saida"
    pasta_saida.mkdir(exist_ok=True)
    dicas = args.dicas or tcfg.get("dicas", "")

    # 1. Whisper (o resultado fica salvo: mudar o corte das legendas não exige transcrever de novo)
    arq_palavras = pasta_trab / f"palavras.{idioma}.json"
    t0 = time.time()
    if arq_palavras.exists() and not args.refazer:
        dados = json.loads(arq_palavras.read_text(encoding="utf-8"))
        palavras, idioma = dados["palavras"], dados["idioma"]
        print(f"1. Usando transcrição salva ({len(palavras)} palavras). Use --refazer para rodar de novo.")
    else:
        modelo_nome = args.modelo or tcfg.get("modelo", "large-v3-turbo")
        print(f"1. Carregando Whisper {modelo_nome}...")
        modelo, disp, prec = tr.carregar_modelo(modelo_nome, args.dispositivo or tcfg.get("dispositivo", "auto"),
                                                tcfg.get("precisao", "auto"))
        print("   Extraindo o áudio...")
        audio = tr.carregar_audio(args.video)
        print(f"   Rodando em {disp} ({prec}). Transcrevendo {len(audio) / 16000 / 60:.1f} min de áudio...")
        try:
            palavras, info = tr.transcrever_palavras(modelo, audio, idioma_whisper, tcfg, dicas)
        except Exception as e:
            if disp != "cuda":
                raise
            # no Windows, falta de cuDNN/cuBLAS só aparece aqui; tenta de novo na CPU
            print(f"   A GPU falhou ({str(e)[:150]}). Tentando na CPU (mais lento)...")
            modelo, disp, prec = tr.carregar_modelo(modelo_nome, "cpu", "auto")
            palavras, info = tr.transcrever_palavras(modelo, audio, idioma_whisper, tcfg, dicas)
        if idioma == "auto":
            idioma = info.language
            print(f"   Idioma detectado: {idioma} ({info.language_probability:.0%})")
            arq_palavras = pasta_trab / f"palavras.{idioma}.json"
        arq_palavras.write_text(json.dumps({"idioma": idioma, "palavras": palavras}, ensure_ascii=False),
                                encoding="utf-8")
        print(f"   {len(palavras)} palavras em {time.time() - t0:.0f}s.")

    # 2. Limpeza e montagem das legendas
    palavras = tr.remover_alucinacoes(palavras, tcfg.get("alucinacoes", tr.ALUCINACOES_PADRAO))
    palavras = tr.corrigir_palavras_esticadas(palavras)
    grupos = tr.montar_legendas(palavras, mcfg)
    legendas = tr.tempos_das_legendas(grupos, mcfg)
    for i, leg in enumerate(legendas):
        leg["id"] = i + 1
    print(f"2. {len(legendas)} legendas montadas a partir das pausas da fala.")

    # 3. Corretor (opcional)
    corrigir = args.corrigir or tcfg.get("corrigir", False)
    if corrigir:
        from nucleo.agentes import corretor_transcricao
        from nucleo.llm import criar_cliente
        estado_arq = pasta_trab / f"correcao.{idioma}.json"
        estado = json.loads(estado_arq.read_text(encoding="utf-8")) if estado_arq.exists() else {}
        # se a montagem mudou (config diferente), a correção salva não vale mais
        assinatura = [leg["texto"] for leg in legendas]
        if estado.get("assinatura") != assinatura:
            estado = {"assinatura": assinatura}

        def salvar():
            estado_arq.write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")

        ccfg = cfg.get("corretor") or cfg["revisor"]
        print("3. Corrigindo erros de reconhecimento...")
        corr = corretor_transcricao(criar_cliente(ccfg), legendas, idioma, estado, salvar, dicas,
                                    tamanho_lote=ccfg.get("tamanho_lote", 30))
        for leg in legendas:
            novo = corr.get(str(leg["id"]))
            if novo and novo != leg["texto"]:
                leg["texto_whisper"] = leg["texto"]
                leg["texto"] = novo

    # 4. Saída
    subs = pysubs2.SSAFile()
    for leg in legendas:
        linhas = quebrar_linhas(leg["texto"], qa_cfg["max_caracteres_linha"])
        subs.append(pysubs2.SSAEvent(start=leg["inicio"], end=leg["fim"], text=r"\N".join(linhas)))
    arq_srt = pasta_saida / f"{nome}.{idioma}.srt"
    subs.save(str(arq_srt), encoding="utf-8", format_="srt")

    duvidosas = [leg for leg in legendas if leg["prob_min"] < tcfg.get("limiar_confianca", 0.4)]
    corrigidas = [leg for leg in legendas if "texto_whisper" in leg]
    rel = [f"# Transcrição — {nome} ({idioma})", "",
           f"- Legendas: {len(legendas)}",
           f"- Com palavra de baixa confiança (vale conferir ouvindo): {len(duvidosas)}",
           f"- Alteradas pelo corretor: {len(corrigidas)}", ""]
    if corrigidas:
        rel += ["## Alteradas pelo corretor", ""]
        rel += [f"- **{ms(leg['inicio'])}** {leg['texto_whisper']}  →  {leg['texto']}" for leg in corrigidas]
        rel.append("")
    if duvidosas:
        rel += ["## Baixa confiança", ""]
        rel += [f"- **{ms(leg['inicio'])}** ({leg['prob_min']:.2f}) {leg['texto']}" for leg in duvidosas]
    arq_rel = pasta_saida / f"{nome}.{idioma}.transcricao.md"
    arq_rel.write_text("\n".join(rel), encoding="utf-8")
    print(f"\nLegenda: {arq_srt}\nRelatório: {arq_rel}")

    # 5. Tradução (opcional)
    if args.traduzir:
        if idioma not in ("ko", "en"):
            print(f"O tradutor aceita ko ou en; o idioma aqui é {idioma}. Pulando a tradução.")
            return
        cmd = [sys.executable, str(RAIZ / "traduzir.py"), f"--{idioma}", str(arq_srt),
               "--nome", nome, "--config", args.config, "--video", args.video]
        if args.modo:
            cmd += ["--modo", args.modo]
        print("\n== Traduzindo ==")
        subprocess.run(cmd, check=True)


if __name__ == "__main__":
    terminal_utf8()
    main()
