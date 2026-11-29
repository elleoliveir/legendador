import nucleo.llm as L
from nucleo import agentes

QA = {"max_linhas": 2, "max_caracteres_linha": 42, "max_cps": 17}
GLOS = {"termos": {"오빠": "oppa"}}


def fala(i, ko="", en=""):
    return {"id": i, "inicio": i * 3000, "fim": i * 3000 + 2500, "ko": ko, "en": en}


def test_triagem_aceita_quando_a_e_b_concordam():
    falas = [fala(1, "안녕", "Hi"), fala(2, "응", "Yeah"), fala(3, "", "Okay")]
    estado = {"traducao_ko": {"1": "Oi, tudo bem?", "2": "É."},
              "traducao_en": {"1": "Oi, tudo bem!", "2": "Pois é, com certeza.", "3": "Tá bom."}}
    assert agentes.triagem(falas, estado, {}) == 1
    assert estado["revisao"] == {"1": {"texto": "Oi, tudo bem?", "escolha": "auto", "alerta": False, "nota": ""}}


def test_triagem_respeita_o_glossario():
    falas = [fala(1, "오빠, 가자", "Oppa, let's go")]
    estado = {"traducao_ko": {"1": "Irmão, vamos"}, "traducao_en": {"1": "Irmão, vamos!"}}
    assert agentes.triagem(falas, estado, GLOS) == 0          # "oppa" sumiu: vai para o revisor


class Revisor:
    def __init__(self, respostas):
        self.respostas, self.sistemas = respostas, []

    def nome(self):
        return "falso"

    def gerar_json(self, sistema, usuario, schema):
        self.sistemas.append(sistema)
        return {"revisoes": self.respostas}


def test_modo_economico_recupera_o_texto_escolhido():
    falas = [fala(1, "가", "Go"), fala(2, "와", "Come"), fala(3, "", "[Title]")]
    estado = {"traducao_ko": {"1": "Vai", "2": "Vem cá"},
              "traducao_en": {"1": "Vá embora agora", "2": "Venha", "3": "[Título]"}}
    cli = Revisor([
        {"id": 1, "escolha": "A", "texto": "", "alerta": False, "nota": ""},
        {"id": 2, "escolha": "fusao", "texto": "Vem aqui", "alerta": True, "nota": "tom"},
        {"id": 3, "escolha": "A", "alerta": False},                             # A vazio: usa B
    ])
    rev = agentes.revisor(cli, falas, {}, estado, lambda: None, QA, tamanho_lote=10)
    assert rev["1"]["texto"] == "Vai" and rev["1"]["escolha"] == "A"
    assert rev["2"]["texto"] == "Vem aqui" and rev["2"]["alerta"]
    assert rev["3"]["texto"] == "[Título]" and rev["3"]["escolha"] == "B"
    assert "VAZIO" in cli.sistemas[0]


def test_modo_completo_usa_o_prompt_antigo_e_ignora_texto_vazio():
    falas = [fala(1, "가", "Go")]
    estado = {"traducao_ko": {"1": "Vai"}, "traducao_en": {"1": "Vai!"}}
    cli = Revisor([{"id": 1, "escolha": "A", "texto": "Vai", "alerta": False, "nota": ""}])
    rev = agentes.revisor(cli, falas, {}, estado, lambda: None, QA, modo="completo")
    assert rev["1"]["escolha"] == "A"                          # sem triagem no modo completo
    assert "VAZIO" not in cli.sistemas[0]


def test_ollama_informa_quanto_esta_na_gpu(monkeypatch):
    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {"models": [{"name": "qwen3:8b", "size": 8_000, "size_vram": 6_000}]}

    monkeypatch.setattr(L.requests, "get", lambda *a, **k: R())
    assert L.Ollama("qwen3:8b").gpu_pct() == 75.0


def test_ollama_envia_num_gpu_so_quando_configurado(monkeypatch):
    corpos = []

    class R:
        status_code = 200
        text = ""

        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": "{}"}}

    monkeypatch.setattr(L.requests, "post", lambda url, json=None, **k: corpos.append(json) or R())
    L.Ollama("qwen3:8b").gerar_json("s", "u", {})
    L.Ollama("qwen3:8b", num_gpu=20).gerar_json("s", "u", {})
    assert "num_gpu" not in corpos[0]["options"] and corpos[1]["options"]["num_gpu"] == 20


def test_letra_no_lugar_do_texto_vira_escolha():
    falas = [fala(1, "가", "Go")]
    estado = {"traducao_ko": {"1": "Vai"}, "traducao_en": {"1": "Vá agora"}}
    cli = Revisor([{"id": 1, "escolha": "fusao", "texto": "B", "alerta": False}])
    rev = agentes.revisor(cli, falas, {}, estado, lambda: None, QA)
    assert rev["1"]["texto"] == "Vá agora" and rev["1"]["escolha"] == "B"


def test_schema_economico_deixa_texto_opcional():
    item = agentes.SCHEMA_REVISAO_ECONOMICO["properties"]["revisoes"]["items"]
    assert "texto" not in item["required"] and "nota" not in item["required"]


def test_traducao_antiga_de_linha_que_virou_so_tela_e_descartada():
    from nucleo import agentes, saida
    # cache da época antes da separação tela/fala: sem registro de fonte
    estado = {"traducao_en": {"1": "[FELIZ]", "2": "Oi"}, "fonte_traducao_en": {"2": "Hi"}}
    descartadas = agentes.invalidar_alteradas(estado, "traducao_en", {"2": "Hi"})
    assert descartadas == ["1"] and estado["traducao_en"] == {"2": "Oi"}
    # e, se ainda houver uma revisão velha nessa linha, ela não vira fala duplicada
    falas = [{"id": 1, "inicio": 0, "fim": 1000, "ko": "", "en": "", "tela": "[HAPPY]"},
             {"id": 2, "inicio": 1000, "fim": 2000, "ko": "", "en": "Hi", "tela": ""}]
    ev = saida.montar_eventos(falas, {"1": {"texto": "[FELIZ]"}, "2": {"texto": "Oi"}},
                              {"1": {"texto": "[FELIZ]"}}, {"max_linhas": 2, "max_caracteres_linha": 42,
                                                            "max_cps": 17})
    assert [t for _, _, t in ev] == ["{\\an8}[FELIZ]", "Oi"]
