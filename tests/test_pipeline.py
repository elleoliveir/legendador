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
    assert "[AD]" in srt and "-->" in srt                  # passou pelo adaptador
    sem = (projeto / "saida" / "demo.revisada.pt-BR.srt").read_text(encoding="utf-8")
    assert "[PT]" in sem and "[AD]" not in sem              # versão de antes do adaptador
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


def test_comparacao_retoma_depois_que_a_cota_acaba(projeto):
    import yaml
    cfg = yaml.safe_load((projeto / "config.yaml").read_text(encoding="utf-8"))
    cfg["comparacao"]["provedores"] = {
        "gama": {"provedor": "simulado", "modelo": "cota2", "tamanho_lote": 1,
                 "preco_entrada": 1.0, "preco_saida": 1.0}}
    (projeto / "config.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    rodar(projeto, "traduzir.py", "--ko", "exemplos/demo.ko.srt", "--en", "exemplos/demo.en.srt")
    pasta = projeto / "resultados" / "demo" / "gama"
    total = len(json.loads((projeto / "trabalho" / "demo" / "alinhamento.json").read_text(encoding="utf-8")))

    feitas = []
    for _ in range(total):                       # cada rodada revisa só 2 falas antes da "cota" acabar
        rodar(projeto, "comparar_revisores.py", "--nome", "demo")
        estado = json.loads((pasta / "estado.json").read_text(encoding="utf-8"))
        feitas.append(len(estado.get("revisao", {})))
        if (pasta / "metricas.json").exists():
            break
    assert feitas[0] == 2 and feitas == sorted(feitas) and feitas[-1] == total   # nunca recomeça do zero
    m = json.loads((pasta / "metricas.json").read_text(encoding="utf-8"))
    assert m["sessoes"] == len(feitas) and m["requisicoes"] >= total


def test_sem_revisor_gera_so_as_traducoes(projeto):
    saida = rodar(projeto, "traduzir.py", "--ko", "exemplos/demo.ko.srt", "--en", "exemplos/demo.en.srt",
                  "--sem-revisor")
    assert "revisor pulado" in saida
    estado = json.loads((projeto / "trabalho" / "demo" / "estado.json").read_text(encoding="utf-8"))
    assert estado["traducao_ko"] and estado["traducao_en"] and "revisao" not in estado


def test_texto_de_tela_vai_para_o_topo_e_nao_entra_na_fala(projeto):
    (projeto / "exemplos" / "tela.en.srt").write_text(
        "1\n00:00:01,000 --> 00:00:03,000\n[Warm-up game] This is a game I've never seen\n\n"
        "2\n00:00:03,500 --> 00:00:05,000\n[Akinator]\n\n"
        "3\n00:00:05,500 --> 00:00:07,000\nYes\n", encoding="utf-8")
    rodar(projeto, "traduzir.py", "--en", "exemplos/tela.en.srt")
    srt = (projeto / "saida" / "tela.pt-BR.srt").read_text(encoding="utf-8")
    assert "{\\an8}[PT] [Warm-up game]" in srt and "{\\an8}[PT] [Akinator]" in srt
    assert "\n[AD] This is a game" in srt                       # a fala sai sem o texto de tela
    estado = json.loads((projeto / "trabalho" / "tela" / "estado.json").read_text(encoding="utf-8"))
    assert "2" not in estado["revisao"] and estado["revisao_tela"]["2"]["texto"] == "[PT] [Akinator]"


def test_adaptar_uma_revisao_da_comparacao(projeto):
    rodar(projeto, "traduzir.py", "--ko", "exemplos/demo.ko.srt", "--en", "exemplos/demo.en.srt")
    rodar(projeto, "comparar_revisores.py", "--nome", "demo", "--provedores", "alfa")
    saida = rodar(projeto, "adaptar.py", "--nome", "demo", "--de", "alfa")
    pasta = projeto / "resultados" / "demo" / "alfa.adaptada"
    assert "[AD]" in (pasta / "legenda.pt-BR.srt").read_text(encoding="utf-8")
    m = json.loads((pasta / "metricas.json").read_text(encoding="utf-8"))
    assert m["adaptadas"] > 0 and m["origem"] == "alfa"
    # a revisão original fica intacta
    orig = json.loads((projeto / "resultados" / "demo" / "alfa" / "estado.json").read_text(encoding="utf-8"))
    assert not any(r.get("adaptada") for r in orig["revisao"].values())
    assert "retomado" in rodar(projeto, "adaptar.py", "--nome", "demo", "--de", "alfa") or "naturalizadas" in saida
    # o revisar.py mostra as duas versões com rótulos claros
    import revisar
    ep = next(e for e in revisar.listar_episodios(projeto) if e["nome"] == "demo")
    rotulos = [x["rotulo"] for x in ep["legendas"]]
    assert "Revisor alfa + adaptador" in rotulos and "Antes do adaptador" in rotulos
