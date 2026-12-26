#!/usr/bin/env python3
"""Tradutor de legendas KO/EN → PT-BR com dupla checagem.

Exemplos:
  python traduzir.py --ko entrada/ep01.ko.srt --en entrada/ep01.en.srt
  python traduzir.py --ko entrada/ep01.ko.srt --en entrada/ep01.en.srt --video entrada/ep01.mkv --modo soft
  python traduzir.py --checar
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

import yaml

from nucleo import adaptador, agentes, qa, saida, tela, video
from nucleo.alinhar import alinhar, resumo_alinhamento
from nucleo.llm import criar_cliente
from nucleo.util import carregar_env, terminal_utf8

RAIZ = Path(__file__).resolve().parent


def ler_yaml(caminho):
    p = Path(caminho)
    if not p.exists():
        return {}
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def nome_do_episodio(args):
    if args.nome:
        return args.nome
    base = Path(args.ko or args.en).stem
    return re.sub(r"[._-](ko|kor|korean|en|eng|english)$", "", base, flags=re.I)


def ms(t):
    h, t = divmod(t, 3600000)
    m, t = divmod(t, 60000)
    s, t = divmod(t, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}"


def checar_modelos(cfg):
    ok = True
    usados = [("Tradutor A (KO)", cfg["tradutor_ko"]), ("Tradutor B (EN)", cfg["tradutor_en"])]
    if cfg["revisor"].get("ativo", True):
        usados.append(("Revisor", cfg["revisor"]))
        if cfg["revisor"].get("reserva"):
            usados.append(("Revisor reserva", cfg["revisor"]["reserva"]))
    acfg = cfg.get("adaptador", {})
    if acfg.get("ativo"):
        usados.append(("Adaptador", acfg))
        if acfg.get("reserva"):
            usados.append(("Adaptador reserva", acfg["reserva"]))
    for rotulo, c in usados:
        try:
            cli = criar_cliente(c)
            cli.checar()
            print(f"  OK   {rotulo}: {cli.nome()}")
        except Exception as e:
            ok = False
            print(f"  ERRO {rotulo}: {e}")
    import shutil
    print(f"  {'OK  ' if shutil.which('ffmpeg') else 'AVISO'} ffmpeg "
          f"{'encontrado' if shutil.which('ffmpeg') else 'não encontrado (só precisa para --video)'}")
    return ok


def escrever_relatorio(caminho, nome, falas, estado, problemas, ajustes, tempos):
    rev = estado.get("revisao", {})
    a, b = estado.get("traducao_ko", {}), estado.get("traducao_en", {})
    escolhas = {}
    for r in rev.values():
        escolhas[r.get("escolha", "?")] = escolhas.get(r.get("escolha", "?"), 0) + 1
    alertas = [f for f in falas if rev.get(str(f["id"]), {}).get("alerta")]
    encurtadas = [f for f in falas if "texto_antes_de_encurtar" in rev.get(str(f["id"]), {})]

    L = [f"# Relatório — {nome}", ""]
    L.append(f"- Falas: {len(falas)}")
    L.append("- Escolhas do revisor: " + ", ".join(f"{k}={v}" for k, v in sorted(escolhas.items())))
    L.append(f"- Falas com alerta (revisar manualmente): {len(alertas)}")
    adaptadas = sum(1 for r in rev.values() if r.get("adaptada"))
    if adaptadas:
        L.append(f"- Falas naturalizadas pelo adaptador: {adaptadas}")
    L.append(f"- Falas encurtadas automaticamente: {len(encurtadas)}")
    L.append(f"- Falas ainda fora do padrão de tamanho/velocidade: {len(problemas)}")
    rev_tela = estado.get("revisao_tela", {})
    if rev_tela:
        corrig = sum(1 for r in rev_tela.values() if r.get("corrigido"))
        L.append(f"- Textos de tela (legenda no topo): {len(rev_tela)} — o revisor corrigiu {corrig}")
    L.append(f"- Tempos ajustados por sobreposição: {len(ajustes)}")
    L.append("- Tempo por etapa: " + ", ".join(f"{k} {v:.0f}s" for k, v in tempos.items()))
    L.append("")

    def bloco(f, extra=""):
        fid = str(f["id"])
        r = rev.get(fid, {})
        s = [f"### #{f['id']} — {ms(f['inicio'])}{extra}"]
        if f.get("tela"):
            s.append(f"- **Tela:** {f['tela']} → {estado.get('revisao_tela', {}).get(fid, {}).get('texto', '')}")
        if f["ko"]:
            s.append(f"- **KO:** {f['ko']}")
        if f["en"]:
            s.append(f"- **EN:** {f['en']}")
        if fid in a:
            s.append(f"- **A (do KO):** {a[fid]}")
        if fid in b:
            s.append(f"- **B (do EN):** {b[fid]}")
        if "texto_antes_de_adaptar" in r:
            s.append(f"- **Antes do adaptador:** {r['texto_antes_de_adaptar']}")
        if "texto_antes_de_encurtar" in r:
            s.append(f"- **Antes de encurtar:** {r['texto_antes_de_encurtar']}")
        s.append(f"- **Final ({r.get('escolha', '?')}):** {r.get('texto', '')}")
        if r.get("nota"):
            s.append(f"- **Nota do revisor:** {r['nota']}")
        return "\n".join(s) + "\n"

    if alertas:
        L += ["## Alertas do revisor", ""] + [bloco(f) for f in alertas]
    if problemas:
        L += ["## Fora do padrão (tamanho ou velocidade de leitura)", ""]
        por_id = {str(f["id"]): f for f in falas}
        L += [bloco(por_id[fid], " — " + "; ".join(p)) for fid, p in problemas.items()]
    if encurtadas:
        L += ["## Encurtadas automaticamente", ""] + [bloco(f) for f in encurtadas]
    Path(caminho).write_text("\n".join(L), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="Traduz legendas KO/EN para PT-BR com dupla checagem.")
    ap.add_argument("--ko", help="legenda em coreano (.srt/.vtt/.ass)")
    ap.add_argument("--en", help="legenda em inglês (.srt/.vtt/.ass)")
    ap.add_argument("--video", help="vídeo para juntar a legenda (opcional)")
    ap.add_argument("--modo", choices=["soft", "hard", "nenhum"], help="como juntar ao vídeo")
    ap.add_argument("--nome", help="nome do episódio (padrão: nome do arquivo)")
    ap.add_argument("--config", default=str(RAIZ / "config.yaml"))
    ap.add_argument("--glossario", default=str(RAIZ / "glossario.yaml"))
    ap.add_argument("--refazer", nargs="+", choices=["a", "b", "revisao", "adaptacao", "tudo"],
                    help="descarta o progresso salvo dessas etapas e refaz")
    ap.add_argument("--sem-revisor", action="store_true",
                    help="só gera as traduções A e B (não gasta cota de API; útil antes de comparar_revisores.py)")
    ap.add_argument("--sem-adaptador", action="store_true", help="pula a naturalização (etapa 5)")
    ap.add_argument("--contexto", default="",
                    help='sobre o vídeo, para o adaptador (ex.: "live de jogos da Jisoo; quem fala é mulher")')
    ap.add_argument("--checar", action="store_true", help="só testa a conexão com os modelos")
    ap.add_argument("--listar-gratis", action="store_true",
                    help="lista os modelos gratuitos (:free) da OpenRouter liberados para a sua chave")
    ap.add_argument("--listar-gemini", action="store_true", help="lista os modelos Gemini da sua chave")
    args = ap.parse_args()

    carregar_env(RAIZ / ".env")
    cfg = ler_yaml(args.config)
    glossario = ler_yaml(args.glossario)
    qa_cfg = cfg["qa"]

    if args.listar_gemini:
        from nucleo.llm import Gemini
        for m in Gemini("x").listar_modelos():
            print(m)
        return
    if args.listar_gratis:
        from nucleo.llm import OpenAICompat
        cli = OpenAICompat("x", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY")
        for m in cli.listar_modelos():
            if m.endswith(":free"):
                print(m)
        return
    if args.checar:
        print("Checando modelos...")
        sys.exit(0 if checar_modelos(cfg) else 1)
    if not args.ko and not args.en:
        ap.error("informe --ko e/ou --en")

    nome = nome_do_episodio(args)
    pasta_trab = RAIZ / "trabalho" / nome
    pasta_trab.mkdir(parents=True, exist_ok=True)
    pasta_saida = RAIZ / "saida"
    pasta_saida.mkdir(exist_ok=True)
    arq_estado = pasta_trab / "estado.json"
    estado = json.loads(arq_estado.read_text(encoding="utf-8")) if arq_estado.exists() else {}

    def salvar():
        tmp = arq_estado.with_suffix(".tmp")
        tmp.write_text(json.dumps(estado, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(arq_estado)

    if args.refazer:
        mapa = {"a": ["traducao_ko"], "b": ["traducao_en"],
                "revisao": ["revisao", "encurtadas_tmp", "adaptacao_blocos", "adaptacao_contexto"],
                "adaptacao": []}
        alvos = ["a", "b", "revisao"] if "tudo" in args.refazer else args.refazer
        if any(x in alvos for x in ("a", "b")):
            alvos = list(set(alvos) | {"revisao"})  # tradução nova exige revisão nova
        if "adaptacao" in alvos:
            print(f"  {adaptador.desfazer(estado)} adaptações desfeitas; o adaptador vai rodar de novo.")
        for alvo in alvos:
            for chave in mapa[alvo]:
                estado.pop(chave, None)
        salvar()

    tempos = {}
    print(f"\n== {nome} ==")

    # 1. Alinhamento
    print("1. Alinhando legendas...")
    base = cfg.get("legenda_base", "ko")
    palavras_ko = None
    arq_palavras = pasta_trab / "palavras.ko.json"
    # Coreano gerado pelo transcrever.py + tempos da legenda inglesa: usa as palavras com tempo
    if (base == "en" and args.ko and args.en and arq_palavras.exists()
            and Path(args.ko).resolve() == (pasta_saida / f"{nome}.ko.srt").resolve()):
        from nucleo import transcricao as tr
        palavras_ko = json.loads(arq_palavras.read_text(encoding="utf-8"))["palavras"]
        palavras_ko = tr.corrigir_palavras_esticadas(tr.remover_alucinacoes(
            palavras_ko, cfg.get("transcricao", {}).get("alucinacoes", tr.ALUCINACOES_PADRAO)))
        print("   Coreano do Whisper: distribuindo palavra por palavra nas falas em inglês.")
    falas = alinhar(args.ko, args.en, base=base, palavras_ko=palavras_ko)
    ajustes = qa.corrigir_tempos(falas) if qa_cfg.get("corrigir_sobreposicao", True) else []
    tcfg = cfg.get("tela", {})
    if tcfg.get("separar", True):
        tela.separar_camadas(falas)
    total, sem_ko, sem_en = resumo_alinhamento(falas)
    n_tela = sum(1 for f in falas if f.get("tela"))
    n_so_tela = sum(1 for f in falas if f.get("tela") and not f["ko"] and not f["en"])
    print(f"   {total} falas (base: {cfg.get('legenda_base', 'ko')}). "
          f"Sem KO: {sem_ko}. Sem EN: {sem_en}. Tempos ajustados: {len(ajustes)}.")
    if n_tela:
        print(f"   Texto de tela separado da fala em {n_tela} falas ({n_so_tela} só com texto de tela).")
    (pasta_trab / "alinhamento.json").write_text(
        json.dumps(falas, ensure_ascii=False, indent=1), encoding="utf-8")

    # 2-3. Tradutores (rodam um depois do outro para caber na VRAM)
    antes = {k: dict(estado.get(k, {})) for k in ("traducao_ko", "traducao_en", "traducao_tela")}
    t = time.time()
    if args.ko:
        c = cfg["tradutor_ko"]
        agentes.tradutor(criar_cliente(c), "ko", falas, glossario, estado, salvar,
                         tamanho_lote=c.get("tamanho_lote", 20))
    tempos["tradutor A"] = time.time() - t
    t = time.time()
    if args.en:
        c = cfg["tradutor_en"]
        agentes.tradutor(criar_cliente(c), "en", falas, glossario, estado, salvar,
                         tamanho_lote=c.get("tamanho_lote", 20))
    tempos["tradutor B"] = time.time() - t
    t = time.time()
    if any(f.get("tela") for f in falas):
        c = cfg["tradutor_en"] if args.en else cfg["tradutor_ko"]
        tela.tradutor_tela(criar_cliente(c), falas, glossario, estado, salvar,
                           tamanho_lote=c.get("tamanho_lote", 20))
    tempos["tradutor de tela"] = time.time() - t

    # traduções que mudaram invalidam a revisão daquelas falas
    def _mudaram(chaves):
        ids = set()
        for k in chaves:
            agora = estado.get(k, {})
            ids |= {fid for fid in set(antes[k]) | set(agora) if antes[k].get(fid) != agora.get(fid)}
        return ids
    for fid in _mudaram(("traducao_ko", "traducao_en")):
        estado.get("revisao", {}).pop(fid, None)
    for fid in _mudaram(("traducao_tela",)):
        estado.get("revisao_tela", {}).pop(fid, None)
    salvar()

    if args.sem_revisor:
        print("\nTraduções prontas (revisor pulado). Próximo passo: "
              f"python comparar_revisores.py --nome {nome}")
        return

    # 4. Revisor
    t = time.time()
    rcfg = cfg["revisor"]
    cliente_rev = None
    if rcfg.get("ativo", True):
        cliente_rev = criar_cliente(rcfg)
        rev_cfg = cfg.get("revisao", {})
        agentes.revisor(cliente_rev, falas, glossario, estado, salvar, qa_cfg,
                        tamanho_lote=rcfg.get("tamanho_lote", 40),
                        modo=rev_cfg.get("modo", "economico"),
                        limiar_triagem=rev_cfg.get("limiar_triagem", 0.9))
        tela.revisor_tela(cliente_rev, falas, glossario, estado, salvar,
                          tamanho_lote=rcfg.get("tamanho_lote", 40), modo=rev_cfg.get("modo", "economico"))
    else:
        agentes.revisao_sem_revisor(falas, estado)
        tela.tela_sem_revisor(falas, estado)
        salvar()
    tempos["revisor"] = time.time() - t

    # 5. Adaptador: naturaliza olhando a cena inteira (continuidade, tempos verbais, decalques)
    t = time.time()
    acfg = cfg.get("adaptador", {})
    adaptou = False
    if acfg.get("ativo") and not args.sem_adaptador:
        cliente_ad = criar_cliente(acfg)
        res = adaptador.adaptar(cliente_ad, falas, estado, salvar, qa_cfg, glossario, acfg,
                                contexto_extra=args.contexto or acfg.get("contexto", ""))
        adaptou = True
        print(f"  Adaptador: {res['mudadas']} legendas naturalizadas em {res['blocos']} bloco(s).")
        tempos["adaptador"] = time.time() - t

    # 6. Checagem automática + encurtador
    t = time.time()
    textos = {fid: r["texto"] for fid, r in estado.get("revisao", {}).items()}
    com_fala = [f for f in falas if textos.get(str(f["id"]))]   # o texto de tela nunca é encurtado
    _, problemas = qa.checar(com_fala, textos, qa_cfg)
    if problemas and qa_cfg.get("encurtar_automatico", True):
        longas = [f for f in falas if str(f["id"]) in problemas and textos.get(str(f["id"]))]
        print(f"6. {len(longas)} falas fora do padrão; pedindo versões mais curtas...")
        cli = cliente_rev or criar_cliente(cfg["tradutor_ko"] if args.ko else cfg["tradutor_en"])
        agentes.encurtar(cli, longas, estado, salvar, qa_cfg, glossario,
                         tamanho_lote=rcfg.get("tamanho_lote_encurtar", 25),
                         registro=adaptador.registro(acfg) if adaptou else None)
        textos = {fid: r["texto"] for fid, r in estado["revisao"].items()}
    _, problemas = qa.checar(com_fala, textos, qa_cfg)
    tempos["checagem"] = time.time() - t

    # Saída: SRT (fala embaixo, texto de tela no topo) + relatório
    eventos = saida.montar_eventos(falas, estado.get("revisao", {}), estado.get("revisao_tela", {}),
                                   qa_cfg, tcfg.get("posicao", "topo"))
    arq_srt = pasta_saida / f"{nome}.pt-BR.srt"
    saida.escrever_srt(eventos, arq_srt)
    if adaptou:   # versão sem o adaptador, para comparar lado a lado no revisar.py
        sem = {fid: {**r, "texto": adaptador.texto_base(r)} for fid, r in estado.get("revisao", {}).items()}
        saida.escrever_srt(saida.montar_eventos(falas, sem, estado.get("revisao_tela", {}), qa_cfg,
                                                tcfg.get("posicao", "topo")),
                           pasta_saida / f"{nome}.revisada.pt-BR.srt")
    arq_rel = pasta_saida / f"{nome}.relatorio.md"
    escrever_relatorio(arq_rel, nome, falas, estado, problemas, ajustes, tempos)
    print(f"\nLegenda: {arq_srt}\nRelatório: {arq_rel}")

    # 7. Vídeo
    modo = args.modo or cfg.get("video", {}).get("modo", "soft")
    if args.video and modo != "nenhum":
        vcfg = cfg.get("video", {})
        if modo == "soft":
            arq_video = pasta_saida / f"{nome}.pt-BR.mkv"
            print("7. Adicionando a faixa de legenda ao vídeo (softsub)...")
            video.softsub(args.video, arq_srt, arq_video)
        else:
            arq_video = pasta_saida / f"{nome}.pt-BR.legendado.mp4"
            print("7. Gravando a legenda na imagem (hardsub)...")
            video.hardsub(args.video, arq_srt, arq_video, encoder=vcfg.get("encoder", "h264_nvenc"),
                          estilo=vcfg.get("estilo"))
        print(f"Vídeo: {arq_video}")

    n_alerta = sum(1 for r in estado.get("revisao", {}).values() if r.get("alerta"))
    print(f"\nPronto. {n_alerta} falas com alerta e {len(problemas)} fora do padrão — veja o relatório.")


if __name__ == "__main__":
    terminal_utf8()
    main()
