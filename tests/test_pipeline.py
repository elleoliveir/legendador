import csv
import json
import subprocess
import sys


def rodar(projeto, *args):
    r = subprocess.run([sys.executable, *args], cwd=projeto, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def test_traducao_ponta_a_ponta(projeto):
    rodar(projeto, "traduzir.py", "--ko", "exemplos/demo.ko.srt", "--en", "exemplos/demo.en.srt")
    srt = (projeto / "saida" / "demo.pt-BR.srt").read_text(encoding="utf-8")
    assert "[PT]" in srt and "-->" in srt
    estado = json.loads((projeto / "trabalho" / "demo" / "estado.json").read_text(encoding="utf-8"))
    assert estado["traducao_ko"] and estado["traducao_en"] and estado["revisao"]
    # rodar de novo retoma o progresso salvo
    assert "já concluído" in rodar(projeto, "traduzir.py", "--ko", "exemplos/demo.ko.srt",
                                   "--en", "exemplos/demo.en.srt")


def test_comparacao_de_revisores_com_avaliacao_cega(projeto):
    rodar(projeto, "traduzir.py", "--ko", "exemplos/demo.ko.srt", "--en", "exemplos/demo.en.srt")
    saida = rodar(projeto, "comparar_revisores.py", "--nome", "demo", "--amostra", "3")
    assert "| **alfa** |" in saida and "| **beta** |" in saida

    pasta = projeto / "resultados" / "demo"
    linhas = list(csv.reader(open(pasta / "avaliacao_cega.csv", encoding="utf-8-sig"), delimiter=";"))
    cab = linhas[0]
    for linha in linhas[1:]:
        for i, nome in enumerate(cab):
            if nome.startswith("nota_"):
                linha[i] = "4"
    with open(pasta / "avaliacao_cega.csv", "w", newline="", encoding="utf-8-sig") as fp:
        csv.writer(fp, delimiter=";").writerows(linhas)

    rodar(projeto, "comparar_revisores.py", "--nome", "demo", "--avaliar", "--readme")
    tabela = (pasta / "comparacao.md").read_text(encoding="utf-8")
    assert "4.00 (n=" in tabela
    assert "| **alfa** |" in (projeto / "README.md").read_text(encoding="utf-8")
    readme_en = (projeto / "README.en.md").read_text(encoding="utf-8")
    assert "| **alfa** |" in readme_en and "Human score" in readme_en


def test_provedor_medido_depois_entra_na_mesma_tabela(projeto):
    rodar(projeto, "traduzir.py", "--ko", "exemplos/demo.ko.srt", "--en", "exemplos/demo.en.srt")
    rodar(projeto, "comparar_revisores.py", "--nome", "demo", "--provedores", "alfa")
    saida = rodar(projeto, "comparar_revisores.py", "--nome", "demo", "--provedores", "beta")
    assert "| **alfa** |" in saida and "| **beta** |" in saida
    assert (projeto / "resultados" / "demo" / "avaliacao_cega.csv").exists()
