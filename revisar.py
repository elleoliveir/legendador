#!/usr/bin/env python3
"""Sala de revisão local: abre o vídeo e as legendas do projeto no navegador, já sincronizados.

    python revisar.py                 # abre http://127.0.0.1:8765 no navegador
    python revisar.py --porta 9000 --nao-abrir
    python revisar.py --host 0.0.0.0 --nao-abrir   # dentro do Docker (veja o docker-compose.yml)

Procura sozinho:
- vídeos em entrada/ (mp4, mkv, webm, mov);
- legendas do mesmo episódio em saida/ (tradução final, transcrição), entrada/ (legenda oficial)
  e resultados/<episódio>/*/ (cada revisor da comparação e as linhas de base guardadas).
A página consulta a lista a cada poucos segundos: quando uma tradução nova aparece ou é
atualizada, ela recarrega sozinha. O servidor só atende este computador (127.0.0.1), a não ser
que --host diga outro endereço.
"""
import argparse
import json
import mimetypes
import re
import shutil
import subprocess
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from nucleo.util import terminal_utf8

RAIZ = Path(__file__).resolve().parent
PAGINA = RAIZ / "revisao" / "index.html"
PASTAS = ("entrada", "saida", "resultados")
EXT_VIDEO = (".mp4", ".webm", ".mkv", ".mov", ".m4v")
EXT_LEGENDA = (".srt", ".vtt")
TIPOS = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
         ".mkv": "video/x-matroska", ".srt": "text/plain; charset=utf-8", ".vtt": "text/vtt; charset=utf-8"}
RE_IDIOMA = re.compile(r"[._-](pt-BR|ko|kor|en|eng)$", re.I)

conversoes = {}            # nome do episódio -> {"estado": "rodando"|"pronto"|"erro", "msg": ...}


# ------------------------------------------------------------ catálogo

def _info(p, raiz):
    st = p.stat()
    return {"caminho": p.relative_to(raiz).as_posix(), "tamanho": st.st_size, "mtime": st.st_mtime}


def _rotulo_legenda(rel, nome):
    partes = rel.split("/")
    arquivo = partes[-1]
    if partes[0] == "saida":
        if arquivo == f"{nome}.pt-BR.srt":
            return "Tradução final", 0
        if arquivo == f"{nome}.revisada.pt-BR.srt":
            return "Antes do adaptador", 1
        if re.search(r"\.ko\.(srt|vtt)$", arquivo):
            return "Transcrição em coreano (Whisper)", 3
        return f"Saída: {arquivo}", 4
    if partes[0] == "entrada":
        if re.search(r"\.en\.(srt|vtt)$", arquivo):
            return "Legenda oficial em inglês", 5
        return f"Entrada: {arquivo}", 6
    pasta = partes[-2] if len(partes) >= 3 else "?"
    if pasta.startswith("_"):
        return f"Guardada: {pasta.strip('_').replace('_', ' ')}", 2
    if pasta.endswith(".adaptada"):
        return f"Revisor {pasta[: -len('.adaptada')]} + adaptador", 1
    return f"Revisor {pasta}", 1


def listar_episodios(raiz=RAIZ):
    """Episódios = vídeos em entrada/ e/ou traduções em saida/, com todas as legendas ligadas a eles."""
    episodios = {}

    def ep(nome):
        return episodios.setdefault(nome, {"nome": nome, "videos": [], "legendas": []})

    entrada = raiz / "entrada"
    if entrada.is_dir():
        for p in sorted(entrada.iterdir()):
            if p.suffix.lower() in EXT_VIDEO:
                ep(p.stem)["videos"].append(_info(p, raiz))
    saida = raiz / "saida"
    if saida.is_dir():
        for p in saida.glob("*.pt-BR.srt"):
            if not p.name.endswith(".revisada.pt-BR.srt"):     # a versão sem adaptador não é episódio
                ep(p.name[: -len(".pt-BR.srt")])
    for nome, e in episodios.items():
        candidatos = []
        for pasta in ("saida", "entrada"):
            d = raiz / pasta
            if d.is_dir():
                candidatos += [p for p in d.iterdir()
                               if p.suffix.lower() in EXT_LEGENDA
                               and re.sub(r"\.revisada$", "", RE_IDIOMA.sub("", p.stem)) == nome]
        res = raiz / "resultados" / nome
        if res.is_dir():
            candidatos += sorted(res.glob("*/*.srt"))
        for p in candidatos:
            info = _info(p, raiz)
            info["rotulo"], info["ordem"] = _rotulo_legenda(info["caminho"], nome)
            e["legendas"].append(info)
        e["legendas"].sort(key=lambda x: (x["ordem"], x["rotulo"]))
        # MP4 primeiro: abre em qualquer navegador; MKV com AV1/VP9 muitas vezes só toca o som
        e["videos"].sort(key=lambda v: (not v["caminho"].lower().endswith(".mp4"), v["caminho"]))
        e["atualizado"] = max([x["mtime"] for x in e["legendas"] + e["videos"]] or [0])
        e["conversao"] = conversoes.get(nome)
    return sorted(episodios.values(), key=lambda e: -e["atualizado"])


def caminho_seguro(rel, raiz=RAIZ):
    """Só deixa servir arquivos de entrada/, saida/ e resultados/ (nada de ../ ou caminhos absolutos)."""
    if not rel:
        return None
    p = (raiz / rel).resolve()
    for pasta in PASTAS:
        base = (raiz / pasta).resolve()
        if p == base or base in p.parents:
            return p if p.is_file() else None
    return None


def faixa(cabecalho, tamanho):
    """'bytes=100-199' -> (100, 199). None se o cabeçalho não pedir faixa ou for inválido."""
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", (cabecalho or "").strip())
    if not m or (m.group(1) == "" and m.group(2) == ""):
        return None
    if m.group(1) == "":                      # últimos N bytes
        n = int(m.group(2))
        return max(0, tamanho - n), tamanho - 1
    ini = int(m.group(1))
    fim = int(m.group(2)) if m.group(2) else tamanho - 1
    if ini >= tamanho or fim < ini:
        return None
    return ini, min(fim, tamanho - 1)


# ------------------------------------------------------------ conversão

def converter(nome, raiz=RAIZ):
    """MKV/WebM -> MP4 (H.264 + AAC), que abre em qualquer navegador. Tenta a GPU NVIDIA e cai para CPU."""
    origem = next((p for p in sorted((raiz / "entrada").glob(f"{nome}.*"))
                   if p.suffix.lower() in EXT_VIDEO and p.suffix.lower() != ".mp4"), None)
    if origem is None or not shutil.which("ffmpeg"):
        conversoes[nome] = {"estado": "erro", "msg": "ffmpeg ou vídeo de origem não encontrado"}
        return
    destino = origem.with_suffix(".mp4")
    temporario = origem.with_suffix(".convertendo.mp4")
    conversoes[nome] = {"estado": "rodando", "msg": f"Convertendo {origem.name} para MP4..."}
    for encoder in (["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23"],
                    ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]):
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(origem), *encoder,
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(temporario)]
        if subprocess.run(cmd).returncode == 0:
            temporario.replace(destino)
            conversoes[nome] = {"estado": "pronto", "msg": f"{destino.name} pronto"}
            return
    temporario.unlink(missing_ok=True)
    conversoes[nome] = {"estado": "erro", "msg": "o ffmpeg falhou com a GPU e com a CPU"}


# ------------------------------------------------------------ servidor

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):          # silencioso: o terminal mostra só o essencial
        pass

    def _json(self, dados, codigo=200):
        corpo = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if url.path in ("/", "/index.html"):
            corpo = PAGINA.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)
        elif url.path == "/api/episodios":
            self._json({"local": True, "episodios": listar_episodios()})
        elif url.path == "/arquivo":
            self._arquivo(q.get("caminho", [""])[0])
        else:
            self._json({"erro": "não encontrado"}, 404)

    def do_POST(self):
        url = urlparse(self.path)
        if url.path == "/api/converter":
            nome = parse_qs(url.query).get("nome", [""])[0]
            if not any(e["nome"] == nome for e in listar_episodios()):
                return self._json({"erro": "episódio desconhecido"}, 404)
            if conversoes.get(nome, {}).get("estado") != "rodando":
                threading.Thread(target=converter, args=(nome,), daemon=True).start()
                time.sleep(0.2)
            return self._json(conversoes.get(nome, {"estado": "rodando"}))
        self._json({"erro": "não encontrado"}, 404)

    def _arquivo(self, rel):
        p = caminho_seguro(rel)
        if p is None:
            return self._json({"erro": "arquivo fora das pastas do projeto"}, 404)
        tamanho = p.stat().st_size
        tipo = TIPOS.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        intervalo = faixa(self.headers.get("Range"), tamanho)
        ini, fim = intervalo or (0, tamanho - 1)
        self.send_response(206 if intervalo else 200)
        self.send_header("Content-Type", tipo)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(fim - ini + 1))
        if intervalo:
            self.send_header("Content-Range", f"bytes {ini}-{fim}/{tamanho}")
        self.end_headers()
        try:
            with open(p, "rb") as fp:
                fp.seek(ini)
                falta = fim - ini + 1
                while falta > 0:
                    bloco = fp.read(min(1 << 20, falta))
                    if not bloco:
                        break
                    self.wfile.write(bloco)
                    falta -= len(bloco)
        except (BrokenPipeError, ConnectionResetError):
            pass                        # o navegador cancelou (ao pular no vídeo, é normal)


def main():
    ap = argparse.ArgumentParser(description="Abre vídeo e legendas do projeto no navegador.")
    ap.add_argument("--porta", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1",
                    help="endereço em que o servidor escuta (0.0.0.0 dentro de um container)")
    ap.add_argument("--nao-abrir", action="store_true", help="não abre o navegador sozinho")
    args = ap.parse_args()
    eps = listar_episodios()
    servidor = ThreadingHTTPServer((args.host, args.porta), Handler)
    url = f"http://127.0.0.1:{args.porta}/"
    print(f"Sala de revisão em {url}")
    for e in eps[:5]:
        print(f"  {e['nome']}: {len(e['videos'])} vídeo(s), {len(e['legendas'])} legenda(s)")
    if not eps:
        print("  Nenhum episódio ainda: coloque o vídeo em entrada\\ e rode o traduzir.py.")
    print("Ctrl+C para fechar.")
    if not args.nao_abrir:
        webbrowser.open(url + (f"#{quote(eps[0]['nome'])}" if eps else ""))
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nSala de revisão fechada.")


if __name__ == "__main__":
    terminal_utf8()
    main()
