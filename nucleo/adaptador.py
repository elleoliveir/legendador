"""Etapa 5: Adaptador — deixa a legenda revisada com cara de português falado, lendo a cena inteira.

O revisor garante o SENTIDO fala por fala; o adaptador cuida da FLUIDEZ: continuidade entre
legendas que partem uma frase, conectivos, tempos verbais (gerúndio, particípio), o verbo "to be"
traduzido ao pé da letra, pronomes sobrando, interjeições em inglês.

Custo baixo:
- trabalha em blocos grandes (o episódio inteiro cabe em 2 ou 3 chamadas num modelo de contexto
  longo, como o Gemini), com algumas falas de sobreposição como contexto;
- um resumo do episódio (1 chamada) dá a todos os blocos a mesma visão geral;
- o modelo devolve SÓ as legendas que mudou: o que já está natural não gasta tokens de saída;
- o progresso fica salvo por bloco: rodar de novo não gasta nada se a revisão não mudou.

Travas de segurança (o código confere cada mudança e descarta a que falhar):
- id que não pertence ao bloco, texto vazio ou a letra "A"/"B" no lugar do texto;
- nome do glossário que sumiu (a não ser que tenha ido para a legenda vizinha);
- legenda que estoura muito o limite de caracteres e ficou maior do que era.
"""
import hashlib
import json
import math
import re

from .agentes import bloco_glossario, limite_caracteres
from .llm import ErroModelo

# Muda sempre que o prompt ou as travas mudarem: refaz os blocos salvos com a versão antiga.
VERSAO_ADAPTADOR = 2

SCHEMA_ADAPTACAO = {
    "type": "object",
    "properties": {
        "mudancas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "texto": {"type": "string"}},
                "required": ["id", "texto"],
            },
        }
    },
    "required": ["mudancas"],
}

SCHEMA_CONTEXTO = {
    "type": "object",
    "properties": {
        "resumo": {"type": "string"},
        "falantes": {"type": "string"},
        "tom": {"type": "string"},
        "termos": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["resumo", "falantes", "tom"],
}

REGISTROS = {
    "coloquial": (
        "fala de vlog/live, coloquial brasileiro: pode usar 'pra', 'tá', 'tô', 'né', 'a gente'. "
        "Sem gírias regionais e sem palavrão que não esteja no original."),
    "neutro": (
        "português do Brasil neutro e natural, sem contrações ('para', 'está', 'estou'), "
        "como numa legenda de streaming."),
}

SISTEMA_ADAPTADOR = """\
Você é adaptador(a) de legendas para português do Brasil: o último passo antes da publicação.
A tradução já foi revisada e o SENTIDO está certo. Seu trabalho é fazer a legenda soar como
alguém falando português de verdade, lendo a cena inteira e não fala por fala.

Cada item tem: id, pt (legenda atual), en (legenda oficial em inglês, referência de sentido),
ko (coreano de transcrição automática, pode ter erros), max (limite de caracteres da legenda) e,
às vezes, tela (texto que aparece na imagem). Itens com "ctx": true são só contexto: não mude.

COMO ADAPTAR
1. Continuidade. Uma frase muitas vezes começa numa legenda e termina na seguinte. A primeira
   prepara a segunda (vírgula, conectivo ou reticências) e a segunda continua a primeira, sem
   recomeçar. Ex.: "Eu jogava jogos de tiro e me" / "divertia muito quando era criança"
   → "Quando era criança, eu jogava muito" / "jogo de tiro e me divertia demais".
2. Pedaços soltos ("Eu", "Meu", "Então"): se é hesitação, deixe com reticências ("Eu...");
   se é o começo de uma frase que continua na vizinha, redistribua as palavras entre as duas.
   Nenhuma legenda fica vazia.
3. Desfaça decalques do inglês e do coreano. Traduza a ideia, não a estrutura:
   - "have fun" → "se divertir" ("Vou ter muita diversão jogando" → "Vou me divertir muito jogando").
   - verbo "to be": escolha estar, ficar, ser, ter ou tire o verbo ("I'm so nervous" → "Tô muito
     nervosa"; "It was so fun" → "Foi muito divertido!"; "I'm curious" → "Fiquei curiosa";
     "There is one more" → "Tem mais uma").
   - ação em andamento ou que se repete → gerúndio ("I'm playing" → "Tô jogando"; "going back
     and forth" → "fico indo e voltando"); ação concluída ou estado resultante → particípio
     ("The list got shorter" → "A lista diminuiu"; "It's decided" → "Tá decidido").
   - nada de infinitivo solto onde o português conjuga o verbo.
   - o português omite o pronome quando o verbo já diz quem é ("Eu acho que eu vou" → "Acho que vou").
   - perguntas com auxiliar do inglês ("Do you...?", "Are you...?") viram perguntas diretas
     ("Você é idol?", "Tem rabo?").
4. Costure as falas com conectivos (e, mas, aí, então, porque, tipo, né) quando o original tem
   essa ligação. No máximo um por legenda; não force.
5. Interjeições em português: "Huh?" → "Hã?"/"Ué?"; "Wow" → "Uau!"/"Nossa!"; "Oh my god" →
   "Meu Deus!"; "Yes!" de comemoração → "Isso!". Ortografia atual: "Para!" (sem acento).
6. Concordância de gênero com quem fala (veja FALANTES ou SOBRE O VÍDEO): "cansada", "animada", "obrigada".
7. Registro: {registro}
8. Limites: NÃO mude o sentido, NÃO acrescente nem tire informação, NÃO traduza nomes próprios;
   siga o glossário. Os tempos das legendas são fixos: cada id continua existindo, com texto.
   Pode passar palavras de uma legenda para a vizinha, mas nunca junte duas em uma, e não repita
   na legenda seguinte o que a anterior já disse. Respeite o max de cada legenda: é um limite
   de leitura, então prefira a forma natural mais curta.

SAÍDA: devolva SÓ as legendas que você mudou, no formato
{{"mudancas": [{{"id": 12, "texto": "nova legenda"}}]}}.
Se redistribuir palavras entre vizinhas, devolva as duas. Legenda que já está natural fica de fora.
"""

SISTEMA_CONTEXTO = (
    "Você prepara o contexto para quem vai adaptar as legendas de um vídeo. Leia as legendas "
    "(em ordem) e responda em português do Brasil, curto:\n"
    "- resumo: 3 a 5 frases sobre o que acontece no vídeo;\n"
    "- falantes: quem fala, o gênero de cada um e com quem fala (público, convidado...);\n"
    "- tom: como é a conversa (ex.: descontraída, live de jogo, entrevista formal);\n"
    "- termos: nomes, jogos, bordões e piadas que se repetem (no máximo 12)."
)


def _hash(obj):
    return hashlib.sha1(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def texto_base(r):
    """Texto da revisão antes do adaptador e do encurtador (o sentido completo)."""
    return r.get("texto_antes_de_adaptar") or r.get("texto_antes_de_encurtar") or r.get("texto", "")


def desfazer(estado):
    """Volta a revisão ao texto de antes do adaptador e apaga o progresso dele."""
    n = 0
    for r in estado.get("revisao", {}).values():
        if "texto_antes_de_adaptar" in r:
            r["texto"] = r.pop("texto_antes_de_adaptar")
            r.pop("texto_antes_de_encurtar", None)
            r.pop("adaptada", None)
            n += 1
    for k in ("adaptacao_blocos", "adaptacao_contexto", "adaptacao_descartes"):
        estado.pop(k, None)
    return n


def dividir_em_blocos(n, tamanho):
    """Divide n falas em blocos de tamanho parecido (ex.: 316 com tamanho 120 -> 106, 105, 105)."""
    if n == 0:
        return []
    if not tamanho or tamanho >= n:
        return [(0, n)]
    k = math.ceil(n / tamanho)
    passo = math.ceil(n / k)
    return [(i, min(n, i + passo)) for i in range(0, n, passo)]


def _nomes_no_texto(texto, nomes):
    t = texto.lower()
    return {nm for nm in nomes if nm and nm.lower() in t}


def registro(cfg):
    reg = cfg.get("registro", "coloquial")
    return REGISTROS.get(reg, reg)       # aceita um texto livre no lugar das opções


def preparar_contexto(cliente, falas, textos, estado, salvar, contexto_extra=""):
    """1 chamada: resumo, falantes, tom e termos do episódio (reaproveitado em todos os blocos)."""
    linhas = [{"id": f["id"], "t": f["en"] or textos.get(str(f["id"]), "")} for f in falas
              if f["en"] or textos.get(str(f["id"]))]
    assinatura = _hash([VERSAO_ADAPTADOR, linhas, contexto_extra])
    salvo = estado.get("adaptacao_contexto") or {}
    if salvo.get("_assinatura") == assinatura:
        return salvo
    print(f"  Adaptador ({cliente.nome()}): lendo o episódio inteiro para o resumo...")
    partes = ["LEGENDAS:\n" + json.dumps(linhas, ensure_ascii=False, separators=(",", ":"))]
    if contexto_extra:
        partes.append(f"INFORMAÇÃO DE QUEM PEDIU A LEGENDA: {contexto_extra}")
    resp = cliente.gerar_json(SISTEMA_CONTEXTO, "\n\n".join(partes), SCHEMA_CONTEXTO)
    ctx = {k: resp.get(k) for k in ("resumo", "falantes", "tom", "termos")}
    ctx["_assinatura"] = assinatura
    estado["adaptacao_contexto"] = ctx
    salvar()
    return ctx


def _bloco_contexto(ctx, contexto_extra):
    partes = []
    if contexto_extra:
        partes.append(f"SOBRE O VÍDEO (de quem pediu a legenda): {contexto_extra}")
    if ctx:
        if ctx.get("resumo"):
            partes.append(f"RESUMO DO EPISÓDIO: {ctx['resumo']}")
        if ctx.get("falantes"):
            partes.append(f"FALANTES: {ctx['falantes']}")
        if ctx.get("tom"):
            partes.append(f"TOM: {ctx['tom']}")
        if ctx.get("termos"):
            partes.append("TERMOS RECORRENTES: " + ", ".join(map(str, ctx["termos"])))
    return "\n".join(partes)


def validar_mudancas(mudancas, ordem, textos_antes, limites, nomes):
    """Aplica as travas. ordem: ids do bloco na ordem do vídeo.
    Devolve ({id: texto} aceitas, {motivo: quantidade} descartadas)."""
    editaveis = set(ordem)
    posicao = {fid: i for i, fid in enumerate(ordem)}
    propostas = {}
    descartes = {}

    def descarta(motivo):
        descartes[motivo] = descartes.get(motivo, 0) + 1

    for m in mudancas:
        try:
            fid = int(m.get("id", -1))
        except (TypeError, ValueError):
            descarta("id inválido")
            continue
        texto = re.sub(r"\s+", " ", (m.get("texto") or "")).strip()
        if fid not in editaveis:
            descarta("fora do bloco")
        elif not texto or texto.strip("'\" ").upper() in ("A", "B"):
            descarta("texto vazio")
        elif texto != textos_antes[fid]:
            propostas[fid] = texto

    aceitas = {}
    for fid, novo in propostas.items():
        antes = textos_antes[fid]
        limite = limites[fid]
        if len(novo) > max(limite, len(antes)) * 1.15 + 2:
            descarta("estourou o limite")
            continue
        sumiram = _nomes_no_texto(antes, nomes) - _nomes_no_texto(novo, nomes)
        if sumiram:
            i = posicao[fid]
            viz = [ordem[j] for j in (i - 1, i + 1) if 0 <= j < len(ordem)]
            vizinhos = " ".join(propostas.get(v, textos_antes[v]) for v in viz)
            if sumiram - _nomes_no_texto(vizinhos, nomes):
                descarta("nome do glossário sumiu")
                continue
        aceitas[fid] = novo
    return aceitas, descartes


def adaptar(cliente, falas, estado, salvar, qa_cfg, glossario, cfg=None, contexto_extra=""):
    """Naturaliza estado["revisao"] no lugar. Guarda o texto anterior em 'texto_antes_de_adaptar'.

    cfg: seção 'adaptador' do config (tamanho_bloco, sobreposicao, resumo, registro).
    Devolve um resumo: {"mudadas": n, "blocos": n, "descartes": {...}}."""
    cfg = cfg or {}
    rev = estado.get("revisao", {})
    rev_tela = estado.get("revisao_tela", {})
    com_fala = [f for f in falas if (f.get("ko") or f.get("en")) and rev.get(str(f["id"]), {}).get("texto")]
    if not com_fala:
        return {"mudadas": 0, "blocos": 0, "descartes": {}}

    base = {str(f["id"]): texto_base(rev[str(f["id"])]) for f in com_fala}
    nomes = list((glossario or {}).get("nomes") or [])
    blocos = dividir_em_blocos(len(com_fala), cfg.get("tamanho_bloco", 120))
    sobra = int(cfg.get("sobreposicao", 8))
    sistema = SISTEMA_ADAPTADOR.format(registro=registro(cfg))

    ctx = None
    if len(blocos) > 1 and cfg.get("resumo", True):
        try:
            ctx = preparar_contexto(cliente, com_fala, base, estado, salvar, contexto_extra)
        except ErroModelo as e:     # o resumo ajuda, mas não é indispensável (a não ser numa medição)
            if cfg.get("resumo_obrigatorio"):
                raise
            print(f"    Resumo do episódio indisponível ({str(e)[:120]}); seguindo sem ele.")
    cab_contexto = _bloco_contexto(ctx, contexto_extra)

    feitos = estado.setdefault("adaptacao_blocos", {})
    # descartes por bloco, guardados no estado: uma rodada retomada ainda conta os dos blocos já feitos
    descartes_salvos = estado.setdefault("adaptacao_descartes", {})
    mudadas_agora = 0
    print(f"  Adaptador ({cliente.nome()}): {len(com_fala)} falas em {len(blocos)} bloco(s)...")
    for n_bloco, (i0, i1) in enumerate(blocos, 1):
        bloco = com_fala[i0:i1]
        assinatura = _hash([VERSAO_ADAPTADOR, sistema, cab_contexto,
                            [(f["id"], base[str(f["id"])]) for f in bloco]])
        if feitos.get(f"{i0}-{i1}") == assinatura:
            print(f"    bloco {n_bloco}/{len(blocos)}: já feito (retomado).")
            continue

        # volta o bloco ao texto revisado antes de adaptar de novo (revisão nova ou prompt novo)
        for f in bloco:
            r = rev[str(f["id"])]
            if "texto_antes_de_adaptar" in r:
                r["texto"] = r.pop("texto_antes_de_adaptar")
                r.pop("texto_antes_de_encurtar", None)
                r.pop("adaptada", None)
            elif "texto_antes_de_encurtar" in r:      # a adaptação trabalha com o sentido completo
                r["texto"] = r.pop("texto_antes_de_encurtar")

        def item(f, so_contexto=False):
            fid = str(f["id"])
            it = {"id": f["id"], "pt": rev[fid]["texto"], "en": f["en"], "ko": f["ko"],
                  "max": limite_caracteres(f, qa_cfg)}
            tela = rev_tela.get(fid, {}).get("texto")
            if tela:
                it["tela"] = tela
            if so_contexto:
                it["ctx"] = True
            return {k: v for k, v in it.items() if v not in ("", None)}

        antes = [item(f, True) for f in com_fala[max(0, i0 - sobra):i0]]
        depois = [item(f, True) for f in com_fala[i1:i1 + sobra]]
        itens = antes + [item(f) for f in bloco] + depois
        partes = ["FALAS (em ordem):\n" + json.dumps(itens, ensure_ascii=False, separators=(",", ":"))]
        if cab_contexto:
            partes.append(cab_contexto)
        g = bloco_glossario(glossario, [f["ko"] + " " + f["en"] for f in bloco])
        if g:
            partes.append("GLOSSÁRIO\n" + g)

        resp = cliente.gerar_json(sistema, "\n\n".join(partes), SCHEMA_ADAPTACAO)
        ordem = [f["id"] for f in bloco]
        textos_antes = {f["id"]: rev[str(f["id"])]["texto"] for f in bloco}
        limites = {f["id"]: limite_caracteres(f, qa_cfg) for f in bloco}
        aceitas, descartes = validar_mudancas(resp.get("mudancas", []), ordem, textos_antes,
                                              limites, nomes)
        for fid, novo in aceitas.items():
            r = rev[str(fid)]
            r["texto_antes_de_adaptar"] = r["texto"]
            r["texto"] = novo
            r["adaptada"] = True
        descartes_salvos[f"{i0}-{i1}"] = descartes
        mudadas_agora += len(aceitas)
        feitos[f"{i0}-{i1}"] = assinatura
        salvar()
        extra = (" (descartadas: " + ", ".join(f"{v} {k}" for k, v in descartes.items()) + ")"
                 if descartes else "")
        print(f"    bloco {n_bloco}/{len(blocos)}: {len(aceitas)} de {len(bloco)} legendas adaptadas{extra}")

    # blocos com outra divisão (o número de falas mudou) não valem mais
    validas = {f"{i0}-{i1}" for i0, i1 in blocos}
    for k in [k for k in feitos if k not in validas]:
        feitos.pop(k)
    for k in [k for k in descartes_salvos if k not in validas]:
        descartes_salvos.pop(k)
    salvar()
    total_descartes = {}
    for descartes in descartes_salvos.values():
        for k, v in descartes.items():
            total_descartes[k] = total_descartes.get(k, 0) + v
    total = sum(1 for r in rev.values() if r.get("adaptada"))
    return {"mudadas": total, "mudadas_agora": mudadas_agora, "blocos": len(blocos),
            "descartes": total_descartes}
