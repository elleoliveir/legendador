"""Texto de tela x fala.

Legendas oficiais de programas coreanos juntam na mesma linha duas camadas diferentes:
- o texto que a edição coloca na imagem: títulos, comentários, notas (`[Jogo de aquecimento]`,
  `(Rindo muito)`, `(Em Snowdrop)`);
- a fala de quem aparece no vídeo.

O Whisper só ouve a fala, então o coreano nunca tem a camada de tela. Misturar as duas fazia o
revisor perder o texto de tela ao escolher a tradução feita do coreano, e o encurtador cortá-lo
para caber no limite de leitura. Aqui as camadas são separadas: a fala segue o fluxo normal
(duas traduções + revisor + encurtador) e o texto de tela é traduzido e revisado à parte, nunca
encurtado, e sai como uma legenda própria no topo da tela.
"""
import json
import re

from .agentes import (
    SCHEMA_TRADUCAO,
    _registrar_fontes,
    bloco_glossario,
    invalidar_alteradas,
    processar_em_lotes,
)

RE_TELA = re.compile(r"\[[^\]]*\]|\([^)]*\)")
# colchete/parêntese aberto na linha anterior ou fechado na seguinte: "...AGAIN) I think"
RE_TELA_ORFA = re.compile(r"^[^\[\]()]*[\])]|[\[(][^\[\]()]*$")

NOMES_IDIOMA = {"ko": "coreano", "en": "inglês"}


def separar(texto):
    """'[Jogo] Olá (rindo)' -> (['[Jogo]', '(rindo)'], 'Olá')."""
    texto = texto or ""
    segmentos = [s.strip() for s in RE_TELA.findall(texto)]
    resto = RE_TELA.sub(" ", texto)
    segmentos += [s.strip() for s in RE_TELA_ORFA.findall(resto) if s.strip()]
    fala = " ".join(RE_TELA_ORFA.sub(" ", resto).split()).strip(" -–—")
    return segmentos, fala


def separar_camadas(falas):
    """Acrescenta 'tela' e 'tela_origem' a cada fala e deixa em 'ko'/'en' só a fala."""
    for f in falas:
        seg_en, f["en"] = separar(f.get("en", ""))
        seg_ko, f["ko"] = separar(f.get("ko", ""))
        segmentos, origem = (seg_en, "en") if seg_en else ((seg_ko, "ko") if seg_ko else ([], ""))
        f["tela"] = " ".join(segmentos)
        f["tela_origem"] = origem
    return falas


def tem_tela(f):
    return bool(f.get("tela"))


# ----------------------------------------------------------- tradução

def tradutor_tela(cliente, falas, glossario, estado, salvar, tamanho_lote=25):
    candidatas = [f for f in falas if tem_tela(f)]
    origens = {str(f["id"]): f["tela"] for f in candidatas}
    invalidar_alteradas(estado, "traducao_tela", origens)
    if not candidatas:
        return {}
    sistema = (
        "Você traduz para o português do Brasil textos de tela de vídeos: as legendas que a edição "
        "coloca na imagem (títulos de quadro, comentários, notas e reações, comuns em programas de "
        "variedades coreanos).\n"
        "Regras:\n"
        "- Mantenha os colchetes [ ] e parênteses ( ) exatamente como no original, um bloco para cada.\n"
        "- Seja conciso e natural, no tom divertido de programa de variedades.\n"
        "- Nomes de jogos, programas e músicas que estejam em inglês no original continuam em inglês.\n"
        "- Siga o glossário quando houver.\n"
        "- Não explique, não acrescente nada. Devolva uma tradução para cada id."
    )

    def func_lote(lote):
        idiomas = {f["tela_origem"] for f in lote}
        nomes = " e ".join(NOMES_IDIOMA.get(i, i) for i in sorted(idiomas))
        partes = []
        g = bloco_glossario(glossario, [f["tela"] for f in lote])
        if g:
            partes.append("GLOSSÁRIO\n" + g)
        partes.append(f"TEXTOS DE TELA ({nomes}) PARA TRADUZIR:\n" + json.dumps(
            [{"id": f["id"], "texto": f["tela"]} for f in lote], ensure_ascii=False, indent=0))
        partes.append('Responda só com JSON: {"traducoes": [{"id": <id>, "texto": "<tradução>"}, ...]}')
        resp = cliente.gerar_json(sistema, "\n\n".join(partes), SCHEMA_TRADUCAO)
        validos = {f["id"] for f in lote}
        return _registrar_fontes(estado, "traducao_tela", {
            int(t["id"]): t["texto"].strip() for t in resp.get("traducoes", [])
            if int(t.get("id", -1)) in validos and t.get("texto", "").strip()}, origens)

    return processar_em_lotes(candidatas, tamanho_lote, estado, "traducao_tela", func_lote,
                              f"Tradutor de tela ({cliente.nome()})", salvar)


# ------------------------------------------------------------ revisão

SCHEMA_REVISAO_TELA = {
    "type": "object",
    "properties": {
        "telas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "texto": {"type": "string"}},
                "required": ["id", "texto"],
            },
        }
    },
    "required": ["telas"],
}


def revisor_tela(cliente, falas, glossario, estado, salvar, tamanho_lote=40, modo="economico"):
    """Confere a tradução dos textos de tela contra o original (fonte única: não há dupla checagem)."""
    trad = estado.get("traducao_tela", {})
    candidatas = [f for f in falas if tem_tela(f) and trad.get(str(f["id"]))]
    if not candidatas:
        return {}
    economico = modo == "economico"
    sistema = (
        "Você revisa a tradução para o português do Brasil de textos de tela de vídeos (títulos, "
        "comentários e notas que a edição coloca na imagem).\n"
        "Confira cada tradução contra o original: sentido, naturalidade, glossário, e se os "
        "colchetes [ ] e parênteses ( ) foram mantidos.\n"
        + ("Se a tradução já estiver boa, devolva 'texto' VAZIO. Só escreva em 'texto' quando "
           "precisar corrigir alguma coisa.\n" if economico else
           "Devolva em 'texto' a versão final de cada uma (igual, se já estiver boa).\n")
        + "Devolva um item para cada id."
    )

    def func_lote(lote):
        itens = [{"id": f["id"], "original": f["tela"], "traducao": trad[str(f["id"])]} for f in lote]
        partes = []
        g = bloco_glossario(glossario, [f["tela"] for f in lote])
        if g:
            partes.append("GLOSSÁRIO\n" + g)
        partes.append("TEXTOS DE TELA:\n" + json.dumps(itens, ensure_ascii=False, indent=0))
        resp = cliente.gerar_json(sistema, "\n\n".join(partes), SCHEMA_REVISAO_TELA)
        validos = {f["id"] for f in lote}
        saida = {}
        for t in resp.get("telas", []):
            fid = int(t.get("id", -1))
            if fid in validos:
                texto = (t.get("texto") or "").strip()
                saida[fid] = {"texto": texto or trad[str(fid)], "corrigido": bool(texto) and
                              texto != trad[str(fid)]}
        return saida

    return processar_em_lotes(candidatas, tamanho_lote, estado, "revisao_tela", func_lote,
                              f"Revisor de tela ({cliente.nome()})", salvar)


def tela_sem_revisor(falas, estado):
    trad = estado.get("traducao_tela", {})
    rev = estado.setdefault("revisao_tela", {})
    for f in falas:
        fid = str(f["id"])
        if tem_tela(f) and fid not in rev and trad.get(fid):
            rev[fid] = {"texto": trad[fid], "corrigido": False}
    return rev
