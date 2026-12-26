"""Funções auxiliares: leitura de legendas, .env, limpeza de texto."""
import os
import re
import sys
from pathlib import Path

import pysubs2

# Codificações comuns em legendas coreanas e ocidentais, na ordem de tentativa.
CODIFICACOES = ["utf-8-sig", "utf-8", "cp949", "euc-kr", "utf-16", "cp1252"]


def terminal_utf8():
    """Põe stdout e stderr em UTF-8. No Windows, quando a saída vai para um arquivo ou é capturada
    por outro programa, o Python usa cp1252, que não tem "→" nem coreano, e o print quebra."""
    for fluxo in (sys.stdout, sys.stderr):
        if hasattr(fluxo, "reconfigure"):
            fluxo.reconfigure(encoding="utf-8")


def carregar_env(caminho=".env"):
    """Lê um arquivo .env simples (CHAVE=valor) sem dependências extras."""
    p = Path(caminho)
    if not p.exists():
        return
    for linha in p.read_text(encoding="utf-8-sig").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        os.environ[chave.strip()] = valor.strip().strip('"').strip("'")  # o .env tem prioridade


def abrir_legenda(caminho):
    """Abre SRT/VTT/ASS tentando várias codificações (coreano costuma vir em cp949)."""
    ultimo_erro = None
    for cod in CODIFICACOES:
        try:
            subs = pysubs2.load(str(caminho), encoding=cod)
            if len(subs) > 0:
                return subs
        except (UnicodeDecodeError, UnicodeError) as e:
            ultimo_erro = e
        except Exception as e:  # formato inválido etc.
            ultimo_erro = e
    raise RuntimeError(f"Não consegui ler {caminho}: {ultimo_erro}")


_RE_TAG_HTML = re.compile(r"</?[^>]+>")
_RE_ESPACOS = re.compile(r"\s+")


def limpar_texto(evento):
    """Texto puro de uma fala: sem tags ASS/HTML e sem quebras de linha."""
    texto = evento.plaintext  # remove {\tags} e converte \N em \n
    texto = _RE_TAG_HTML.sub("", texto)
    texto = _RE_ESPACOS.sub(" ", texto)
    return texto.strip()


def falas_validas(subs):
    """Ignora comentários e falas vazias (ex.: linhas só com efeitos)."""
    saida = []
    for ev in subs:
        if ev.is_comment:
            continue
        texto = limpar_texto(ev)
        if texto:
            saida.append((ev.start, ev.end, texto))
    saida.sort(key=lambda x: x[0])
    return saida
