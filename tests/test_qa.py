from nucleo import qa

CFG = {"max_linhas": 2, "max_caracteres_linha": 42, "max_cps": 17}


def test_texto_curto_fica_numa_linha():
    assert qa.quebrar_linhas("Oi, tudo bem?", 42) == ["Oi, tudo bem?"]


def test_quebra_em_duas_linhas_equilibradas():
    texto = "Eu realmente não sabia que tudo isso ia acontecer com a gente hoje"
    linhas = qa.quebrar_linhas(texto, 42)
    assert len(linhas) == 2
    assert all(len(linha) <= 42 for linha in linhas)
    assert abs(len(linhas[0]) - len(linhas[1])) < 12


def test_checar_aponta_leitura_rapida():
    falas = [{"id": 1, "inicio": 0, "fim": 1000}]
    _, problemas = qa.checar(falas, {"1": "Uma frase bem comprida para um segundo só"}, CFG)
    assert "leitura rápida" in problemas["1"][0]


def test_checar_aceita_fala_dentro_do_padrao():
    falas = [{"id": 1, "inicio": 0, "fim": 3000}]
    _, problemas = qa.checar(falas, {"1": "Vamos jogar!"}, CFG)
    assert problemas == {}


def test_corrigir_sobreposicao():
    falas = [{"id": 1, "inicio": 0, "fim": 2500}, {"id": 2, "inicio": 2000, "fim": 4000}]
    ajustes = qa.corrigir_tempos(falas)
    assert ajustes and falas[0]["fim"] == 1960


def test_nao_encolhe_fala_ate_sumir():
    falas = [{"id": 1, "inicio": 0, "fim": 2500}, {"id": 2, "inicio": 100, "fim": 4000}]
    assert qa.corrigir_tempos(falas) == []
