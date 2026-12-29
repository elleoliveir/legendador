import json

import pytest

import nucleo.llm as L
from nucleo.agentes import processar_em_lotes


def test_extrai_json_de_bloco_markdown():
    assert L._extrair_json('blá ```json\n{"a": 1}\n``` fim') == {"a": 1}


def test_extrai_json_ignorando_pensamento():
    assert L._extrair_json('<think>hmm {"x": 0}</think>{"a": 2}') == {"a": 2}


def test_sem_json_vira_valueerror():
    with pytest.raises(ValueError):
        L._extrair_json("sem nada aqui")


def test_segundos():
    assert L._segundos("7.66s") == pytest.approx(7.66)
    assert L._segundos("1m2.5s") == pytest.approx(62.5)
    assert L._segundos("12") == 12


def test_estimativa_de_tokens_pesa_coreano():
    assert L.estimar_tokens("안녕하세요" * 10) > L.estimar_tokens("hello" * 10)


class Resp:
    def __init__(self, code, corpo, cab=None):
        self.status_code, self._c, self.headers = code, corpo, cab or {}
        self.text = json.dumps(corpo)

    def json(self):
        return self._c


@pytest.fixture
def relogio(monkeypatch):
    agora = [1000.0]
    monkeypatch.setattr(L.time, "time", lambda: agora[0])
    monkeypatch.setattr(L.time, "sleep", lambda s: agora.__setitem__(0, agora[0] + s))
    monkeypatch.setenv("GROQ_API_KEY", "teste")
    return agora


def _groq(**kw):
    cfg = {"provedor": "openai", "url": "https://api.groq.com/openai/v1", "chave": "GROQ_API_KEY",
           "modelo": "openai/gpt-oss-120b", "pausa_entre_chamadas": 0, **kw}
    return L.criar_cliente(cfg)


def test_groq_espaca_pedidos_pelo_limite_de_tokens(relogio, monkeypatch):
    instantes = []

    def post(*a, **k):
        instantes.append(relogio[0])
        return Resp(200, {"choices": [{"message": {"content": '{"ok": 1}'}}],
                          "usage": {"prompt_tokens": 3000, "completion_tokens": 1500}})

    monkeypatch.setattr(L.requests, "post", post)
    cli = _groq(limite_tokens_minuto=8000)
    for _ in range(3):
        cli.gerar_json("s", "x" * 8000, {})
    assert instantes[1] - instantes[0] >= 59          # 4.500 tokens por pedido: só um por minuto
    assert cli.uso["requisicoes"] == 3 and cli.uso["tokens_entrada"] == 9000


def test_groq_recusa_lote_que_nunca_caberia(relogio):
    with pytest.raises(L.LoteGrandeDemais):
        _groq(limite_tokens_minuto=8000).gerar_json("s", "y" * 40000, {})


def test_limite_diario_curto_espera_e_tenta_de_novo(relogio, monkeypatch):
    respostas = [Resp(429, {"error": {"message": "tokens per day (TPD) ... Please try again in 1m30s."}}),
                 Resp(200, {"choices": [{"message": {"content": '{"ok": 2}'}}]})]
    monkeypatch.setattr(L.requests, "post", lambda *a, **k: respostas.pop(0))
    cli = _groq()
    assert cli.gerar_json("s", "u", {}) == {"ok": 2}
    assert cli.uso["espera_s"] >= 90


def test_cota_esgotada_aciona_reserva(relogio, monkeypatch):
    monkeypatch.setattr(L.requests, "post", lambda *a, **k: Resp(429, {"message": "Monthly quota exceeded"}))
    cli = _groq(reserva={"provedor": "simulado", "modelo": "reserva"})
    resp = cli.gerar_json("s", 'FALAS PARA TRADUZIR:\n[{"id": 1, "texto": "oi"}]',
                          {"properties": {"traducoes": {}}})
    assert resp == {"traducoes": [{"id": 1, "texto": "[PT] oi"}]}
    assert cli.trocou and cli.uso["requisicoes"] == 1


def test_lote_grande_demais_e_dividido():
    chamadas = []

    def func(lote):
        chamadas.append(len(lote))
        if len(lote) > 2:
            raise L.LoteGrandeDemais("grande")
        return {f["id"]: "ok" for f in lote}

    falas = [{"id": i} for i in range(1, 9)]
    feito = processar_em_lotes(falas, 8, {}, "x", func, "teste", lambda: None)
    assert len(feito) == 8 and max(c for c in chamadas if c <= 2) == 2


def test_schema_estrito_fecha_objetos_e_exige_tudo():
    schema = {"type": "object", "properties": {
        "itens": {"type": "array", "items": {"type": "object",
                                             "properties": {"id": {"type": "integer"}, "nota": {"type": "string"}},
                                             "required": ["id"]}}}}
    e = L.schema_estrito(schema)
    item = e["properties"]["itens"]["items"]
    assert e["additionalProperties"] is False and item["additionalProperties"] is False
    assert item["required"] == ["id", "nota"]
    assert item["properties"]["nota"]["type"] == ["string", "null"]       # opcional vira anulável
    assert item["properties"]["id"]["type"] == "integer"
    assert "additionalProperties" not in schema          # não altera o original


def test_pede_schema_estrito_e_raciocinio(relogio, monkeypatch):
    corpos = []

    def post(*a, json=None, **k):
        corpos.append(json)
        return Resp(200, {"choices": [{"message": {"content": '{"ok": 1}'}}]})

    monkeypatch.setattr(L.requests, "post", post)
    _groq(raciocinio="low").gerar_json("s", "u", {"type": "object", "properties": {"ok": {"type": "integer"}}})
    rf = corpos[0]["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["strict"] is True
    assert corpos[0]["reasoning_effort"] == "low"


def test_recua_formato_quando_a_api_recusa(relogio, monkeypatch):
    corpos = []
    respostas = [Resp(400, {"message": "strict mode not supported for this model"}),
                 Resp(400, {"message": "response_format json_schema is not supported"}),
                 Resp(200, {"choices": [{"message": {"content": '{"ok": 3}'}}]})]

    def post(*a, json=None, **k):
        corpos.append(json)
        return respostas.pop(0)

    monkeypatch.setattr(L.requests, "post", post)
    cli = _groq()
    assert cli.gerar_json("s", "u", {"type": "object"}) == {"ok": 3}
    assert [c["response_format"]["type"] for c in corpos] == ["json_schema", "json_schema", "json_object"]
    assert cli.formato == "json_object" and "schema" in corpos[-1]["messages"][0]["content"]


def test_gemini_traduz_nivel_de_raciocinio():
    types = pytest.importorskip("google.genai.types")
    g = L.Gemini.__new__(L.Gemini)
    g.raciocinio, g.modelo = "low", "gemini-3.8-flash"
    assert g._config_raciocinio(types).thinking_level == types.ThinkingLevel.LOW
    g.modelo = "gemini-2.5-flash"
    assert g._config_raciocinio(types).thinking_budget == 1024
    g.raciocinio = None
    assert g._config_raciocinio(types) is None


def test_gemini_tem_timeout_e_sem_retentativas_internas(monkeypatch):
    genai = pytest.importorskip("google.genai")
    monkeypatch.setenv("GEMINI_API_KEY", "teste")
    capturado = {}
    monkeypatch.setattr(genai, "Client", lambda **kw: capturado.update(kw) or object())
    L.Gemini("gemini-3.8-flash", timeout_s=60)
    op = capturado["http_options"]
    assert op.timeout == 60_000 and op.retry_options.attempts == 1


def test_gemini_504_tenta_de_novo_troca_de_modelo_e_cai_para_a_reserva(relogio, monkeypatch):
    genai = pytest.importorskip("google.genai")
    monkeypatch.setenv("GEMINI_API_KEY", "teste")
    modelos = []

    class Modelos:
        def generate_content(self, model, **kw):
            modelos.append(model)
            raise RuntimeError("504 DEADLINE_EXCEEDED. Deadline expired before operation could complete.")

    class Cli:
        models = Modelos()

    monkeypatch.setattr(genai, "Client", lambda **kw: Cli())
    g = L.Gemini("gemini-3.8-flash", reservas=["gemini-3.7-flash"], pausa_entre_chamadas=0)
    with pytest.raises(L.ErroModelo, match="instável"):
        g.gerar_json("s", "u", {"type": "object"})
    assert "gemini-3.7-flash" in modelos            # trocou de modelo antes de desistir
    assert len(modelos) < 15                        # e não fica tentando para sempre


def test_url_do_ollama_vem_do_config_da_variavel_ou_do_padrao(monkeypatch):
    monkeypatch.delenv("OLLAMA_URL", raising=False)
    assert L.criar_cliente({"provedor": "ollama", "modelo": "m"}).url == "http://localhost:11434"
    monkeypatch.setenv("OLLAMA_URL", "http://ollama:11434/")    # o docker-compose.yml define assim
    assert L.criar_cliente({"provedor": "ollama", "modelo": "m"}).url == "http://ollama:11434"
    cfg = {"provedor": "ollama", "modelo": "m", "url": "http://outro:1234"}
    assert L.criar_cliente(cfg).url == "http://outro:1234"      # o config.yaml tem prioridade


def test_gemini_desativado_sai_da_fila(relogio, monkeypatch):
    genai = pytest.importorskip("google.genai")
    monkeypatch.setenv("GEMINI_API_KEY", "teste")
    modelos = []

    class Modelos:
        def generate_content(self, model, **kw):
            modelos.append(model)
            if model == "gemini-velho":
                raise RuntimeError("404 NOT_FOUND. This model models/gemini-velho is no longer available.")

            class R:
                text, usage_metadata = '{"ok": true}', None
            return R()

    class Cli:
        models = Modelos()

    monkeypatch.setattr(genai, "Client", lambda **kw: Cli())
    g = L.Gemini("gemini-velho", reservas=["gemini-novo"], pausa_entre_chamadas=0)
    assert g.gerar_json("s", "u", {"type": "object"}) == {"ok": True}
    assert modelos == ["gemini-velho", "gemini-novo"] and "gemini-velho" not in g.fila


def test_429_grava_o_corpo_da_resposta_no_log_uma_vez(relogio, monkeypatch, capsys):
    corpo = {"error": {"message": "google/gemma-4-31b-it:free is temporarily rate-limited upstream.",
                       "metadata": {"provider_name": "Google AI Studio"}}}
    respostas = [Resp(429, corpo), Resp(429, corpo),
                 Resp(200, {"choices": [{"message": {"content": '{"ok": 3}'}}]})]
    monkeypatch.setattr(L.requests, "post", lambda *a, **k: respostas.pop(0))
    assert _groq().gerar_json("s", "u", {}) == {"ok": 3}
    log = capsys.readouterr().out
    assert log.count("resposta 429:") == 1                  # o mesmo corpo não se repete no log
    assert "rate-limited upstream" in log and "Google AI Studio" in log


def test_trecho_da_resposta_junta_as_primeiras_linhas_e_corta():
    assert L.trecho_da_resposta("a\n\n b \nc\nd\ne") == "a | b | c | d"
    assert L.trecho_da_resposta("x" * 500, max_caracteres=10) == "x" * 10 + "..."
    assert L.trecho_da_resposta(None) == ""
