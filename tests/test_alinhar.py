from nucleo.alinhar import _distribuir_palavras, alinhar

KO = """1
00:00:01,000 --> 00:00:03,000
안녕하세요

2
00:00:03,500 --> 00:00:06,000
오늘은 게임을 할 거예요
"""

EN = """1
00:00:01,050 --> 00:00:02,900
Hello

2
00:00:03,500 --> 00:00:04,700
Today we're going

3
00:00:04,700 --> 00:00:06,000
to play a game
"""


def _escrever(tmp_path, nome, texto, cod="utf-8"):
    p = tmp_path / nome
    p.write_text(texto, encoding=cod)
    return p


def test_base_ko_junta_pedacos_da_legenda_inglesa(tmp_path):
    falas = alinhar(_escrever(tmp_path, "a.ko.srt", KO), _escrever(tmp_path, "a.en.srt", EN), base="ko")
    assert len(falas) == 2
    assert falas[1]["en"] == "Today we're going to play a game"
    assert (falas[1]["inicio"], falas[1]["fim"]) == (3500, 6000)


def test_le_legenda_coreana_em_cp949(tmp_path):
    falas = alinhar(_escrever(tmp_path, "b.ko.srt", KO, "cp949"), None)
    assert falas[0]["ko"] == "안녕하세요"


def test_so_uma_legenda(tmp_path):
    falas = alinhar(None, _escrever(tmp_path, "c.en.srt", EN))
    assert [f["ko"] for f in falas] == ["", "", ""]
    assert len(falas) == 3


def test_distribui_palavras_do_whisper_pelo_tempo():
    base = [(1000, 2900, "Hello"), (3500, 4700, "Today we're going"), (4700, 6000, "to play a game")]
    palavras = [
        {"inicio": 1100, "fim": 1600, "texto": " 안녕하세요"},
        {"inicio": 3600, "fim": 4000, "texto": " 오늘은"},
        {"inicio": 4800, "fim": 5200, "texto": " 게임을"},
        {"inicio": 5300, "fim": 5800, "texto": " 할 거예요"},
        {"inicio": 9000, "fim": 9300, "texto": " 혼자"},   # longe de tudo: descartada
    ]
    assert _distribuir_palavras(base, palavras) == ["안녕하세요", "오늘은", "게임을 할 거예요"]


def test_base_en_com_palavras(tmp_path):
    palavras = [{"inicio": 1100, "fim": 1600, "texto": " 안녕"}, {"inicio": 4800, "fim": 5200, "texto": " 게임"}]
    falas = alinhar(_escrever(tmp_path, "d.ko.srt", KO), _escrever(tmp_path, "d.en.srt", EN),
                    base="en", palavras_ko=palavras)
    assert [f["ko"] for f in falas] == ["안녕", "", "게임"]
