"""Avaliação cega: uma planilha com as versões de cada fala embaralhadas e a chave num arquivo à parte.

Serve para comparar revisores (comparar_revisores.py) e o revisor com e sem o adaptador
(adaptar.py --avaliacao-cega). Quem dá as notas vê só as opções P, Q, R...; a chave diz de
qual versão é cada opção e só é lida na hora de calcular as médias.
"""
import csv
import json
import random

ROTULOS = "PQRSTUVW"


def _tempo(t):
    h, t = divmod(t, 3600000)
    m, t = divmod(t, 60000)
    return f"{h:02d}:{m:02d}:{t // 1000:02d}"


def gerar(falas, versoes, arq_csv, arq_chave, n, semente=42, prioridade=None):
    """Sorteia n falas e grava a planilha e a chave.

    versoes: {nome: revisao}, em que revisao é {id: {"texto": ...}} (o estado["revisao"]).
    Prioriza as falas em que as versões discordam; com prioridade (um conjunto de ids),
    sorteia primeiro entre as que discordam e estão nele. Devolve o número de falas."""
    nomes = list(versoes)
    candidatas = [f for f in falas if (f["ko"] or f["en"])
                  and all(versoes[v].get(str(f["id"]), {}).get("texto") for v in nomes)]
    discordam = [f for f in candidatas
                 if len({versoes[v][str(f["id"])]["texto"] for v in nomes}) > 1]
    rnd = random.Random(semente)
    preferidas = discordam if prioridade is None else [f for f in discordam if str(f["id"]) in prioridade]
    amostra = rnd.sample(preferidas, min(n, len(preferidas)))
    for grupo in (discordam, candidatas):
        if len(amostra) < n:
            resto = [f for f in grupo if f not in amostra]
            amostra += rnd.sample(resto, min(n - len(amostra), len(resto)))
    amostra.sort(key=lambda f: f["inicio"])

    rotulos = list(ROTULOS)[:len(nomes)]
    chave = {}
    with open(arq_csv, "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.writer(fp, delimiter=";")
        w.writerow(["id", "tempo", "coreano", "ingles"] +
                   [f"opcao_{r}" for r in rotulos] + [f"nota_{r}" for r in rotulos] + ["comentario"])
        for f in amostra:
            ordem = nomes[:]
            rnd.shuffle(ordem)
            chave[str(f["id"])] = dict(zip(rotulos, ordem, strict=True))
            w.writerow([f["id"], _tempo(f["inicio"]), f["ko"], f["en"]] +
                       [versoes[v][str(f["id"])]["texto"] for v in ordem] +
                       [""] * len(rotulos) + [""])
    arq_chave.write_text(json.dumps(chave, indent=1), encoding="utf-8")
    return len(amostra)


def versoes_na_chave(arq_chave):
    """Nomes das versões que a chave embaralhou (sem dizer qual opção é qual)."""
    nomes = set()
    if arq_chave.exists():
        for mapa in json.loads(arq_chave.read_text(encoding="utf-8")).values():
            nomes |= set(mapa.values())
    return nomes


def ler(arq_csv, arq_chave):
    """Médias das notas por versão: {nome: (média, quantas notas)}."""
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
            for rotulo, versao in mapa.items():
                bruto = (linha.get(f"nota_{rotulo}") or "").strip().replace(",", ".")
                if bruto:
                    try:
                        notas.setdefault(versao, []).append(float(bruto))
                    except ValueError:
                        pass
    return {v: (sum(x) / len(x), len(x)) for v, x in notas.items() if x}
