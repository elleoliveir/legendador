"""Etapas 2 a 4: Tradutor A (KO→PT), Tradutor B (EN→PT), Revisor e Encurtador."""
import json

from .llm import ErroModelo

NOMES_IDIOMA = {"ko": "coreano", "en": "inglês"}

SCHEMA_TRADUCAO = {
    "type": "object",
    "properties": {
        "traducoes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "texto": {"type": "string"}},
                "required": ["id", "texto"],
            },
        }
    },
    "required": ["traducoes"],
}

SCHEMA_REVISAO = {
    "type": "object",
    "properties": {
        "revisoes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "texto": {"type": "string"},
                    "escolha": {"type": "string", "enum": ["A", "B", "fusao", "nova"]},
                    "alerta": {"type": "boolean"},
                    "nota": {"type": "string"},
                },
                "required": ["id", "texto", "escolha", "alerta", "nota"],
            },
        }
    },
    "required": ["revisoes"],
}


# ----------------------------------------------------------------- glossário

def bloco_glossario(glossario, textos_do_lote):
    """Monta o trecho do glossário que interessa a este lote (economiza contexto)."""
    if not glossario:
        return ""
    partes = []
    regras = glossario.get("regras") or []
    if regras:
        partes.append("Regras de adaptação:\n" + "\n".join(f"- {r}" for r in regras))
    nomes = glossario.get("nomes") or []
    if nomes:
        partes.append("Nomes próprios (grafia fixa): " + ", ".join(nomes))
    termos = glossario.get("termos") or {}
    junto = " ".join(textos_do_lote).lower()
    usados = {k: v for k, v in termos.items() if str(k).lower() in junto}
    if usados:
        partes.append("Termos obrigatórios (original → português):\n" +
                      "\n".join(f"- {k} → {v}" for k, v in usados.items()))
    return "\n\n".join(partes)


# ---------------------------------------------------------- execução em lotes

def processar_em_lotes(falas, tamanho, estado, chave_saida, func_lote, rotulo, salvar):
    """Roda func_lote em lotes, pulando o que já está salvo em `estado`.

    func_lote(lote) -> dict {id: resultado}. IDs que faltarem na resposta são
    pedidos de novo; se continuarem faltando, o lote é dividido ao meio.
    """
    feito = estado.setdefault(chave_saida, {})
    pendentes = [f for f in falas if str(f["id"]) not in feito]
    if not pendentes:
        print(f"  {rotulo}: já concluído (retomado do progresso salvo).")
        return feito
    total = len(falas)
    print(f"  {rotulo}: {len(pendentes)} de {total} falas pendentes...")

    def rodar(lote, profundidade=0):
        try:
            res = func_lote(lote)
        except Exception as e:
            if len(lote) > 1 and profundidade < 6 and not isinstance(e, ErroModelo):
                print(f"    erro no lote ({e.__class__.__name__}: {str(e)[:120]}); dividindo...")
                meio = len(lote) // 2
                rodar(lote[:meio], profundidade + 1)
                rodar(lote[meio:], profundidade + 1)
                return
            raise
        for fid, valor in res.items():
            feito[str(fid)] = valor
        faltando = [f for f in lote if str(f["id"]) not in feito]
        if faltando:
            if len(faltando) == len(lote) and len(lote) == 1:
                raise RuntimeError(f"O modelo não devolveu a fala {lote[0]['id']} mesmo sozinha.")
            if profundidade < 4:
                meio = max(1, len(faltando) // 2)
                rodar(faltando[:meio], profundidade + 1)
                if faltando[meio:]:
                    rodar(faltando[meio:], profundidade + 1)
            else:
                raise RuntimeError(f"Falas sem resposta: {[f['id'] for f in faltando]}")

    for i in range(0, len(pendentes), tamanho):
        lote = pendentes[i:i + tamanho]
        rodar(lote)
        salvar()
        print(f"    {len(feito)}/{total}")
    return feito


# ------------------------------------------------------------------ tradutor

def tradutor(cliente, idioma, falas, glossario, estado, salvar, tamanho_lote=20, contexto=3):
    nome_idioma = NOMES_IDIOMA[idioma]
    chave = f"traducao_{idioma}"
    por_indice = {f["id"]: i for i, f in enumerate(falas)}
    candidatas = [f for f in falas if f[idioma]]

    sistema = (
        f"Você é tradutor(a) profissional de legendas de {nome_idioma} para português do Brasil.\n"
        "Regras:\n"
        "- Traduza o SENTIDO, com fala natural e coloquial de brasileiro (use 'você', 'a gente', "
        "contrações naturais). Nada de português de Portugal.\n"
        "- Legenda precisa ser curta: corte palavras desnecessárias sem perder informação.\n"
        "- Siga o glossário à risca quando houver.\n"
        "- Texto entre colchetes [assim] é texto que aparece na tela: traduza e mantenha os colchetes.\n"
        "- Não explique nada, não adicione notas, não junte nem separe falas.\n"
        "- Devolva exatamente uma tradução para cada id recebido, com o mesmo id."
    )

    def func_lote(lote):
        ids = [f["id"] for f in lote]
        i0, i1 = por_indice[ids[0]], por_indice[ids[-1]]
        feito = estado.get(chave, {})
        antes = [falas[j] for j in range(max(0, i0 - contexto), i0)]
        depois = [falas[j] for j in range(i1 + 1, min(len(falas), i1 + 1 + contexto))]

        textos = [f[idioma] for f in lote]
        partes = []
        g = bloco_glossario(glossario, textos)
        if g:
            partes.append("GLOSSÁRIO\n" + g)
        if antes:
            partes.append("CONTEXTO ANTERIOR (não traduzir):\n" + "\n".join(
                f"- {f[idioma]}" + (f"  → {feito[str(f['id'])]}" if str(f["id"]) in feito else "")
                for f in antes if f[idioma]))
        partes.append("FALAS PARA TRADUZIR:\n" + json.dumps(
            [{"id": f["id"], "texto": f[idioma]} for f in lote], ensure_ascii=False, indent=0))
        if depois:
            partes.append("CONTEXTO SEGUINTE (não traduzir):\n" +
                          "\n".join(f"- {f[idioma]}" for f in depois if f[idioma]))
        partes.append('Responda só com JSON: {"traducoes": [{"id": <id>, "texto": "<tradução>"}, ...]}')

        resp = cliente.gerar_json(sistema, "\n\n".join(partes), SCHEMA_TRADUCAO)
        validos = set(ids)
        return {int(t["id"]): t["texto"].strip()
                for t in resp.get("traducoes", [])
                if int(t.get("id", -1)) in validos and t.get("texto", "").strip()}

    rotulo = f"Tradutor {'A' if idioma == 'ko' else 'B'} ({nome_idioma}→PT, {cliente.nome()})"
    return processar_em_lotes(candidatas, tamanho_lote, estado, chave, func_lote, rotulo, salvar)


# ------------------------------------------------------------------- revisor

def limite_caracteres(fala, qa_cfg):
    dur = max(0.3, (fala["fim"] - fala["inicio"]) / 1000)
    teto = qa_cfg["max_linhas"] * qa_cfg["max_caracteres_linha"]
    return max(12, min(teto, int(qa_cfg["max_cps"] * dur)))


def revisor(cliente, falas, glossario, estado, salvar, qa_cfg, tamanho_lote=40):
    trad_a = estado.get("traducao_ko", {})
    trad_b = estado.get("traducao_en", {})

    sistema = (
        "Você é revisor(a) sênior de legendas em português do Brasil, fluente em coreano e inglês.\n"
        "Para cada fala você recebe: o original em coreano (KO, fonte principal), a legenda em inglês "
        "(EN, referência que às vezes simplifica ou erra), a tradução A (feita a partir do KO) e a "
        "tradução B (feita a partir do EN).\n"
        "Sua tarefa:\n"
        "1. Conferir A e B contra o KO. O sentido do KO manda; use o EN para tirar dúvidas.\n"
        "2. Escolher a melhor (escolha 'A' ou 'B'), fundir as duas ('fusao') ou reescrever ('nova') "
        "se ambas estiverem erradas.\n"
        "3. Aplicar o glossário, corrigir gramática e deixar natural para brasileiro.\n"
        "4. Respeitar o limite de caracteres de cada fala (max_caracteres).\n"
        "Às vezes o KO está vazio ou incompleto (o coreano veio de transcrição automática e pode ter "
        "erros de reconhecimento); nesse caso, apoie-se no EN e em B. Texto entre colchetes [assim] é "
        "texto da tela: traduza e mantenha os colchetes.\n"
        "5. Marcar alerta=true quando houver dúvida real de sentido (A e B dizem coisas diferentes e "
        "você não tem certeza, gíria/trocadilho intraduzível, nome ambíguo). Explique em 'nota' "
        "(curta). Sem alerta, deixe nota vazia.\n"
        "Devolva uma revisão para cada id."
    )

    def func_lote(lote):
        itens = []
        for f in lote:
            fid = str(f["id"])
            itens.append({
                "id": f["id"], "KO": f["ko"], "EN": f["en"],
                "A": trad_a.get(fid, ""), "B": trad_b.get(fid, ""),
                "max_caracteres": limite_caracteres(f, qa_cfg),
            })
        textos = [f["ko"] + " " + f["en"] for f in lote]
        partes = []
        g = bloco_glossario(glossario, textos)
        if g:
            partes.append("GLOSSÁRIO\n" + g)
        partes.append("FALAS (em ordem; use as vizinhas como contexto):\n" +
                      json.dumps(itens, ensure_ascii=False, indent=0))
        resp = cliente.gerar_json(sistema, "\n\n".join(partes), SCHEMA_REVISAO)
        validos = {f["id"] for f in lote}
        saida = {}
        for r in resp.get("revisoes", []):
            fid = int(r.get("id", -1))
            if fid in validos and r.get("texto", "").strip():
                saida[fid] = {"texto": r["texto"].strip(), "escolha": r.get("escolha", ""),
                              "alerta": bool(r.get("alerta")), "nota": r.get("nota", "")}
        return saida

    rotulo = f"Revisor ({cliente.nome()})"
    return processar_em_lotes(falas, tamanho_lote, estado, "revisao", func_lote, rotulo, salvar)


def revisao_sem_revisor(falas, estado):
    """Quando o revisor está desligado: usa A (ou B, se não houver A)."""
    a, b = estado.get("traducao_ko", {}), estado.get("traducao_en", {})
    rev = estado.setdefault("revisao", {})
    for f in falas:
        fid = str(f["id"])
        if fid not in rev:
            texto = a.get(fid) or b.get(fid) or ""
            rev[fid] = {"texto": texto, "escolha": "A" if fid in a else "B",
                        "alerta": False, "nota": ""}
    return rev


# ----------------------------------------------------------------- encurtador

def encurtar(cliente, falas_longas, estado, salvar, qa_cfg, glossario, tamanho_lote=25):
    """Pede ao modelo versões mais curtas das falas que estouraram o limite."""
    if not falas_longas:
        return {}
    rev = estado["revisao"]
    sistema = (
        "Você encurta legendas em português do Brasil. Mantenha o sentido essencial e o tom, "
        "corte o que for redundante, use sinônimos menores. Cada fala tem um limite "
        "(max_caracteres) que NÃO pode ser ultrapassado. Devolva uma para cada id."
    )

    def func_lote(lote):
        itens = [{"id": f["id"], "original": f["ko"] or f["en"],
                  "legenda_atual": rev[str(f["id"])]["texto"],
                  "max_caracteres": limite_caracteres(f, qa_cfg)} for f in lote]
        texto = json.dumps(itens, ensure_ascii=False, indent=0)
        texto += '\n\nResponda só com JSON: {"traducoes": [{"id": <id>, "texto": "<versão curta>"}]}'
        resp = cliente.gerar_json(sistema, texto, SCHEMA_TRADUCAO)
        validos = {f["id"] for f in lote}
        return {int(t["id"]): t["texto"].strip() for t in resp.get("traducoes", [])
                if int(t.get("id", -1)) in validos and t.get("texto", "").strip()}

    res = processar_em_lotes(falas_longas, tamanho_lote, estado, "encurtadas_tmp", func_lote,
                             f"Encurtador ({cliente.nome()})", salvar)
    mudou = {}
    for fid, novo in res.items():
        if len(novo) < len(rev[fid]["texto"]):
            rev[fid]["texto_antes_de_encurtar"] = rev[fid]["texto"]
            rev[fid]["texto"] = novo
            mudou[fid] = novo
    estado.pop("encurtadas_tmp", None)
    salvar()
    return mudou


# ------------------------------------------------- corretor de transcrição

def corretor_transcricao(cliente, legendas, idioma, estado, salvar, dicas="", tamanho_lote=30):
    """Corrige erros de reconhecimento (palavras parecidas, pontuação) SEM mexer nos tempos.

    legendas: [{id, texto, ...}]. Cada legenda continua sendo uma legenda: o modelo não
    pode juntar, dividir nem resumir, senão a sincronia se perde.
    """
    nome_idioma = {"ko": "coreano", "en": "inglês", "pt": "português"}.get(idioma, idioma)
    sistema = (
        f"Você revisa transcrições automáticas (Whisper) em {nome_idioma}.\n"
        "Corrija SÓ: palavras reconhecidas errado (som parecido, mas sem sentido no contexto), "
        "nomes próprios, pontuação e espaçamento.\n"
        "NÃO traduza, NÃO resuma, NÃO junte nem divida falas, NÃO invente conteúdo. "
        "Se a fala estiver certa, devolva igual. Na dúvida, mantenha o original.\n"
        "Devolva uma fala para cada id."
    )

    def func_lote(lote):
        partes = []
        if dicas:
            partes.append(f"Nomes e termos que aparecem no vídeo: {dicas}")
        partes.append("FALAS (em ordem):\n" + json.dumps(
            [{"id": leg["id"], "texto": leg["texto"]} for leg in lote], ensure_ascii=False, indent=0))
        partes.append('Responda só com JSON: {"traducoes": [{"id": <id>, "texto": "<fala corrigida>"}]}')
        resp = cliente.gerar_json(sistema, "\n\n".join(partes), SCHEMA_TRADUCAO)
        originais = {leg["id"]: leg["texto"] for leg in lote}
        saida = {}
        for t in resp.get("traducoes", []):
            fid = int(t.get("id", -1))
            novo = t.get("texto", "").strip()
            if fid in originais and novo:
                # trava de segurança: se mudou demais, provavelmente reescreveu; mantém o original
                orig = originais[fid]
                if abs(len(novo) - len(orig)) > max(8, 0.5 * len(orig)):
                    novo = orig
                saida[fid] = novo
        return saida

    return processar_em_lotes(legendas, tamanho_lote, estado, "correcao", func_lote,
                              f"Corretor ({cliente.nome()})", salvar)
