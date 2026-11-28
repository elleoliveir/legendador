import revisar


def _projeto(tmp_path):
    for pasta in ("entrada", "saida", "resultados/ep/ollama", "resultados/ep/_base_ollama_completo"):
        (tmp_path / pasta).mkdir(parents=True)
    for rel in ("entrada/ep.mkv", "entrada/ep.mp4", "entrada/ep.en.srt", "saida/ep.ko.srt",
                "saida/ep.pt-BR.srt", "resultados/ep/ollama/legenda.pt-BR.srt",
                "resultados/ep/_base_ollama_completo/legenda.pt-BR.srt", "saida/outro.pt-BR.srt"):
        (tmp_path / rel).write_text("1\n00:00:01,000 --> 00:00:02,000\noi\n", encoding="utf-8")
    return tmp_path


def test_lista_episodios_com_videos_e_legendas(tmp_path):
    eps = {e["nome"]: e for e in revisar.listar_episodios(_projeto(tmp_path))}
    ep = eps["ep"]
    assert [v["caminho"] for v in ep["videos"]] == ["entrada/ep.mp4", "entrada/ep.mkv"]   # MP4 primeiro
    assert [x["rotulo"] for x in ep["legendas"]] == [
        "Tradução final", "Revisor ollama", "Guardada: base ollama completo",
        "Transcrição em coreano (Whisper)", "Legenda oficial em inglês"]
    assert eps["outro"]["videos"] == [] and eps["outro"]["legendas"][0]["rotulo"] == "Tradução final"


def test_so_serve_arquivos_das_pastas_do_projeto(tmp_path):
    raiz = _projeto(tmp_path)
    (raiz / "segredo.env").write_text("x", encoding="utf-8")
    assert revisar.caminho_seguro("saida/ep.pt-BR.srt", raiz) is not None
    for rel in ("segredo.env", "../segredo.env", "saida/../segredo.env", str(raiz / "segredo.env"), ""):
        assert revisar.caminho_seguro(rel, raiz) is None


def test_faixa_de_bytes():
    assert revisar.faixa("bytes=0-99", 1000) == (0, 99)
    assert revisar.faixa("bytes=900-", 1000) == (900, 999)
    assert revisar.faixa("bytes=-100", 1000) == (900, 999)
    assert revisar.faixa("bytes=0-5000", 1000) == (0, 999)
    assert revisar.faixa("bytes=2000-", 1000) is None
    assert revisar.faixa(None, 1000) is None
