"""Etapa 1: casa as falas da legenda coreana com as da inglesa pelo tempo.

Uma das legendas é a "base": é dela que saem os tempos finais (minutagem).
Cada fala da outra legenda é atribuída à fala base com que mais se sobrepõe.
Se a outra legenda dividir uma fala em duas, os dois pedaços são juntados.
"""
from .util import abrir_legenda, falas_validas


def _sobreposicao(a_ini, a_fim, b_ini, b_fim):
    return max(0, min(a_fim, b_fim) - max(a_ini, b_ini))


def _distribuir_palavras(falas_base, palavras, tolerancia=1000):
    """Coloca cada palavra do Whisper na fala base em que ela cai (pelo meio da palavra).
    Bem mais preciso que casar legenda com legenda quando os cortes são diferentes."""
    textos = [[] for _ in falas_base]
    j = 0
    for w in palavras:
        meio = (w["inicio"] + w["fim"]) / 2
        while j < len(falas_base) - 1 and falas_base[j][1] < meio - tolerancia:
            j += 1
        melhor, dist_melhor = None, None
        for k in range(max(0, j - 1), min(len(falas_base), j + 3)):
            ini, fim, _ = falas_base[k]
            dist = 0 if ini <= meio <= fim else min(abs(meio - ini), abs(meio - fim))
            if dist <= tolerancia and (dist_melhor is None or dist < dist_melhor):
                melhor, dist_melhor = k, dist
        if melhor is not None:
            textos[melhor].append(w["texto"])
    return [" ".join("".join(t).split()) for t in textos]


def alinhar(caminho_ko=None, caminho_en=None, base="ko", palavras_ko=None):
    """Retorna uma lista de dicts: {id, inicio, fim, ko, en}. Tempos em ms.

    palavras_ko: palavras com tempo do Whisper (opcional). Se vier e a base for "en",
    o coreano é distribuído palavra por palavra nas falas inglesas."""
    if not caminho_ko and not caminho_en:
        raise ValueError("Informe pelo menos uma legenda (--ko e/ou --en).")

    ko = falas_validas(abrir_legenda(caminho_ko)) if caminho_ko else None
    en = falas_validas(abrir_legenda(caminho_en)) if caminho_en else None

    # Só uma legenda: não há o que alinhar.
    if ko is None or en is None:
        unica, idioma = (ko, "ko") if ko is not None else (en, "en")
        return [
            {"id": i + 1, "inicio": ini, "fim": fim,
             "ko": txt if idioma == "ko" else "", "en": txt if idioma == "en" else ""}
            for i, (ini, fim, txt) in enumerate(unica)
        ]

    if base == "en" and palavras_ko:
        textos_ko = _distribuir_palavras(en, palavras_ko)
        return [{"id": i + 1, "inicio": ini, "fim": fim, "en": txt, "ko": textos_ko[i]}
                for i, (ini, fim, txt) in enumerate(en)]

    if base == "ko":
        falas_base, falas_outra, nome_base, nome_outra = ko, en, "ko", "en"
    else:
        falas_base, falas_outra, nome_base, nome_outra = en, ko, "en", "ko"

    atribuidas = [[] for _ in falas_base]
    j0 = 0  # as duas listas estão ordenadas, então a busca anda junto
    for o_ini, o_fim, o_txt in falas_outra:
        while j0 < len(falas_base) and falas_base[j0][1] <= o_ini - 5000:
            j0 += 1
        melhor, melhor_sob = None, 0
        j = j0
        while j < len(falas_base) and falas_base[j][0] < o_fim + 5000:
            b_ini, b_fim, _ = falas_base[j]
            s = _sobreposicao(b_ini, b_fim, o_ini, o_fim)
            if s > melhor_sob:
                melhor, melhor_sob = j, s
            j += 1
        if melhor is not None:
            atribuidas[melhor].append(o_txt)
        # sem sobreposição nenhuma: fala extra da outra legenda, é descartada

    resultado = []
    for i, (ini, fim, txt) in enumerate(falas_base):
        resultado.append({
            "id": i + 1, "inicio": ini, "fim": fim,
            nome_base: txt,
            nome_outra: " ".join(atribuidas[i]),
        })
    return resultado


def resumo_alinhamento(falas):
    total = len(falas)
    sem_ko = sum(1 for f in falas if not f["ko"])
    sem_en = sum(1 for f in falas if not f["en"])
    return total, sem_ko, sem_en
