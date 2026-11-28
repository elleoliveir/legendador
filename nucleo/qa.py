"""Etapa 5: checagem automática (sem IA) de tamanho, velocidade de leitura e tempos."""


def quebrar_linhas(texto, max_por_linha):
    """Quebra em até 2 linhas equilibradas, cortando em espaço perto do meio."""
    texto = " ".join(texto.split())
    if len(texto) <= max_por_linha:
        return [texto]
    palavras = texto.split(" ")
    melhor, melhor_custo = None, None
    for i in range(1, len(palavras)):
        l1, l2 = " ".join(palavras[:i]), " ".join(palavras[i:])
        excesso = max(0, len(l1) - max_por_linha) + max(0, len(l2) - max_por_linha)
        custo = excesso * 100 + abs(len(l1) - len(l2))
        # prefere quebrar depois de pontuação
        if l1.endswith((",", ".", "!", "?", ":", ";", "…")):
            custo -= 3
        if melhor_custo is None or custo < melhor_custo:
            melhor, melhor_custo = [l1, l2], custo
    return melhor or [texto]


def cps(texto, inicio, fim):
    dur = max(0.001, (fim - inicio) / 1000)
    return len(texto.replace("\n", "")) / dur


def checar(falas, textos, cfg):
    """Retorna (linhas_por_id, problemas). textos: {id_str: texto}."""
    max_l, max_c, max_cps = cfg["max_linhas"], cfg["max_caracteres_linha"], cfg["max_cps"]
    linhas_por_id, problemas = {}, {}
    for f in falas:
        fid = str(f["id"])
        txt = textos.get(fid, "")
        if not txt:
            problemas[fid] = ["sem tradução"]
            linhas_por_id[fid] = [""]
            continue
        linhas = quebrar_linhas(txt, max_c)
        linhas_por_id[fid] = linhas
        p = []
        if len(linhas) > max_l:
            p.append(f"{len(linhas)} linhas")
        longa = max(len(x) for x in linhas)
        if longa > max_c:
            p.append(f"linha com {longa} caracteres (máx. {max_c})")
        v = cps(txt, f["inicio"], f["fim"])
        if v > max_cps:
            p.append(f"leitura rápida: {v:.0f} car/s (máx. {max_cps})")
        if p:
            problemas[fid] = p
    return linhas_por_id, problemas


def corrigir_tempos(falas, intervalo_min_ms=40):
    """Ajusta sobreposições: se uma fala termina depois do início da próxima, corta o fim."""
    ajustes = []
    for atual, prox in zip(falas, falas[1:], strict=False):
        if atual["fim"] > prox["inicio"] - intervalo_min_ms:
            novo_fim = prox["inicio"] - intervalo_min_ms
            if novo_fim - atual["inicio"] >= 300:  # não deixa a fala sumir
                ajustes.append((atual["id"], atual["fim"], novo_fim))
                atual["fim"] = novo_fim
    return ajustes
