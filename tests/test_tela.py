import json

from nucleo import agentes, saida, tela

QA = {"max_linhas": 2, "max_caracteres_linha": 42, "max_cps": 17}


def test_separa_texto_de_tela_da_fala():
    assert tela.separar("[Jogo de aquecimento] Este é um jogo que nunca vi") == \
        (["[Jogo de aquecimento]"], "Este é um jogo que nunca vi")
    assert tela.separar("(Em Snowdrop) Eu era Young-ro") == (["(Em Snowdrop)"], "Eu era Young-ro")
    assert tela.separar("[Akinator] [Jogo que adivinha personagens]") == \
        (["[Akinator]", "[Jogo que adivinha personagens]"], "")
    assert tela.separar("Só fala, sem tela") == ([], "Só fala, sem tela")
    # parêntese que começou na linha anterior
    assert tela.separar("Dish washing ending AGAIN) I think I know now") == \
        (["Dish washing ending AGAIN)"], "I think I know now")
    assert tela.separar("I know (Laughing") == (["(Laughing"], "I know")


def test_separar_camadas_marca_a_origem():
    falas = [{"id": 1, "ko": "안녕", "en": "[Intro] Hello"}, {"id": 2, "ko": "", "en": "(Laughs)"},
             {"id": 3, "ko": "응", "en": "Yes"}]
    tela.separar_camadas(falas)
    assert [(f["en"], f["tela"], f["tela_origem"]) for f in falas] == [
        ("Hello", "[Intro]", "en"), ("", "(Laughs)", "en"), ("Yes", "", "")]
    assert falas[0]["ko"] == "안녕"


class Falso:
    def __init__(self, resposta):
        self.resposta, self.pedidos = resposta, []

    def nome(self):
        return "falso"

    def gerar_json(self, sistema, usuario, schema):
        self.pedidos.append((sistema, usuario))
        return self.resposta(usuario)


def test_traduz_e_revisa_texto_de_tela():
    falas = [{"id": 1, "ko": "", "en": "", "tela": "[Warm-up game]", "tela_origem": "en"},
             {"id": 2, "ko": "", "en": "", "tela": "(Laughs)", "tela_origem": "en"}]
    estado = {}
    trad = Falso(lambda u: {"traducoes": [{"id": 1, "texto": "[Jogo de aquecimento]"},
                                         {"id": 2, "texto": "(Rindo)"}]})
    tela.tradutor_tela(trad, falas, {}, estado, lambda: None)
    assert estado["traducao_tela"] == {"1": "[Jogo de aquecimento]", "2": "(Rindo)"}
    rev = Falso(lambda u: {"telas": [{"id": 1, "texto": ""}, {"id": 2, "texto": "(Rindo muito)"}]})
    tela.revisor_tela(rev, falas, {}, estado, lambda: None)
    assert estado["revisao_tela"]["1"] == {"texto": "[Jogo de aquecimento]", "corrigido": False}
    assert estado["revisao_tela"]["2"] == {"texto": "(Rindo muito)", "corrigido": True}
    assert "VAZIO" in rev.pedidos[0][0]


def test_traducao_descartada_quando_a_origem_muda():
    estado = {"traducao_en": {"1": "velha", "2": "ok"}, "fonte_traducao_en": {"1": "[Tela] Hi", "2": "Yes"}}
    descartadas = agentes.invalidar_alteradas(estado, "traducao_en", {"1": "Hi", "2": "Yes"})
    assert descartadas == ["1"] and estado["traducao_en"] == {"2": "ok"}


def test_saida_poe_tela_no_topo_e_fala_embaixo(tmp_path):
    falas = [{"id": 1, "inicio": 0, "fim": 2000, "en": "This is a game"}, {"id": 2, "inicio": 2500, "fim": 4000}]
    revisao = {"1": {"texto": "Este é um jogo que nunca vi"}}
    rev_tela = {"1": {"texto": "[Jogo de aquecimento]"}, "2": {"texto": "[Akinator]"}}
    eventos = saida.montar_eventos(falas, revisao, rev_tela, QA)
    assert eventos == [(0, 2000, "{\\an8}[Jogo de aquecimento]"), (0, 2000, "Este é um jogo que nunca vi"),
                       (2500, 4000, "{\\an8}[Akinator]")]
    saida.escrever_srt(eventos, tmp_path / "x.srt")
    srt = (tmp_path / "x.srt").read_text(encoding="utf-8")
    assert "00:00:02,500 --> 00:00:04,000\n{\\an8}[Akinator]" in srt
    junto = saida.montar_eventos(falas, revisao, rev_tela, QA, "junto")
    assert junto[0] == (0, 2000, "[Jogo de aquecimento]\nEste é um jogo que nunca vi")


def test_revisor_ignora_falas_so_de_tela():
    falas = [{"id": 1, "inicio": 0, "fim": 2000, "ko": "", "en": "", "tela": "[X]"},
             {"id": 2, "inicio": 3000, "fim": 5000, "ko": "가", "en": "Go"}]
    estado = {"traducao_ko": {"2": "Vai"}, "traducao_en": {"2": "Vá"}}
    cli = Falso(lambda u: {"revisoes": [{"id": json.loads(u[u.index("["):])[0]["id"], "escolha": "A",
                                         "texto": "", "alerta": False, "nota": ""}]})
    rev = agentes.revisor(cli, falas, {}, estado, lambda: None, QA)
    assert set(rev) == {"2"} and len(cli.pedidos) == 1
