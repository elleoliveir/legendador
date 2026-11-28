"""Etapa 6: junta a legenda ao vídeo com ffmpeg (sem IA)."""
import shutil
import subprocess
import tempfile
from pathlib import Path


def _checar_ffmpeg():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("ffmpeg não encontrado. Instale (veja o README) e abra um terminal novo.")


def _contar_legendas(video):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries", "stream=index",
         "-of", "csv=p=0", str(video)],
        capture_output=True, text=True, check=True)
    return len([x for x in r.stdout.splitlines() if x.strip()])


def softsub(video, legenda, saida, idioma="por", titulo="Português (BR)"):
    """Coloca a legenda como faixa dentro de um MKV. Rápido e sem perda de qualidade."""
    _checar_ffmpeg()
    n = _contar_legendas(video)
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning", "-stats",
        "-i", str(video), "-sub_charenc", "UTF-8", "-i", str(legenda),
        "-map", "0", "-map", "1:0",
        "-c:v", "copy", "-c:a", "copy", "-c:d", "copy", "-c:t", "copy",
        *[x for i in range(n) for x in (f"-c:s:{i}", "copy")], f"-c:s:{n}", "srt",
        f"-metadata:s:s:{n}", f"language={idioma}",
        f"-metadata:s:s:{n}", f"title={titulo}",
    ]
    for i in range(n):  # a nova faixa vira a padrão
        cmd += [f"-disposition:s:{i}", "0"]
    cmd += [f"-disposition:s:{n}", "default", str(saida)]
    subprocess.run(cmd, check=True)
    return saida


def hardsub(video, legenda, saida, encoder="h264_nvenc", estilo=None):
    """Grava a legenda na imagem (reencoda o vídeo). Tenta a GPU NVIDIA e cai para CPU se falhar."""
    _checar_ffmpeg()
    estilo = estilo or "FontName=Arial,FontSize=22,Outline=2,Shadow=0,MarginV=24"
    # O filtro 'subtitles' sofre com caminhos do Windows (C:\...). Copiamos a legenda para uma
    # pasta temporária e rodamos o ffmpeg de lá, passando só o nome do arquivo.
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(legenda, Path(tmp) / "leg.srt")
        filtro = f"subtitles=leg.srt:charenc=UTF-8:force_style='{estilo}'"
        opcoes = {
            "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "21", "-b:v", "0"],
            "libx264": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"],
        }
        ordem = [encoder] + [e for e in opcoes if e != encoder]
        ultimo = None
        for enc in ordem:
            cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "warning", "-stats",
                   "-i", str(Path(video).resolve()), "-vf", filtro,
                   *opcoes[enc], "-c:a", "aac", "-b:a", "192k",
                   "-movflags", "+faststart", str(Path(saida).resolve())]
            print(f"  Gravando legenda no vídeo com {enc}...")
            r = subprocess.run(cmd, cwd=tmp)
            if r.returncode == 0:
                return saida
            ultimo = r.returncode
            print(f"  {enc} falhou (código {ultimo}); tentando o próximo encoder...")
        raise RuntimeError("ffmpeg falhou com todos os encoders.")
