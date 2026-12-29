import pytest

from nucleo import adaptador
from nucleo.llm import ErroModelo
from nucleo.simulado import Simulado

QA = {"max_linhas": 2, "max_caracteres_linha": 42, "max_cps": 17}


def _falas(n):
    return [{"id": i, "inicio": i * 3000, "fim": i * 3000 + 2500, "ko": f"ko {i}", "en": f"en {i}"}
            for i in range(n)]


def _estado(n):
    return {"revisao": {str(i): {"texto": f"[PT] fala {i}", "escolha": "B"} for i in range(n)}}


def test_blocos_de_tamanho_parecido():
    assert adaptador.dividir_em_blocos(316, 120) == [(0, 106), (106, 212), (212, 316)]
    assert adaptador.dividir_em_blocos(50, 120) == [(0, 50)]
    assert adaptador.dividir_em_blocos(50, 0) == [(0, 50)]
    assert adaptador.dividir_em_blocos(0, 10) == []


def test_travas_descartam_mudancas_ruins():
    ordem = [1, 2, 3, 4]
    antes = {1: "Oi, sou a Jisoo", 2: "Vou ter muita diversão", 3: "Eu", 4: "jogava muito"}
    limites = {1: 30, 2: 30, 3: 20, 4: 30}
    mudancas = [
        {"id": 1, "texto": "Oi, sou eu"},                      # o nome sumiu (e não foi para a vizinha)
        {"id": 2, "texto": "Vou me divertir muito"},           # ok
        {"id": 3, "texto": "B"},                               # letra no lugar do texto
        {"id": 4, "texto": "x" * 60},                          # estourou o limite
        {"id": 9, "texto": "fora"},                            # não é deste bloco
    ]
    aceitas, descartes = adaptador.validar_mudancas(mudancas, ordem, antes, limites, ["Jisoo"])
    assert aceitas == {2: "Vou me divertir muito"}
    assert descartes == {"nome do glossário sumiu": 1, "texto vazio": 1, "estourou o limite": 1,
                         "fora do bloco": 1}


def test_nome_pode_ir_para_a_legenda_vizinha():
    ordem = [1, 2]
    antes = {1: "Olá, sou a Jisoo e", 2: "hoje vou jogar"}
    mudancas = [{"id": 1, "texto": "Olá!"}, {"id": 2, "texto": "Sou a Jisoo e hoje vou jogar"}]
    aceitas, _ = adaptador.validar_mudancas(mudancas, ordem, antes, {1: 40, 2: 40}, ["Jisoo"])
    assert set(aceitas) == {1, 2}


def test_adapta_retoma_e_desfaz():
    falas, estado = _falas(7), _estado(7)
    cli = Simulado("adaptador")
    cfg = {"tamanho_bloco": 3, "sobreposicao": 1}
    res = adaptador.adaptar(cli, falas, estado, lambda: None, QA, {}, cfg)
    assert res["blocos"] == 3 and res["mudadas"] == 7
    rev = estado["revisao"]
    assert rev["0"]["texto"] == "[AD] fala 0" and rev["0"]["texto_antes_de_adaptar"] == "[PT] fala 0"
    assert estado["adaptacao_contexto"]["resumo"]          # mais de um bloco: fez o resumo
    chamadas = cli.uso["requisicoes"]
    assert chamadas == 4                                   # 1 resumo + 3 blocos

    adaptador.adaptar(cli, falas, estado, lambda: None, QA, {}, cfg)
    assert cli.uso["requisicoes"] == chamadas              # tudo retomado do progresso salvo

    rev["4"]["texto_antes_de_encurtar"] = rev["4"]["texto"]   # o encurtador mexeu depois
    rev["4"]["texto"] = "[AD] f4"
    assert adaptador.texto_base(rev["4"]) == "[PT] fala 4"

    assert adaptador.desfazer(estado) == 7
    assert rev["4"]["texto"] == "[PT] fala 4" and "adaptacao_blocos" not in estado


def test_revisao_nova_refaz_so_o_bloco_dela():
    falas, estado = _falas(6), _estado(6)
    cli = Simulado("adaptador")
    cfg = {"tamanho_bloco": 3, "sobreposicao": 0, "resumo": False}
    adaptador.adaptar(cli, falas, estado, lambda: None, QA, {}, cfg)
    antes = cli.uso["requisicoes"]
    estado["revisao"]["5"] = {"texto": "[PT] revisada de novo", "escolha": "nova"}
    adaptador.adaptar(cli, falas, estado, lambda: None, QA, {}, cfg)
    assert cli.uso["requisicoes"] == antes + 1
    assert estado["revisao"]["5"]["texto"] == "[AD] revisada de novo"
    assert estado["revisao"]["0"]["texto"] == "[AD] fala 0"


def test_descartes_dos_blocos_ja_feitos_continuam_contando(monkeypatch):
    falas, estado = _falas(6), _estado(6)
    cli = Simulado("adaptador")
    cfg = {"tamanho_bloco": 3, "sobreposicao": 0, "resumo": False}
    original = adaptador.validar_mudancas

    def com_um_descarte(*a, **kw):
        aceitas, descartes = original(*a, **kw)
        return aceitas, {**descartes, "texto vazio": 1}

    monkeypatch.setattr(adaptador, "validar_mudancas", com_um_descarte)
    assert adaptador.adaptar(cli, falas, estado, lambda: None, QA, {}, cfg)["descartes"] == {"texto vazio": 2}
    # rodada retomada (nada a refazer): os descartes da primeira continuam no total
    res = adaptador.adaptar(cli, falas, estado, lambda: None, QA, {}, cfg)
    assert res["mudadas_agora"] == 0 and res["descartes"] == {"texto vazio": 2}
    adaptador.desfazer(estado)
    assert "adaptacao_descartes" not in estado


def test_resumo_obrigatorio_para_a_medicao():
    # numa medição (--modelo-unico), sem o resumo a entrada seria outra: para em vez de seguir
    falas, estado = _falas(6), _estado(6)
    cfg = {"tamanho_bloco": 3, "sobreposicao": 0, "resumo_obrigatorio": True}
    with pytest.raises(ErroModelo):
        adaptador.adaptar(Simulado("cota0"), falas, estado, lambda: None, QA, {}, cfg)
    assert not any(r.get("adaptada") for r in estado["revisao"].values())
