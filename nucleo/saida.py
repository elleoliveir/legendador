"""Montagem e gravação da legenda final (fala embaixo, texto de tela no topo)."""
from . import qa


def _tempo(ms):
    h, ms = divmod(int(ms), 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def montar_eventos(falas, revisao, revisao_tela, qa_cfg, posicao_tela="topo"):
    """Lista de (inicio, fim, texto) na ordem certa.

    posicao_tela: "topo" (legenda própria com {\\an8}, padrão dos streamings para texto da imagem)
    ou "junto" (texto de tela na primeira linha da mesma legenda)."""
    com_fala = {str(f["id"]) for f in falas if f.get("ko") or f.get("en")}
    # só linhas que têm fala: uma revisão velha numa linha que hoje é só texto de tela duplicaria
    # o texto (topo e embaixo)
    textos = {fid: r["texto"] for fid, r in (revisao or {}).items() if r.get("texto") and fid in com_fala}
    linhas, _ = qa.checar([f for f in falas if str(f["id"]) in textos], textos, qa_cfg)
    eventos = []
    for f in falas:
        fid = str(f["id"])
        fala = "\n".join(linhas[fid]) if fid in textos else ""
        tela = (revisao_tela or {}).get(fid, {}).get("texto", "")
        if posicao_tela == "junto":
            texto = "\n".join(t for t in (tela, fala) if t)
            if texto:
                eventos.append((f["inicio"], f["fim"], texto))
            continue
        if tela:
            eventos.append((f["inicio"], f["fim"], "{\\an8}" + tela))
        if fala:
            eventos.append((f["inicio"], f["fim"], fala))
    return eventos


def escrever_srt(eventos, caminho):
    """SRT simples, preservando a tag {\\an8} (o pysubs2 a remove). VLC, mpv, YouTube e o
    filtro de legendas do ffmpeg entendem a tag e mostram a legenda no topo."""
    blocos = [f"{i}\n{_tempo(ini)} --> {_tempo(fim)}\n{texto}\n"
              for i, (ini, fim, texto) in enumerate(eventos, 1)]
    with open(caminho, "w", encoding="utf-8", newline="\n") as fp:
        fp.write("\n".join(blocos))
