#!/usr/bin/env python3
"""Roda só o adaptador sobre uma revisão que já existe (sem gastar de novo com tradutores e revisor).

Útil para testar o adaptador nas revisões da comparação:

    python adaptar.py --nome cgpGGA_jyXA --de groq
    python adaptar.py --nome cgpGGA_jyXA --de groq --contexto "live de jogos da Jisoo; quem fala é mulher"
    python adaptar.py --nome cgpGGA_jyXA --de groq --refazer
    python adaptar.py --nome cgpGGA_jyXA --de groq --modelo-unico gemini-3.8-flash   # para medir
    python adaptar.py --nome cgpGGA_jyXA --de groq --avaliacao-cega   # planilha: com x sem adaptador
    python adaptar.py --nome cgpGGA_jyXA --de groq --avaliar          # médias das notas dadas

Lê resultados/<nome>/<de>/estado.json (não mexe nele) e grava em resultados/<nome>/<de>.adaptada/:
legenda.pt-BR.srt, estado.json e metricas.json. No revisar.py ela aparece como
"Revisor <de> + adaptador", ao lado da versão sem adaptador, para comparar lado a lado.
Com --de saida, usa a tradução do traduzir.py (trabalho/<nome>/estado.json).

Para medir, use --modelo-unico: só esse modelo, sem os de reserva nem o provedor de reserva, como
na comparação dos revisores. Se a cota acabar no meio, a rodada para e salva o progresso; no dia
seguinte, o mesmo comando (sem --refazer) continua do bloco onde parou.

A avaliação cega (avaliacao_cega.csv, na mesma pasta) mostra cada fala sorteada nas duas versões,
embaralhadas como P e Q: o revisor sozinho e o revisor + adaptador. Sorteia primeiro entre as
legendas que o adaptador mudou. A chave fica em avaliacao_cega.chave.json; --avaliar lê as notas,
calcula a média de cada versão e grava em metricas.json.
"""
import argparse
import json
import sys
import time
from pathlib import Path

from nucleo import adaptador, agentes, avaliacao, qa, saida
from nucleo.llm import ErroModelo, criar_cliente
from nucleo.util import carregar_env, terminal_utf8
from traduzir import ler_yaml

RAIZ = Path(__file__).resolve().parent
SO_REVISOR, COM_ADAPTADOR = "revisor", "revisor + adaptador"


def modelo_unico(acfg, modelo):
    """Config do adaptador com um modelo só, sem reservas (para medir).

    Se o modelo for o da reserva, ou outro da mesma API (um id com "/", como os :free da
    OpenRouter, quando a reserva é a OpenRouter), usa o provedor dela."""
    reserva = acfg.get("reserva") or {}
    base = {k: v for k, v in acfg.items() if k not in ("modelos_reserva", "reserva")}
    da_openrouter = "/" in modelo and "openrouter.ai" in str(reserva.get("url", ""))
    if reserva.get("modelo") == modelo or da_openrouter:
        for k in ("provedor", "url", "chave", "modelo", "raciocinio", "temperatura", "pausa_entre_chamadas"):
            base.pop(k, None)
        base.update({k: v for k, v in reserva.items() if k not in ("modelos_reserva", "reserva")})
    base["modelo"] = modelo
    base["resumo_obrigatorio"] = True   # sem o resumo, a medição teria outra entrada
    return base


def avaliacao_cega(falas, fonte, estado, pasta, n, nova=False):
    """Gera a planilha cega: revisor sozinho x revisor + adaptador. Não apaga notas já dadas."""
    arq_csv, arq_chave = pasta / "avaliacao_cega.csv", pasta / "avaliacao_cega.chave.json"
    if not nova and avaliacao.ler(arq_csv, arq_chave):
        print(f"A avaliação cega já tem notas ({arq_csv}). Use --nova-amostra para gerar outra "
              "(as notas atuais serão substituídas).")
        return None
    mudadas = {fid for fid, r in estado.get("revisao", {}).items() if r.get("adaptada")}
    versoes = {SO_REVISOR: fonte.get("revisao", {}), COM_ADAPTADOR: estado.get("revisao", {})}
    total = avaliacao.gerar(falas, versoes, arq_csv, arq_chave, n, prioridade=mudadas)
    print(f"Avaliação cega: {arq_csv} ({total} falas, opções P e Q). Dê notas de 1 a 5 em nota_P e "
          "nota_Q; depois rode com --avaliar.")
    return arq_csv


def ler_notas(pasta):
    """Médias por versão, gravadas também em metricas.json (campo nota_humana)."""
    notas = avaliacao.ler(pasta / "avaliacao_cega.csv", pasta / "avaliacao_cega.chave.json")
    arq_m = pasta / "metricas.json"
    if notas and arq_m.exists():
        m = json.loads(arq_m.read_text(encoding="utf-8"))
        m["nota_humana"] = {v: {"media": round(media, 2), "n": n} for v, (media, n) in notas.items()}
        arq_m.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    return notas


def main():
    ap = argparse.ArgumentParser(description="Naturaliza uma revisão existente com o adaptador.")
    ap.add_argument("--nome", required=True, help="nome do episódio")
    ap.add_argument("--de", required=True, help="pasta do revisor em resultados/<nome>/ (ex.: groq)")
    ap.add_argument("--contexto", default="", help="sobre o vídeo, para o adaptador")
    ap.add_argument("--refazer", action="store_true", help="descarta a adaptação salva e refaz")
    ap.add_argument("--sem-encurtador", action="store_true", help="não encurta o que passar do limite")
    ap.add_argument("--modelo-unico", metavar="MODELO",
                    help="usa só este modelo, sem reservas: se a cota acabar, para em vez de trocar")
    ap.add_argument("--avaliacao-cega", action="store_true",
                    help="só gera a planilha cega (revisor x revisor + adaptador), sem rodar o adaptador")
    ap.add_argument("--avaliar", action="store_true", help="só lê as notas da planilha cega e dá as médias")
    ap.add_argument("--amostra", type=int, default=30, help="falas na avaliação cega")
    ap.add_argument("--nova-amostra", action="store_true", help="gera outra planilha, mesmo se já tiver notas")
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
    if args.modelo_unico:
        acfg = modelo_unico(acfg, args.modelo_unico)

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

    if args.avaliacao_cega or args.nova_amostra:
        if not estado.get("adaptacao_blocos"):
            sys.exit("Rode o adaptador antes de gerar a avaliação cega.")
        avaliacao_cega(falas, fonte, estado, pasta, args.amostra, args.nova_amostra)
        return
    if args.avaliar:
        notas = ler_notas(pasta)
        if not notas:
            sys.exit(f"Sem notas em {pasta / 'avaliacao_cega.csv'}.")
        for versao in (SO_REVISOR, COM_ADAPTADOR):
            if versao in notas:
                media, n = notas[versao]
                print(f"  {versao}: {media:.2f} (n={n})".replace(".", ","))
        return

    print(f"\n== {args.nome}: {args.de} + adaptador ==")
    t0 = time.time()
    cliente = criar_cliente(acfg)
    # uso somado de todas as rodadas desta adaptação: uma rodada que parou no meio (cota, queda)
    # e foi retomada ainda mede o custo inteiro. --refazer zera, porque o estado recomeça.
    uso_anterior = estado.get("medicao", {})

    def uso_total():
        uso = cliente.uso
        total = {k: uso_anterior.get(k, 0) + uso.get(k, 0)
                 for k in ("requisicoes", "tokens_entrada", "tokens_saida", "falhas")}
        total["tempo_s"] = round(uso_anterior.get("tempo_s", 0.0) + time.time() - t0, 1)
        total["modelos"] = list(dict.fromkeys(uso_anterior.get("modelos", []) + uso.get("modelos", [])))
        return total

    def salvar():
        estado["medicao"] = uso_total()
        tmp = arq_estado.with_suffix(".tmp")
        tmp.write_text(json.dumps(estado, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(arq_estado)

    def parar(etapa, e):
        salvar()
        sys.exit(f"\n  {etapa} parou: {e}\n  O progresso está salvo; rode o mesmo comando de novo "
                 "(sem --refazer) que ele continua de onde parou.")

    try:
        res = adaptador.adaptar(cliente, falas, estado, salvar, qa_cfg, glossario, acfg,
                                contexto_extra=args.contexto or acfg.get("contexto", ""))
    except ErroModelo as e:
        parar("Adaptador", e)
    t_adapt = time.time() - t0

    textos = {fid: r["texto"] for fid, r in estado["revisao"].items()}
    com_fala = [f for f in falas if textos.get(str(f["id"]))]
    _, problemas = qa.checar(com_fala, textos, qa_cfg)
    antes_encurtar = len(problemas)
    if problemas and not args.sem_encurtador:
        longas = [f for f in com_fala if str(f["id"]) in problemas]
        print(f"  {len(longas)} legendas fora do padrão; encurtando...")
        try:
            agentes.encurtar(cliente, longas, estado, salvar, qa_cfg, glossario,
                             tamanho_lote=acfg.get("tamanho_lote_encurtar", 60),
                             registro=adaptador.registro(acfg))
        except ErroModelo as e:
            parar("Encurtador", e)
        textos = {fid: r["texto"] for fid, r in estado["revisao"].items()}
        _, problemas = qa.checar(com_fala, textos, qa_cfg)

    eventos = saida.montar_eventos(falas, estado["revisao"], estado.get("revisao_tela", {}), qa_cfg,
                                   cfg.get("tela", {}).get("posicao", "topo"))
    arq_srt = pasta / "legenda.pt-BR.srt"
    saida.escrever_srt(eventos, arq_srt)

    salvar()
    uso = estado["medicao"]
    # o modelo da revisão de origem, para a tabela dizer "revisão no X, adaptação no Y"
    arq_m_origem = origem.parent / "metricas.json"
    m_origem = json.loads(arq_m_origem.read_text(encoding="utf-8")) if arq_m_origem.exists() else {}
    metricas = {
        "origem": args.de, "modelo_revisao": m_origem.get("modelo"), "adaptador": cliente.nome(),
        "modelo_adaptador": acfg.get("modelo"),
        "modelos_resumo": f"revisão no {m_origem.get('modelo') or args.de}, adaptação no {acfg.get('modelo')}", "versao_adaptador": adaptador.VERSAO_ADAPTADOR,
        "registro": acfg.get("registro", "coloquial"), "tamanho_bloco": acfg.get("tamanho_bloco", 120),
        "falas": len(com_fala), "adaptadas": res["mudadas"], "blocos": res["blocos"],
        "descartes": res["descartes"], "tempo_adaptador_s": round(t_adapt, 1),
        "tempo_total_s": uso["tempo_s"], "modelos": uso["modelos"],
        "requisicoes": uso["requisicoes"], "tokens_entrada": uso["tokens_entrada"],
        "tokens_saida": uso["tokens_saida"], "falhas": uso["falhas"],
        "fora_do_padrao_antes_de_encurtar": antes_encurtar, "fora_do_padrao": len(problemas),
        "dentro_padrao_pct": 100 * (1 - len(problemas) / max(1, len(com_fala))),
    }
    (pasta / "metricas.json").write_text(json.dumps(metricas, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n  {res['mudadas']} de {len(com_fala)} legendas naturalizadas "
          f"({uso['requisicoes']} requisições, "
          f"{uso['tokens_entrada']:,} / {uso['tokens_saida']:,} tokens).".replace(",", "."))
    if res["descartes"]:
        print("  Mudanças descartadas pelas travas: " +
              ", ".join(f"{v} {k}" for k, v in res["descartes"].items()))
    print(f"  Dentro do padrão: {metricas['dentro_padrao_pct']:.0f}%")
    print(f"\nLegenda: {arq_srt}\nCompare no revisar.py: \"Revisor {args.de}\" x \"Revisor {args.de} + adaptador\".")


if __name__ == "__main__":
    terminal_utf8()
    main()
