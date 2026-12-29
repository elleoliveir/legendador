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
    # a rodada retomada não gastou nada, mas as métricas ainda contam o custo da primeira
    m2 = json.loads((pasta / "metricas.json").read_text(encoding="utf-8"))
    assert m2["requisicoes"] == m["requisicoes"] > 0 and m2["tokens_entrada"] == m["tokens_entrada"]
    # o revisar.py mostra as duas versões com rótulos claros
    import revisar
    ep = next(e for e in revisar.listar_episodios(projeto) if e["nome"] == "demo")
    rotulos = [x["rotulo"] for x in ep["legendas"]]
    assert "Revisor alfa + adaptador" in rotulos and "Antes do adaptador" in rotulos


def test_avaliacao_cega_do_adaptador(projeto):
    rodar(projeto, "traduzir.py", "--ko", "exemplos/demo.ko.srt", "--en", "exemplos/demo.en.srt")
    rodar(projeto, "comparar_revisores.py", "--nome", "demo", "--provedores", "alfa")
    rodar(projeto, "adaptar.py", "--nome", "demo", "--de", "alfa")
    pasta = projeto / "resultados" / "demo" / "alfa.adaptada"
    assert "opções P e Q" in rodar(projeto, "adaptar.py", "--nome", "demo", "--de", "alfa",
                                   "--avaliacao-cega", "--amostra", "3")
    linhas = list(csv.reader(open(pasta / "avaliacao_cega.csv", encoding="utf-8-sig"), delimiter=";"))
    cab = linhas[0]
    assert cab[4:] == ["opcao_P", "opcao_Q", "nota_P", "nota_Q", "comentario"] and len(linhas) == 4
    # a planilha não diz qual versão é qual; o teste dá 5 ao adaptador e 3 ao revisor pela chave
    chave = json.loads((pasta / "avaliacao_cega.chave.json").read_text(encoding="utf-8"))
    for linha in linhas[1:]:
        mapa = chave[linha[0]]
        assert "[AD]" in linha[cab.index("opcao_" + next(r for r, v in mapa.items() if "adaptador" in v))]
        for rotulo, versao in mapa.items():
            linha[cab.index(f"nota_{rotulo}")] = "5" if "adaptador" in versao else "3"
    with open(pasta / "avaliacao_cega.csv", "w", newline="", encoding="utf-8-sig") as fp:
        csv.writer(fp, delimiter=";").writerows(linhas)

    saida = rodar(projeto, "adaptar.py", "--nome", "demo", "--de", "alfa", "--avaliar")
    assert "revisor: 3,00 (n=3)" in saida and "revisor + adaptador: 5,00 (n=3)" in saida
    m = json.loads((pasta / "metricas.json").read_text(encoding="utf-8"))
    assert m["nota_humana"]["revisor + adaptador"] == {"media": 5.0, "n": 3}
    # gerar de novo não apaga as notas já dadas
    assert "já tem notas" in rodar(projeto, "adaptar.py", "--nome", "demo", "--de", "alfa", "--avaliacao-cega")
    assert "5" in (pasta / "avaliacao_cega.csv").read_text(encoding="utf-8-sig")


def test_modelo_unico_para_quando_a_cota_acaba_e_retoma(projeto):
    rodar(projeto, "traduzir.py", "--ko", "exemplos/demo.ko.srt", "--en", "exemplos/demo.en.srt")
    rodar(projeto, "comparar_revisores.py", "--nome", "demo", "--provedores", "alfa")
    # "cota2": 1 resumo + 1 bloco, e a cota acaba no bloco 2; sem reserva, para em vez de trocar
    r = subprocess.run([sys.executable, "adaptar.py", "--nome", "demo", "--de", "alfa", "--modelo-unico", "cota2"],
                       cwd=projeto, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode != 0 and "progresso está salvo" in r.stderr
    pasta = projeto / "resultados" / "demo" / "alfa.adaptada"
    estado = json.loads((pasta / "estado.json").read_text(encoding="utf-8"))
    assert len(estado["adaptacao_blocos"]) == 1 and estado["medicao"]["requisicoes"] == 2
    assert not (pasta / "metricas.json").exists()

    saida = rodar(projeto, "adaptar.py", "--nome", "demo", "--de", "alfa", "--modelo-unico", "adaptador")
    assert "bloco 1/" in saida and "já feito (retomado)" in saida
    m = json.loads((pasta / "metricas.json").read_text(encoding="utf-8"))
    assert m["adaptador"] == "simulado:adaptador" and m["requisicoes"] > 2   # soma as duas rodadas
    assert m["modelo_revisao"] == "a"                                       # o revisor alfa usa o modelo "a"



def test_modelo_unico_usa_o_provedor_da_reserva_quando_e_o_modelo_dela():
    import adaptar
    acfg = {"provedor": "gemini", "modelo": "gemini-3.8-flash", "modelos_reserva": ["gemini-3.7-flash"],
            "temperatura": 0.4, "raciocinio": "low", "tamanho_bloco": 120,
            "reserva": {"provedor": "openai", "url": "https://openrouter.ai/api/v1", "chave": "OPENROUTER_API_KEY",
                        "modelo": "google/gemma-4-31b-it:free", "temperatura": 0.4, "pausa_entre_chamadas": 3.5}}
    so_gemini = adaptar.modelo_unico(acfg, "gemini-3.7-flash")
    assert so_gemini["provedor"] == "gemini" and so_gemini["modelo"] == "gemini-3.7-flash"
    assert "reserva" not in so_gemini and "modelos_reserva" not in so_gemini and so_gemini["resumo_obrigatorio"]
    gemma = adaptar.modelo_unico(acfg, "google/gemma-4-31b-it:free")
    assert gemma["provedor"] == "openai" and gemma["url"].startswith("https://openrouter.ai")
    assert gemma["chave"] == "OPENROUTER_API_KEY" and "raciocinio" not in gemma
    assert gemma["tamanho_bloco"] == 120 and "reserva" not in gemma and "modelos_reserva" not in gemma
    outro = adaptar.modelo_unico(acfg, "nvidia/nemotron-3-ultra-550b-a55b:free")   # outro :free da OpenRouter
    assert outro["provedor"] == "openai" and outro["modelo"] == "nvidia/nemotron-3-ultra-550b-a55b:free"
