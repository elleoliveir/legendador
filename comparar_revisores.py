#!/usr/bin/env python3
"""Compara revisores (Groq, Gemini, Ollama...) no mesmo episódio: custo, tempo e resultado.

Todos recebem exatamente as mesmas entradas (KO, EN, tradução A e tradução B já prontas
em trabalho/<nome>/estado.json), então a diferença vem só do revisor.

Fluxo:
  1. python traduzir.py ...                         (gera as traduções A e B)
  2. python comparar_revisores.py --nome EP         (roda cada revisor e mede)
  3. preencha resultados/EP/avaliacao_cega.csv      (notas 1 a 5, sem saber quem é quem)
  4. python comparar_revisores.py --nome EP --avaliar --readme
"""
import argparse
import csv
import hashlib
import json
import random
import sys
import time
from pathlib import Path

from nucleo import agentes, qa, saida, tela
from nucleo.llm import criar_cliente
from nucleo.util import carregar_env, terminal_utf8

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))
from traduzir import ler_yaml, ms  # noqa: E402

# ------------------------------------------------------------- métricas

def aderencia_glossario(falas, textos, glossario):
    """% de ocorrências de termos do glossário (no KO/EN) cuja tradução aparece na legenda."""
    termos = (glossario or {}).get("termos") or {}
    total = acertos = 0
    for f in falas:
        origem = f"{f['ko']} {f['en']}".lower()
        final = textos.get(str(f["id"]), "").lower()
        for k, v in termos.items():
            if str(k).lower() in origem:
                total += 1
                alternativas = [a.strip().lower() for a in str(v).replace("(", "").replace(")", "").split("/")]
                if any(a and a.split()[0] in final for a in alternativas):
                    acertos += 1
    return (acertos / total * 100) if total else None


def medir_qualidade(falas, revisao, qa_cfg, glossario, problemas_antes, revisao_tela=None):
    textos = {fid: r["texto"] for fid, r in revisao.items()}
    telas = [f for f in falas if f.get("tela") or "[" in f.get("en", "")]
    # métrica comparável com rodadas antigas (sem separação): o texto de tela chegou à legenda final?
    preservadas = sum(1 for f in telas if (revisao_tela or {}).get(str(f["id"]), {}).get("texto")
                      or "[" in textos.get(str(f["id"]), ""))
    falas = [f for f in falas if f.get("ko") or f.get("en")]          # só falas com fala
    _, problemas = qa.checar([f for f in falas if textos.get(str(f["id"]))], textos, qa_cfg)
    escolhas = {}
    for r in revisao.values():
        escolhas[r.get("escolha", "?")] = escolhas.get(r.get("escolha", "?"), 0) + 1
    n = len(falas)
    return {
        "falas": n,
        "cobertura_pct": sum(1 for f in falas if textos.get(str(f["id"]))) / n * 100,
        "dentro_padrao_antes_pct": (n - problemas_antes) / n * 100,
        "dentro_padrao_pct": (n - len(problemas)) / n * 100,
        "alertas": sum(1 for r in revisao.values() if r.get("alerta")),
        "encurtadas": sum(1 for r in revisao.values() if "texto_antes_de_encurtar" in r),
        "escolhas": escolhas,
        "aderencia_glossario_pct": aderencia_glossario(falas, textos, glossario),
        "telas": len(telas),
        "telas_preservadas": preservadas,
        "telas_corrigidas": sum(1 for r in (revisao_tela or {}).values() if r.get("corrigido")),
    }


def custo(uso, cfg):
    pe, ps = cfg.get("preco_entrada"), cfg.get("preco_saida")
    if pe is None or ps is None:
        return None
    return uso["tokens_entrada"] / 1e6 * pe + uso["tokens_saida"] / 1e6 * ps


# -------------------------------------------------------------- execução

def _assinatura_entradas(falas, base_estado, rev_cfg=None):
    """Identifica entradas e modo de revisão; se mudarem (ex.: --refazer a), a revisão salva não vale."""
    dados = json.dumps([[f["id"], f["ko"], f["en"], f.get("tela", "")] for f in falas] +
                       [base_estado.get("traducao_ko", {}), base_estado.get("traducao_en", {}),
                        base_estado.get("traducao_tela", {}), rev_cfg or {}, agentes.VERSAO_REVISOR],
                       ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(dados.encode("utf-8")).hexdigest()[:16]


def _somar_uso(medicao, uso, segundos, etapa):
    for k in ("requisicoes", "tokens_entrada", "tokens_saida", "falhas"):
        medicao[k] = medicao.get(k, 0) + uso.get(k, 0)
    medicao["espera_s"] = medicao.get("espera_s", 0.0) + uso.get("espera_s", 0.0)
    medicao[f"tempo_{etapa}_s"] = medicao.get(f"tempo_{etapa}_s", 0.0) + segundos
    medicao["modelos"] = list(dict.fromkeys(medicao.get("modelos", []) + uso.get("modelos", [])))
    medicao["sessoes"] = medicao.get("sessoes", 0)


def rodar_revisor(nome_prov, pcfg, falas, base_estado, glossario, qa_cfg, pasta, refazer, rev_cfg=None):
    pasta_p = pasta / nome_prov
    pasta_p.mkdir(parents=True, exist_ok=True)
    arq_estado = pasta_p / "estado.json"
    arq_metricas = pasta_p / "metricas.json"
    rev_cfg = rev_cfg or {"modo": "economico", "limiar_triagem": 0.9}
    assinatura = _assinatura_entradas(falas, base_estado, rev_cfg)

    if arq_metricas.exists() and not refazer:
        m = json.loads(arq_metricas.read_text(encoding="utf-8"))
        if m.get("completo", True) and m.get("assinatura_entradas", assinatura) == assinatura:
            print(f"  {nome_prov}: já medido (use --refazer {nome_prov} para medir de novo).")
            return m

    # Retoma uma medição interrompida (cota, queda de energia...) se as entradas forem as mesmas.
    estado = None
    if arq_estado.exists() and not refazer:
        salvo = json.loads(arq_estado.read_text(encoding="utf-8"))
        if salvo.get("_assinatura") == assinatura:
            estado = salvo
            feitas = len(estado.get("revisao", {}))
            print(f"  {nome_prov}: retomando a medição ({feitas}/{len(falas)} falas já revisadas).")
        else:
            print(f"  {nome_prov}: as entradas mudaram desde a última medição; recomeçando.")
    if estado is None:
        estado = {"_assinatura": assinatura, "_medicao": {},
                  "traducao_ko": base_estado.get("traducao_ko", {}),
                  "traducao_en": base_estado.get("traducao_en", {}),
                  "traducao_tela": base_estado.get("traducao_tela", {})}
    medicao = estado.setdefault("_medicao", {})
    medicao["sessoes"] = medicao.get("sessoes", 0) + 1

    def salvar():
        arq_estado.write_text(json.dumps(estado, ensure_ascii=False, indent=1), encoding="utf-8")

    cfg_limpo = {k: v for k, v in pcfg.items() if k != "reserva"}  # comparação pura, sem reserva
    cliente = criar_cliente(cfg_limpo)
    print(f"\n== {nome_prov} ({cliente.nome()}) ==")

    # 1. revisão (obrigatória): se falhar, guarda o que mediu e repassa o erro
    t0, uso_antes = time.time(), dict(cliente.uso)
    try:
        agentes.revisor(cliente, falas, glossario, estado, salvar, qa_cfg,
                        tamanho_lote=pcfg.get("tamanho_lote", 40),
                        modo=rev_cfg.get("modo", "economico"),
                        limiar_triagem=rev_cfg.get("limiar_triagem", 0.9))
    finally:
        _somar_uso(medicao, _diferenca(cliente.uso, uso_antes), time.time() - t0, "revisao")
        salvar()

    # 1b. textos de tela (fonte única; conta no tempo de revisão)
    completo = True
    if estado.get("traducao_tela"):
        t1, uso_antes = time.time(), dict(cliente.uso)
        try:
            tela.revisor_tela(cliente, falas, glossario, estado, salvar,
                              tamanho_lote=pcfg.get("tamanho_lote", 40), modo=rev_cfg.get("modo", "economico"))
        except Exception as e:
            completo = False
            print(f"  {nome_prov}: a revisão dos textos de tela parou ({str(e)[:150]}).")
        finally:
            _somar_uso(medicao, _diferenca(cliente.uso, uso_antes), time.time() - t1, "revisao")
            salvar()

    if hasattr(cliente, "gpu_pct"):
        pct = cliente.gpu_pct()
        if pct is not None:
            medicao["gpu_pct"] = pct
            print(f"  {nome_prov}: {pct:.0f}% do modelo estava na GPU.")

    textos = {fid: r["texto"] for fid, r in estado["revisao"].items()}
    com_fala = [f for f in falas if textos.get(str(f["id"]))]
    _, problemas = qa.checar(com_fala, textos, qa_cfg)
    if "problemas_antes" not in medicao:
        medicao["problemas_antes"] = len(problemas)

    # 2. encurtador (complementar): se a cota acabar aqui, a revisão já medida não se perde
    longas = [f for f in falas if str(f["id"]) in problemas and textos.get(str(f["id"]))
              and "texto_antes_de_encurtar" not in estado["revisao"][str(f["id"])]]
    if longas:
        t1, uso_antes = time.time(), dict(cliente.uso)
        try:
            agentes.encurtar(cliente, longas, estado, salvar, qa_cfg, glossario,
                             tamanho_lote=pcfg.get("tamanho_lote_encurtar", 25))
        except Exception as e:
            completo = False
            print(f"  {nome_prov}: o encurtador parou ({str(e)[:150]}). A revisão foi medida; "
                  "rode de novo depois para terminar o encurtador.")
        finally:
            _somar_uso(medicao, _diferenca(cliente.uso, uso_antes), time.time() - t1, "encurtar")
            salvar()

    duracao_min = max(f["fim"] for f in falas) / 60000
    c = custo(medicao, pcfg)
    metricas = {
        "provedor": nome_prov,
        "modelo": ", ".join(medicao.get("modelos", [])) or pcfg.get("modelo"),
        "formato_saida": getattr(cliente, "formato", "schema nativo"),
        "raciocinio": pcfg.get("raciocinio") or ("desligado" if pcfg.get("provedor") == "ollama" else "—"),
        "local": bool(pcfg.get("local")),
        "gpu_pct": medicao.get("gpu_pct"),
        "modo_revisao": rev_cfg.get("modo", "economico"),
        "aceitas_na_triagem": sum(1 for r in estado["revisao"].values() if r.get("escolha") == "auto"),
        "completo": completo,
        "sessoes": medicao["sessoes"],
        "assinatura_entradas": assinatura,
        "tempo_total_s": round(medicao.get("tempo_revisao_s", 0) + medicao.get("tempo_encurtar_s", 0), 1),
        "tempo_revisao_s": round(medicao.get("tempo_revisao_s", 0), 1),
        "espera_limites_s": round(medicao.get("espera_s", 0), 1),
        "requisicoes": medicao.get("requisicoes", 0),
        "falhas": medicao.get("falhas", 0),
        "tokens_entrada": medicao.get("tokens_entrada", 0),
        "tokens_saida": medicao.get("tokens_saida", 0),
        "custo_real_usd": 0.0 if pcfg.get("camada_gratuita", True) or pcfg.get("local") else c,
        "custo_se_pago_usd": c,
        "custo_por_hora_video_usd": (c / duracao_min * 60) if c is not None and duracao_min else None,
        "duracao_video_min": round(duracao_min, 1),
        **medir_qualidade(falas, estado["revisao"], qa_cfg, glossario, medicao["problemas_antes"],
                          estado.get("revisao_tela", {})),
    }
    arq_metricas.write_text(json.dumps(metricas, ensure_ascii=False, indent=1), encoding="utf-8")

    # legenda final deste revisor (fala embaixo, texto de tela no topo)
    saida.escrever_srt(saida.montar_eventos(falas, estado["revisao"], estado.get("revisao_tela", {}),
                                            qa_cfg), pasta_p / "legenda.pt-BR.srt")
    print(f"  {nome_prov}: {metricas['tempo_total_s']:.0f}s, {metricas['requisicoes']} requisições, "
          f"{metricas['tokens_entrada'] + metricas['tokens_saida']} tokens"
          f"{'' if completo else ' (encurtador incompleto)'}.")
    return metricas


def _diferenca(depois, antes):
    return {k: (v if k == "modelos" else v - antes.get(k, 0)) for k, v in depois.items()}


# ------------------------------------------------------- avaliação cega

def gerar_avaliacao_cega(falas, provs, pasta, n, semente=42):
    revisoes = {}
    for p in provs:
        arq = pasta / p / "estado.json"
        if arq.exists():
            revisoes[p] = json.loads(arq.read_text(encoding="utf-8")).get("revisao", {})
    provs = [p for p in provs if p in revisoes]
    candidatas = [f for f in falas if (f["ko"] or f["en"])
                  and all(revisoes[p].get(str(f["id"]), {}).get("texto") for p in provs)]
    # prioriza falas em que os revisores discordam: é onde a avaliação diz algo
    discordam = [f for f in candidatas
                 if len({revisoes[p][str(f["id"])]["texto"] for p in provs}) > 1]
    rnd = random.Random(semente)
    amostra = rnd.sample(discordam, min(n, len(discordam)))
    if len(amostra) < n:
        resto = [f for f in candidatas if f not in amostra]
        amostra += rnd.sample(resto, min(n - len(amostra), len(resto)))
    amostra.sort(key=lambda f: f["inicio"])

    rotulos = list("PQRSTUVW")[:len(provs)]
    chave = {}
    arq_csv = pasta / "avaliacao_cega.csv"
    with open(arq_csv, "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.writer(fp, delimiter=";")
        w.writerow(["id", "tempo", "coreano", "ingles"] +
                   [f"opcao_{r}" for r in rotulos] + [f"nota_{r}" for r in rotulos] + ["comentario"])
        for f in amostra:
            ordem = provs[:]
            rnd.shuffle(ordem)
            chave[str(f["id"])] = dict(zip(rotulos, ordem, strict=True))
            w.writerow([f["id"], ms(f["inicio"]), f["ko"], f["en"]] +
                       [revisoes[p][str(f["id"])]["texto"] for p in ordem] +
                       [""] * len(rotulos) + [""])
    (pasta / "avaliacao_cega.chave.json").write_text(json.dumps(chave, indent=1), encoding="utf-8")
    return arq_csv, len(amostra)


def ler_avaliacao(pasta):
    arq_csv = pasta / "avaliacao_cega.csv"
    arq_chave = pasta / "avaliacao_cega.chave.json"
    if not arq_csv.exists() or not arq_chave.exists():
        return {}
    chave = json.loads(arq_chave.read_text(encoding="utf-8"))
    notas = {}
    with open(arq_csv, newline="", encoding="utf-8-sig") as fp:
        amostra = fp.read(2048)
        fp.seek(0)
        sep = ";" if amostra.count(";") >= amostra.count(",") else ","
        for linha in csv.DictReader(fp, delimiter=sep):
            mapa = chave.get(str(linha.get("id", "")).strip(), {})
            for rotulo, prov in mapa.items():
                bruto = (linha.get(f"nota_{rotulo}") or "").strip().replace(",", ".")
                if bruto:
                    try:
                        notas.setdefault(prov, []).append(float(bruto))
                    except ValueError:
                        pass
    return {p: (sum(v) / len(v), len(v)) for p, v in notas.items() if v}


# ----------------------------------------------------------------- tabela

def _fmt_tempo(s):
    s = int(round(s))
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


def _detalhe(m, t=None):
    t = t or TEXTOS["pt"]
    partes = []
    if m.get("raciocinio") not in (None, "—"):
        nivel = t["desligado"] if m["raciocinio"] == "desligado" else m["raciocinio"]
        partes.append(f"{t['raciocinio']} {nivel}")
    if m.get("gpu_pct") is not None:
        partes.append(f"{m['gpu_pct']:.0f}% {t['gpu']}")
    if m.get("formato_saida") and m["formato_saida"] != "schema nativo":
        partes.append(m["formato_saida"].replace("_", " "))
    return f"<br><sub>{' · '.join(partes)}</sub>" if partes else ""


def _tela(m):
    if not m.get("telas"):
        return "—"
    return f"{m['telas_preservadas']}/{m['telas']}"


def _milhar(n, idioma="pt"):
    return f"{n:,}".replace(",", ".") if idioma == "pt" else f"{n:,}"


def _usd(v, casas=4):
    return "—" if v is None else f"US$ {v:.{casas}f}"


TEXTOS = {
    "pt": {
        "vazio": "_Nenhum revisor medido ainda._",
        "intro": "Episódio de teste: `{nome}` ({dur:.0f} min de vídeo, {falas} falas). Mesmas entradas e "
                 "mesmo prompt para todos os revisores (KO do Whisper, legenda oficial em EN, traduções A e B "
                 "do `qwen3:4b` local). Revisão no modo `{modo}`{triagem}.",
        "cab": ["Revisor", "Modelo", "Tempo total", "Espera por limites", "Requisições",
                "Tokens (entrada / saída)", "Custo real", "Custo se fosse pago", "Custo por hora de vídeo",
                "Dentro do padrão", "Alertas", "Aderência ao glossário", "Texto de tela preservado",
                "Nota humana (1–5)"],
        "pendente": "pendente", "raciocinio": "raciocínio", "desligado": "desligado",
        "incompleto": "<sub>(encurtador incompleto)</sub>", "gpu": "na GPU",
        "notas": [
            "- **Custo real:** as APIs rodaram na camada gratuita; o Ollama roda no próprio notebook "
            "(RTX 3050, 4 GB), sem custo de API. **Custo se fosse pago:** tokens medidos × preço por "
            "milhão de tokens (configurável em `config.yaml`, seção `comparacao`).",
            "- **Dentro do padrão:** falas com no máximo 2 linhas de 42 caracteres e até 17 caracteres "
            "por segundo, depois do encurtador.",
            "- **Nota humana:** avaliação cega (as opções aparecem embaralhadas, sem o nome do revisor) "
            "numa amostra que prioriza falas em que os revisores discordam."],
    },
    "en": {
        "vazio": "_No reviewer measured yet._",
        "intro": "Test episode: `{nome}` ({dur:.0f} min of video, {falas} lines). Same inputs and same "
                 "prompt for every reviewer (Korean from Whisper, official English subtitles, translations A "
                 "and B from local `qwen3:4b`). Review mode: `{modo}`{triagem}.",
        "cab": ["Reviewer", "Model", "Total time", "Waiting on limits", "Requests",
                "Tokens (input / output)", "Actual cost", "Cost if paid", "Cost per hour of video",
                "Within spec", "Flags", "Glossary adherence", "On-screen text kept",
                "Human score (1–5)"],
        "pendente": "pending", "raciocinio": "reasoning", "desligado": "off",
        "incompleto": "<sub>(shortener incomplete)</sub>", "gpu": "on GPU",
        "notas": [
            "- **Actual cost:** the APIs ran on their free tiers; Ollama runs on the laptop itself "
            "(RTX 3050, 4 GB), with no API cost. **Cost if paid:** measured tokens × price per million "
            "tokens (configurable in `config.yaml`, `comparacao` section).",
            "- **Within spec:** lines with at most 2 rows of 42 characters and up to 17 characters per "
            "second, after the shortener.",
            "- **Human score:** blind evaluation (options appear shuffled, without the reviewer's name) "
            "on a sample that favors lines where the reviewers disagree."],
    },
}

READMES = [("README.md", "pt", "<!-- RESULTADOS:INICIO -->", "<!-- RESULTADOS:FIM -->"),
           ("README.en.md", "en", "<!-- RESULTS:START -->", "<!-- RESULTS:END -->")]


def montar_tabela(metricas, notas, nome, idioma="pt"):
    t = TEXTOS[idioma]
    if not metricas:
        return t["vazio"]
    dur = metricas[0]["duracao_video_min"]
    modo = metricas[0].get("modo_revisao", "completo")
    n_auto = metricas[0].get("aceitas_na_triagem", 0)
    triagem = ""
    if n_auto:
        triagem = (f"; {n_auto} falas em que A e B já concordavam foram aceitas sem IA, iguais para todos"
                   if idioma == "pt" else
                   f"; {n_auto} lines where A and B already agreed were accepted without AI, the same for all")
    L = [t["intro"].format(nome=nome, dur=dur, falas=metricas[0]["falas"], modo=modo, triagem=triagem), "",
         "| " + " | ".join(t["cab"]) + " |",
         "|" + "---|" * len(t["cab"])]
    for m in metricas:
        nota = notas.get(m["provedor"])
        ader = m.get("aderencia_glossario_pct")
        L.append(
            f"| **{m['provedor']}**{'' if m.get('completo', True) else ' ' + t['incompleto']} "
            f"| `{m['modelo']}`{_detalhe(m, t)} | {_fmt_tempo(m['tempo_total_s'])} "
            f"| {_fmt_tempo(m['espera_limites_s'])} | {m['requisicoes']} "
            f"| {_milhar(m['tokens_entrada'], idioma)} / {_milhar(m['tokens_saida'], idioma)} "
            f"| {_usd(m['custo_real_usd'], 2)} "
            f"| {'local' if m.get('local') else _usd(m['custo_se_pago_usd'])} "
            f"| {'local' if m.get('local') else _usd(m['custo_por_hora_video_usd'])} "
            f"| {m['dentro_padrao_pct']:.0f}% | {m['alertas']} "
            f"| {'—' if ader is None else f'{ader:.0f}%'} "
            f"| {_tela(m)} "
            f"| {t['pendente'] if not nota else f'{nota[0]:.2f} (n={nota[1]})'} |")
    return "\n".join(L + [""] + t["notas"])


def atualizar_readme(metricas, notas, nome):
    for arquivo, idioma, ini_m, fim_m in READMES:
        arq = RAIZ / arquivo
        if not arq.exists():
            continue
        texto = arq.read_text(encoding="utf-8")
        if ini_m not in texto or fim_m not in texto:
            print(f"{arquivo} sem as marcas de resultados; pulei.")
            continue
        ini = texto.index(ini_m) + len(ini_m)
        fim = texto.index(fim_m)
        tabela = montar_tabela(metricas, notas, nome, idioma)
        arq.write_text(texto[:ini] + "\n" + tabela + "\n" + texto[fim:], encoding="utf-8")
        print(f"{arquivo} atualizado.")


# ------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser(description="Compara revisores: custo, tempo e resultado.")
    ap.add_argument("--nome", help="nome do episódio (pasta em trabalho/)")
    ap.add_argument("--provedores", nargs="+", help="quais comparar (padrão: todos do config)")
    ap.add_argument("--refazer", nargs="*", default=None, help="mede de novo (todos ou os listados)")
    ap.add_argument("--amostra", type=int, default=30, help="falas na avaliação cega")
    ap.add_argument("--avaliar", action="store_true", help="só junta as notas e refaz a tabela")
    ap.add_argument("--checar", action="store_true", help="só testa chave e modelo de cada revisor")
    ap.add_argument("--nova-amostra", action="store_true", help="gera outra planilha de avaliação cega")
    ap.add_argument("--readme", action="store_true", help="escreve a tabela no README.md")
    ap.add_argument("--config", default=str(RAIZ / "config.yaml"))
    ap.add_argument("--glossario", default=str(RAIZ / "glossario.yaml"))
    args = ap.parse_args()

    if not args.nome and not args.checar:
        ap.error("informe --nome (ou use --checar)")
    carregar_env(RAIZ / ".env")
    cfg = ler_yaml(args.config)
    glossario = ler_yaml(args.glossario)
    qa_cfg = cfg["qa"]
    provs_cfg = cfg.get("comparacao", {}).get("provedores", {})
    provs = args.provedores or list(provs_cfg)

    if args.checar:
        ok = True
        for p in provs:
            try:
                cli = criar_cliente({k: v for k, v in provs_cfg[p].items() if k != "reserva"})
                cli.checar()
                print(f"  OK   {p}: {cli.nome()}")
            except Exception as e:
                ok = False
                print(f"  ERRO {p}: {str(e)[:300]}")
        sys.exit(0 if ok else 1)

    pasta_trab = RAIZ / "trabalho" / args.nome
    pasta = RAIZ / "resultados" / args.nome
    pasta.mkdir(parents=True, exist_ok=True)
    arq_estado, arq_alinh = pasta_trab / "estado.json", pasta_trab / "alinhamento.json"
    if not arq_estado.exists() or not arq_alinh.exists():
        sys.exit(f"Rode antes o traduzir.py para o episódio {args.nome} (faltam as traduções A e B).")
    base = json.loads(arq_estado.read_text(encoding="utf-8"))
    falas = json.loads(arq_alinh.read_text(encoding="utf-8"))
    if not base.get("traducao_ko") and not base.get("traducao_en"):
        sys.exit("O estado.json ainda não tem as traduções A/B. Rode o traduzir.py primeiro.")

    assinatura = _assinatura_entradas(falas, base, cfg.get("revisao"))

    def medicao_atual(prov):
        """Métricas salvas do provedor, só se foram medidas com as entradas de agora."""
        arq_m = pasta / prov / "metricas.json"
        if not arq_m.exists():
            return None
        m = json.loads(arq_m.read_text(encoding="utf-8"))
        if m.get("assinatura_entradas") != assinatura:
            print(f"  {prov}: a medição salva é de entradas antigas; fica fora da tabela até rodar de novo.")
            return None
        return m

    metricas = []
    for p in provs:
        if p not in provs_cfg:
            print(f"  {p}: não está em comparacao.provedores no config; pulando.")
            continue
        if args.avaliar:
            if (m := medicao_atual(p)):
                metricas.append(m)
            continue
        refazer = args.refazer is not None and (not args.refazer or p in args.refazer)
        try:
            metricas.append(rodar_revisor(p, provs_cfg[p], falas, base, glossario, qa_cfg, pasta, refazer,
                                          cfg.get("revisao")))
        except Exception as e:  # um provedor fora do ar não derruba a comparação dos outros
            print(f"  {p}: falhou ({e.__class__.__name__}: {str(e)[:300]}). O progresso fica salvo; "
                  "rode de novo depois para continuar.")

    # junta medições anteriores dos provedores que não rodaram agora (ex.: Gemini medido em outro dia)
    medidos = {m["provedor"] for m in metricas}
    for p in provs_cfg:
        if p not in medidos and (m := medicao_atual(p)):
            metricas.append(m)
    ordem = list(provs_cfg)
    metricas.sort(key=lambda m: ordem.index(m["provedor"]) if m["provedor"] in ordem else 99)

    faltando = [p for p in provs_cfg if p not in {m["provedor"] for m in metricas}]
    if not args.avaliar and faltando and not args.nova_amostra:
        print(f"\nAvaliação cega: espera todos os revisores (faltam: {', '.join(faltando)}). "
              "Use --nova-amostra para gerar só com os que já estão medidos.")
    elif not args.avaliar and len(metricas) >= 2:
        nomes = [m["provedor"] for m in metricas]
        chave_existente = pasta / "avaliacao_cega.chave.json"
        ja_tem_notas = bool(ler_avaliacao(pasta))
        provs_na_chave = set()
        if chave_existente.exists():
            for mapa in json.loads(chave_existente.read_text(encoding="utf-8")).values():
                provs_na_chave |= set(mapa.values())
        if args.nova_amostra or not chave_existente.exists() or (provs_na_chave != set(nomes) and not ja_tem_notas):
            arq_csv, n = gerar_avaliacao_cega(falas, nomes, pasta, args.amostra)
            print(f"\nAvaliação cega: {arq_csv} ({n} falas). Dê notas de 1 a 5 nas colunas nota_P, nota_Q...")
        elif provs_na_chave != set(nomes):
            print("\nAviso: a avaliação cega já tem notas e não inclui todos os revisores. "
                  "Use --nova-amostra para gerar outra (as notas atuais serão substituídas).")

    if not metricas:
        print("\nNenhum revisor com medição completa para estas entradas ainda; nada para tabelar.")
        return
    notas = ler_avaliacao(pasta)
    tabela = montar_tabela(metricas, notas, args.nome)
    (pasta / "comparacao.md").write_text(f"# Comparação de revisores — {args.nome}\n\n{tabela}\n",
                                        encoding="utf-8")
    (pasta / "comparison.en.md").write_text(
        f"# Reviewer comparison — {args.nome}\n\n{montar_tabela(metricas, notas, args.nome, 'en')}\n",
        encoding="utf-8")
    (pasta / "comparacao.json").write_text(
        json.dumps({"metricas": metricas, "notas": notas}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{tabela}\n\nTabela salva em {pasta / 'comparacao.md'}")
    if args.readme:
        atualizar_readme(metricas, notas, args.nome)


if __name__ == "__main__":
    terminal_utf8()
    main()
