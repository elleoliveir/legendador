from nucleo import transcricao as tr

CFG = {"max_linhas": 2, "max_caracteres_linha": 42}


def w(i, f, t, p=0.9):
    return {"inicio": i, "fim": f, "texto": t, "prob": p}


def test_remove_alucinacao_com_espacamento_diferente():
    palavras = [w(0, 500, " 안녕"), w(9000, 9500, " 시청해"), w(9500, 10000, " 주셔서"), w(10000, 10500, " 감사합니다.")]
    limpas = tr.remover_alucinacoes(palavras, ["시청해주셔서 감사합니다"])
    assert [x["texto"] for x in limpas] == [" 안녕"]


def test_corta_loop_de_repeticao():
    palavras = [w(i * 300, i * 300 + 250, " 네") for i in range(6)]
    assert len(tr.remover_alucinacoes(palavras, [])) == 3


def test_corrige_palavra_esticada():
    palavras = tr.corrigir_palavras_esticadas([w(1000, 9000, " 대박!")])
    assert palavras[0]["inicio"] > 8000


def test_corta_na_pausa_e_na_pontuacao():
    palavras = [w(0, 300, " 오빠,"), w(350, 700, " 어디"), w(750, 1100, " 가?"),
                w(1200, 1500, " 선배님이"), w(1550, 1900, " 늦지"), w(1950, 2400, " 말래."),
                w(4000, 4400, " 진짜"), w(4450, 4900, " 몰랐어.")]
    grupos = tr.montar_legendas(palavras, CFG)
    textos = [tr._juntar(g) for g in grupos]
    assert textos == ["오빠, 어디 가?", "선배님이 늦지 말래.", "진짜 몰랐어."]


def test_tempos_respeitam_proxima_legenda_e_duracao_minima():
    grupos = [[w(0, 200, " 네")], [w(600, 900, " 아니")]]
    legendas = tr.tempos_das_legendas(grupos, {})
    assert legendas[0]["fim"] <= 600 - 80
    assert legendas[1]["fim"] - legendas[1]["inicio"] >= 1000
