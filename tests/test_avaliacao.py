import csv
import json

from nucleo import avaliacao


def _falas(n):
    return [{"id": i, "inicio": i * 1000, "ko": f"ko {i}", "en": f"en {i}"} for i in range(n)]


def _linhas(arq):
    return list(csv.DictReader(open(arq, encoding="utf-8-sig"), delimiter=";"))


def test_prioriza_as_falas_da_lista_e_embaralha_as_versoes(tmp_path):
    falas = _falas(20)
    antes = {str(i): {"texto": f"fala {i}"} for i in range(20)}
    depois = {str(i): {"texto": f"fala {i}" + (" nova" if i < 10 else "")} for i in range(20)}
    arq, chave = tmp_path / "a.csv", tmp_path / "a.chave.json"
    n = avaliacao.gerar(falas, {"so": antes, "com": depois}, arq, chave, 4, prioridade={"3", "7", "15"})
    assert n == 4
    ids = [int(linha["id"]) for linha in _linhas(arq)]
    assert {3, 7} <= set(ids)                     # as priorizadas que mudaram vêm primeiro
    assert 15 not in ids                           # priorizada, mas igual nas duas: não diz nada
    assert all(i < 10 for i in ids)                # completa com as que discordam
    assert ids == sorted(ids)                      # em ordem de tempo
    mapas = json.loads(chave.read_text(encoding="utf-8")).values()
    assert all(set(m) == {"P", "Q"} and set(m.values()) == {"so", "com"} for m in mapas)


def test_completa_com_falas_iguais_quando_faltam_diferentes(tmp_path):
    falas = _falas(6)
    v = {str(i): {"texto": f"fala {i}"} for i in range(6)}
    w = {**v, "2": {"texto": "outra"}}
    arq, chave = tmp_path / "a.csv", tmp_path / "a.chave.json"
    assert avaliacao.gerar(falas, {"a": v, "b": w}, arq, chave, 3) == 3
    assert "2" in [linha["id"] for linha in _linhas(arq)]


def test_medias_por_versao_aceitam_virgula_e_ignoram_vazias(tmp_path):
    arq, chave = tmp_path / "a.csv", tmp_path / "a.chave.json"
    chave.write_text(json.dumps({"1": {"P": "a", "Q": "b"}, "2": {"P": "b", "Q": "a"}}), encoding="utf-8")
    with open(arq, "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.writer(fp, delimiter=";")
        w.writerow(["id", "nota_P", "nota_Q", "comentario"])
        w.writerow(["1", "5", "2", ""])
        w.writerow(["2", "4,5", "", "sem nota no Q"])
    assert avaliacao.ler(arq, chave) == {"a": (5.0, 1), "b": (3.25, 2)}
    assert avaliacao.versoes_na_chave(chave) == {"a", "b"}
