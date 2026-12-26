#!/usr/bin/env python3
"""Roda só o adaptador sobre uma revisão que já existe (sem gastar de novo com tradutores e revisor).

Útil para testar o adaptador nas revisões da comparação:

    python adaptar.py --nome cgpGGA_jyXA --de groq
    python adaptar.py --nome cgpGGA_jyXA --de groq --contexto "live de jogos da Jisoo; quem fala é mulher"
    python adaptar.py --nome cgpGGA_jyXA --de groq --refazer

Lê resultados/<nome>/<de>/estado.json (não mexe nele) e grava em resultados/<nome>/<de>.adaptada/:
legenda.pt-BR.srt, estado.json e metricas.json. No revisar.py ela aparece como
"Revisor <de> + adaptador", ao lado da versão sem adaptador, para comparar lado a lado.
Com --de saida, usa a tradução do traduzir.py (trabalho/<nome>/estado.json).
"""
import argparse
import json
import sys
import time
from pathlib import Path

from nucleo import adaptador, agentes, qa, saida
from nucleo.llm import ErroModelo, criar_cliente
from nucleo.util import carregar_env, terminal_utf8
from traduzir import ler_yaml

RAIZ = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser(description="Naturaliza uma revisão existente com o adaptador.")
    ap.add_argument("--nome", required=True, help="nome do episódio")
    ap.add_argument("--de", required=True, help="pasta do revisor em resultados/<nome>/ (ex.: groq)")
    ap.add_argument("--contexto", default="", help="sobre o vídeo, para o adaptador")
    ap.add_argument("--refazer", action="store_true", help="descarta a adaptação salva e refaz")
    ap.add_argument("--sem-encurtador", action="store_true", help="não encurta o que passar do limite")
    ap.add_argument("--config", default=str(RAIZ / "config.yaml"))
    ap.add_argument("--glossario", default=str(RAIZ / "glossario.yaml"))
    args = ap.parse_args()

    carregar_env(RAIZ / ".env")
    cfg = ler_yaml(args.config)
    glossario = ler_yaml(args.glossario)
    qa_cfg = cfg["qa"]
    acfg = cfg.get("adaptador")
    if not acfg:
        sys.exit("Falta a seção 'adaptador' no config.yaml.")

    arq_alinh = RAIZ / "trabalho" / args.nome / "alinhamento.json"
    if args.de == "saida":
        origem = RAIZ / "trabalho" / args.nome / "estado.json"
    else:
        origem = RAIZ / "resultados" / args.nome / args.de / "estado.json"
    if not origem.exists() or not arq_alinh.exists():
        sys.exit(f"Não achei {origem} (ou o alinhamento.json). Rode a revisão antes.")
    falas = json.loads(arq_alinh.read_text(encoding="utf-8"))

    pasta = RAIZ / "resultados" / args.nome / f"{args.de}.adaptada"
    pasta.mkdir(parents=True, exist_ok=True)
    arq_estado = pasta / "estado.json"
    fonte = json.loads(origem.read_text(encoding="utf-8"))
    estado = json.loads(arq_estado.read_text(encoding="utf-8")) if arq_estado.exists() else {}

    # a revisão de origem mudou (ou é a primeira vez): começa de uma cópia dela
    assinatura = adaptador._hash(fonte.get("revisao", {}))
    if args.refazer or estado.get("_origem") != assinatura:
        estado = {"_origem": assinatura,
                  "revisao": json.loads(json.dumps(fonte.get("revisao", {}))),
                  "revisao_tela": fonte.get("revisao_tela", {})}

    def salvar():
        tmp = arq_estado.with_suffix(".tmp")
        tmp.write_text(json.dumps(estado, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(arq_estado)

    print(f"\n== {args.nome}: {args.de} + adaptador ==")
    t0 = time.time()
    cliente = criar_cliente(acfg)
    try:
        res = adaptador.adaptar(cliente, falas, estado, salvar, qa_cfg, glossario, acfg,
                                contexto_extra=args.contexto or acfg.get("contexto", ""))
    except ErroModelo as e:
        sys.exit(f"\n  Adaptador parou: {e}\n  O progresso está salvo; rode o mesmo comando de novo "
                 "que ele continua do bloco onde parou.")
    t_adapt = time.time() - t0

    textos = {fid: r["texto"] for fid, r in estado["revisao"].items()}
    com_fala = [f for f in falas if textos.get(str(f["id"]))]
    _, problemas = qa.checar(com_fala, textos, qa_cfg)
    antes_encurtar = len(problemas)
    if problemas and not args.sem_encurtador:
        longas = [f for f in com_fala if str(f["id"]) in problemas]
        print(f"  {len(longas)} legendas fora do padrão; encurtando...")
        agentes.encurtar(cliente, longas, estado, salvar, qa_cfg, glossario,
                         tamanho_lote=acfg.get("tamanho_lote_encurtar", 60),
                         registro=adaptador.registro(acfg))
        textos = {fid: r["texto"] for fid, r in estado["revisao"].items()}
        _, problemas = qa.checar(com_fala, textos, qa_cfg)

    eventos = saida.montar_eventos(falas, estado["revisao"], estado.get("revisao_tela", {}), qa_cfg,
                                   cfg.get("tela", {}).get("posicao", "topo"))
    arq_srt = pasta / "legenda.pt-BR.srt"
    saida.escrever_srt(eventos, arq_srt)

    uso = cliente.uso
    metricas = {
        "origem": args.de, "adaptador": cliente.nome(), "versao_adaptador": adaptador.VERSAO_ADAPTADOR,
        "registro": acfg.get("registro", "coloquial"), "tamanho_bloco": acfg.get("tamanho_bloco", 120),
        "falas": len(com_fala), "adaptadas": res["mudadas"], "blocos": res["blocos"],
        "descartes": res["descartes"], "tempo_adaptador_s": round(t_adapt, 1),
        "tempo_total_s": round(time.time() - t0, 1),
        "requisicoes": uso["requisicoes"], "tokens_entrada": uso["tokens_entrada"],
        "tokens_saida": uso["tokens_saida"], "falhas": uso["falhas"],
        "fora_do_padrao_antes_de_encurtar": antes_encurtar, "fora_do_padrao": len(problemas),
        "dentro_padrao_pct": 100 * (1 - len(problemas) / max(1, len(com_fala))),
    }
    (pasta / "metricas.json").write_text(json.dumps(metricas, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n  {res['mudadas']} de {len(com_fala)} legendas naturalizadas "
          f"({uso['requisicoes']} requisições nesta rodada, "
          f"{uso['tokens_entrada']:,} / {uso['tokens_saida']:,} tokens).".replace(",", "."))
    if res["descartes"]:
        print("  Mudanças descartadas pelas travas: " +
              ", ".join(f"{v} {k}" for k, v in res["descartes"].items()))
    print(f"  Dentro do padrão: {metricas['dentro_padrao_pct']:.0f}%")
    print(f"\nLegenda: {arq_srt}\nCompare no revisar.py: \"Revisor {args.de}\" x \"Revisor {args.de} + adaptador\".")


if __name__ == "__main__":
    terminal_utf8()
    main()
