"""Clientes de modelo com saída em JSON.

- Ollama: modelos locais (tradutores).
- Gemini: API do Google AI Studio.
- OpenAICompat: qualquer API no formato da OpenAI (Mistral, Groq, OpenRouter...).
- ComReserva: usa um cliente principal e cai para uma reserva quando a cota acaba.

Todos os clientes medem o próprio uso (requisições, tokens, tempo de espera), o que
alimenta a comparação de custo e tempo entre provedores.
"""
import json
import os
import re
import time
from collections import deque

import requests


class ErroModelo(RuntimeError):
    """Erro definitivo do provedor (chave inválida, cota esgotada...). Aciona a reserva."""


class LoteGrandeDemais(RuntimeError):
    """O pedido não cabe no limite de tokens do provedor. O chamador divide o lote."""


def _extrair_json(texto):
    """Aceita JSON puro ou JSON dentro de ```json ...``` (modelos pequenos às vezes fazem isso)."""
    texto = (texto or "").strip()
    texto = re.sub(r"<think>.*?</think>", "", texto, flags=re.S).strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", texto, flags=re.S)
    if m:
        texto = m.group(1)
    inicio = texto.find("{")
    fim = texto.rfind("}")
    if inicio == -1 or fim == -1:
        raise ValueError(f"Resposta sem JSON: {texto[:200]}")
    return json.loads(texto[inicio:fim + 1])


def estimar_tokens(texto):
    """Estimativa simples: ~4 caracteres latinos por token; hangul/CJK ~1 caractere por token."""
    ascii_ = sum(1 for c in texto if ord(c) < 128)
    return int(ascii_ / 4 + (len(texto) - ascii_) * 1.0) + 8


def trecho_da_resposta(texto, linhas=4, max_caracteres=400):
    """As primeiras linhas do corpo de uma resposta de erro, numa linha só, para o log."""
    partes = [x.strip() for x in str(texto or "").splitlines() if x.strip()][:linhas]
    junto = " | ".join(partes)
    return junto if len(junto) <= max_caracteres else junto[:max_caracteres] + "..."


def _segundos(valor):
    """Converte '7.66s', '1m2.5s', '2h3m' ou '12' em segundos."""
    if valor is None:
        return 0.0
    valor = str(valor).strip()
    try:
        return float(valor)
    except ValueError:
        pass
    total = 0.0
    for numero, unidade in re.findall(r"([\d.]+)\s*(ms|h|m|s)", valor):
        n = float(numero)
        total += {"ms": n / 1000, "s": n, "m": n * 60, "h": n * 3600}[unidade]
    return total


def schema_estrito(schema):
    """Versão "strict" do schema (exigida por OpenAI/Groq/Mistral no modo json_schema):
    todo objeto com additionalProperties=false e todas as propriedades obrigatórias. Campos que
    eram opcionais passam a aceitar null, que é como o modo estrito representa "pode faltar"."""
    if isinstance(schema, dict):
        novo = {k: schema_estrito(v) for k, v in schema.items()}
        if novo.get("type") == "object" and "properties" in novo:
            obrigatorios = set(schema.get("required", list(novo["properties"])))
            props = {}
            for nome, p in novo["properties"].items():
                if nome not in obrigatorios and isinstance(p.get("type"), str):
                    p = {**p, "type": [p["type"], "null"]}
                props[nome] = p
            novo["properties"] = props
            novo["additionalProperties"] = False
            novo["required"] = list(props)
        return novo
    if isinstance(schema, list):
        return [schema_estrito(x) for x in schema]
    return schema


FORMATOS = ["json_schema_estrito", "json_schema", "json_object"]


class ClienteBase:
    """Contabilidade comum: requisições, tokens e tempo esperando por limites."""

    def __init__(self):
        self.uso = {"requisicoes": 0, "tokens_entrada": 0, "tokens_saida": 0,
                    "falhas": 0, "espera_s": 0.0, "modelos": []}

    def _registrar(self, entrada, saida, modelo=None):
        self.uso["requisicoes"] += 1
        self.uso["tokens_entrada"] += int(entrada or 0)
        self.uso["tokens_saida"] += int(saida or 0)
        modelo = modelo or getattr(self, "modelo", None)
        if modelo and modelo not in self.uso["modelos"]:
            self.uso["modelos"].append(modelo)

    def _mostrar_corpo(self, status, texto):
        """Grava no log o corpo de um 429/503 (só quando muda), para saber de quem é o limite:
        da nossa conta (cota, por minuto) ou do provedor (sobrecarga, "rate-limited upstream")."""
        trecho = trecho_da_resposta(texto)
        if trecho and trecho != getattr(self, "_ultimo_corpo", None):
            self._ultimo_corpo = trecho
            print(f"    resposta {status}: {trecho}")

    def _dormir(self, segundos, motivo=None):
        if segundos <= 0:
            return
        if motivo:
            print(f"    {motivo}; aguardando {segundos:.0f}s...")
        self.uso["espera_s"] += segundos
        time.sleep(segundos)


# ---------------------------------------------------------------- Ollama

# Endereço do Ollama quando o config.yaml não define "url". No Docker, o docker-compose.yml aponta
# OLLAMA_URL para o serviço ollama (http://ollama:11434).
OLLAMA_URL_PADRAO = "http://localhost:11434"


class Ollama(ClienteBase):
    def __init__(self, modelo, url=None, num_ctx=4096,
                 temperatura=0.3, timeout=900, num_gpu=None):
        super().__init__()
        # num_gpu: quantas camadas do modelo vão para a GPU. None = o Ollama decide. Em placas pequenas
        # no Windows, fixar um valor evita que o driver "empreste" RAM para a GPU (memória
        # compartilhada), o que é bem mais lento que rodar as camadas restantes na CPU.
        self.num_gpu = num_gpu
        self.modelo = modelo
        self.url = (url or os.environ.get("OLLAMA_URL") or OLLAMA_URL_PADRAO).rstrip("/")
        self.num_ctx = num_ctx
        self.temperatura = temperatura
        self.timeout = timeout

    def nome(self):
        return f"ollama:{self.modelo}"

    def checar(self):
        r = requests.get(f"{self.url}/api/tags", timeout=10)
        r.raise_for_status()
        instalados = [m["name"] for m in r.json().get("models", [])]
        alvo = self.modelo if ":" in self.modelo else self.modelo + ":latest"
        if alvo not in instalados:
            raise ErroModelo(
                f"Modelo {self.modelo} não está instalado. Rode: ollama pull {self.modelo}\n"
                f"Instalados: {', '.join(instalados) or 'nenhum'}")
        return True

    def gpu_pct(self):
        """Quanto do modelo carregado está na VRAM (o resto roda na CPU/RAM, bem mais devagar)."""
        try:
            r = requests.get(f"{self.url}/api/ps", timeout=10)
            r.raise_for_status()
            for m in r.json().get("models", []):
                if m.get("name", "").split(":")[0] == self.modelo.split(":")[0] and m.get("size"):
                    return 100.0 * m.get("size_vram", 0) / m["size"]
        except (requests.RequestException, ValueError, KeyError):
            pass
        return None

    def gerar_json(self, sistema, usuario, schema):
        if "qwen3" in self.modelo.lower():
            usuario = usuario + "\n/no_think"
        corpo = {
            "model": self.modelo,
            "messages": [{"role": "system", "content": sistema},
                         {"role": "user", "content": usuario}],
            "format": schema,          # saída estruturada (JSON schema)
            "stream": False,
            "think": False,            # desliga o "modo pensamento" (Qwen3 etc.)
            "keep_alive": "30m",       # mantém o modelo carregado entre os lotes
            "options": {"num_ctx": self.num_ctx, "temperature": self.temperatura,
                        **({"num_gpu": self.num_gpu} if self.num_gpu is not None else {})},
        }
        r = requests.post(f"{self.url}/api/chat", json=corpo, timeout=self.timeout)
        if r.status_code == 400 and "think" in r.text:
            corpo.pop("think")  # versões antigas do Ollama não conhecem esse campo
            r = requests.post(f"{self.url}/api/chat", json=corpo, timeout=self.timeout)
        r.raise_for_status()
        dados = r.json()
        self._registrar(dados.get("prompt_eval_count"), dados.get("eval_count"))
        return _extrair_json(dados["message"]["content"])


# ---------------------------------------------------------------- Gemini

class Gemini(ClienteBase):
    def __init__(self, modelo, temperatura=0.2, pausa_entre_chamadas=4.0, reservas=None, raciocinio=None,
                 timeout_s=180):
        super().__init__()
        self.raciocinio = raciocinio    # minimal/low/medium/high; None = padrão do modelo
        from google import genai  # importado só se for usar
        chave = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not chave:
            raise ErroModelo(
                "Falta a chave GEMINI_API_KEY. Crie em https://aistudio.google.com/apikey "
                "e coloque no arquivo .env (veja o README).")
        from google.genai import types
        # timeout próprio e sem as novas tentativas internas da biblioteca: com elas, um 429 com
        # "retry in 6h" podia deixar a chamada parada por horas sem mostrar nada. As tentativas
        # e esperas ficam por conta do laço em gerar_json, que avisa no terminal.
        self.cliente = genai.Client(api_key=chave, http_options=types.HttpOptions(
            timeout=timeout_s * 1000, retry_options=types.HttpRetryOptions(attempts=1)))
        self.modelo = modelo
        # Cada modelo tem a sua própria cota diária gratuita: quando uma acaba, passamos ao próximo.
        self.fila = [m for m in (reservas or []) if m != modelo]
        self.temperatura = temperatura
        self.pausa = pausa_entre_chamadas
        self._ultima = 0.0

    def nome(self):
        return f"gemini:{self.modelo}"

    def listar_modelos(self):
        return [m.name.split("/")[-1] for m in self.cliente.models.list()]

    def checar(self):
        disponiveis = self.listar_modelos()
        if self.modelo not in disponiveis:
            sugestoes = [m for m in disponiveis if "flash" in m or "pro" in m][:15]
            raise ErroModelo(f"Modelo {self.modelo} não encontrado. Alguns disponíveis: {sugestoes}")
        return True

    _ORCAMENTO_2X = {"minimal": 0, "low": 1024, "medium": 4096, "high": 16384}

    def _config_raciocinio(self, types):
        if not self.raciocinio:
            return None
        nivel = str(self.raciocinio).lower()
        if self.modelo.startswith("gemini-2"):   # família 2.x: orçamento em tokens
            return types.ThinkingConfig(thinking_budget=self._ORCAMENTO_2X.get(nivel, 1024))
        return types.ThinkingConfig(thinking_level=getattr(types.ThinkingLevel, nivel.upper(), None))

    def gerar_json(self, sistema, usuario, schema):
        from google.genai import types
        self._dormir(self.pausa - (time.time() - self._ultima))
        tentativas = 0
        trocas_por_instabilidade = 0   # sem limite, dois modelos sobrecarregados viravam pingue-pongue
        while True:
            try:
                resp = self.cliente.models.generate_content(
                    model=self.modelo,
                    contents=usuario,
                    config=types.GenerateContentConfig(
                        system_instruction=sistema,
                        response_mime_type="application/json",
                        response_json_schema=schema,
                        temperature=self.temperatura,
                        thinking_config=self._config_raciocinio(types),
                    ),
                )
                self._ultima = time.time()
                meta = getattr(resp, "usage_metadata", None)
                entrada = getattr(meta, "prompt_token_count", 0) or 0
                # tokens de "pensamento" são cobrados como saída
                saida = (getattr(meta, "candidates_token_count", 0) or 0) + \
                        (getattr(meta, "thoughts_token_count", 0) or 0)
                self._registrar(entrada, saida)
                return _extrair_json(resp.text or "")
            except Exception as e:
                msg = str(e)
                tentativas += 1
                self.uso["falhas"] += 1
                diaria = "per day" in msg.lower() or "PerDay" in msg
                # erros passageiros do servidor: sobrecarga (503), prazo estourado (504), erro
                # interno (500/502) ou a conexão que caiu / passou do timeout
                ocupado = any(x in msg for x in ("503", "UNAVAILABLE", "504", "DEADLINE_EXCEEDED",
                                                 "500 INTERNAL", "502", "INTERNAL"))
                ocupado = ocupado or "timed out" in msg.lower() or "timeout" in type(e).__name__.lower()
                limite = "429" in msg or "RESOURCE_EXHAUSTED" in msg
                if limite or ocupado:
                    codigo = re.match(r"\s*(\d{3})\b", msg)
                    self._mostrar_corpo(codigo.group(1) if codigo else "do servidor", msg)
                if self.raciocinio and "400" in msg and "think" in msg.lower():
                    print(f"    {self.modelo} não aceita ajuste de raciocínio; usando o padrão.")
                    self.raciocinio = None
                    continue
                # modelo desativado pelo Google (404): sai da fila de vez e passa para o próximo
                if ("404" in msg or "NOT_FOUND" in msg) and self.fila:
                    antigo, self.modelo = self.modelo, self.fila.pop(0)
                    print(f"    {antigo}: modelo indisponível. Trocando para {self.modelo}...")
                    tentativas = 0
                    continue
                pode_trocar = diaria or trocas_por_instabilidade < len(self.fila)
                if (diaria or (ocupado and tentativas >= 2)) and pode_trocar:
                    if self.fila:
                        if not diaria:
                            trocas_por_instabilidade += 1
                        motivo = "cota diária esgotada" if diaria else "sobrecarregado"
                        antigo, self.modelo = self.modelo, self.fila.pop(0)
                        if not diaria:
                            self.fila.append(antigo)  # sobrecarga passa; pode voltar a ele depois
                        print(f"    {antigo}: {motivo}. Trocando para {self.modelo}...")
                        tentativas = 0
                        continue
                    if diaria:
                        raise ErroModelo(
                            "Cota diária do Gemini esgotada em todos os modelos do config. O progresso "
                            "está salvo: rode o mesmo comando amanhã que ele continua de onde parou.") from e
                if (limite or ocupado) and tentativas <= 4:
                    motivo = "Gemini sobrecarregado/lento" if ocupado else "Gemini no limite por minuto"
                    self._dormir(min(120, 10 * 2 ** (tentativas - 1)), motivo)
                    continue
                if limite or ocupado:   # vira ErroModelo para a reserva (ComReserva) assumir
                    raise ErroModelo(f"Gemini instável depois de {tentativas} tentativas: {msg[:160]}") from e
                raise


# ------------------------------------------------------ APIs formato OpenAI

class OpenAICompat(ClienteBase):
    """Qualquer API no formato da OpenAI: Mistral, Groq, OpenRouter, DeepSeek...

    Para provedores com limite de tokens por minuto/dia (caso da Groq na camada gratuita),
    informe limite_tokens_minuto / limite_tokens_dia: o cliente controla o ritmo sozinho,
    usando os cabeçalhos x-ratelimit-* que a API devolve e uma janela própria de 60 s,
    e recusa (LoteGrandeDemais) pedidos que nunca caberiam, para o lote ser dividido.
    """

    def __init__(self, modelo, url, chave_env, temperatura=0.2, pausa_entre_chamadas=1.5,
                 timeout=300, limite_tokens_minuto=None, limite_tokens_dia=None, extra=None,
                 espera_max_cota_s=900, formato="json_schema_estrito", raciocinio=None):
        super().__init__()
        self.modelo = modelo
        self.url = url.rstrip("/")
        self.chave_env = chave_env
        self.chave = os.environ.get(chave_env, "")
        if not self.chave:
            raise ErroModelo(f"Falta a chave {chave_env} no arquivo .env.")
        self.temperatura = temperatura
        self.pausa = pausa_entre_chamadas
        self.timeout = timeout
        self.tpm = limite_tokens_minuto
        self.tpd = limite_tokens_dia
        self.extra = dict(extra or {})
        if raciocinio:                  # modelos com raciocínio (gpt-oss, Magistral...): low/medium/high
            self.extra.setdefault("reasoning_effort", raciocinio)
        # Saída estruturada: tenta o schema estrito da API; se o provedor/modelo não aceitar,
        # cai para json_schema simples e depois para json_object (schema só no prompt).
        self.formato = formato if formato in FORMATOS else "json_schema_estrito"
        self.espera_max_cota = espera_max_cota_s
        self._ultima = 0.0
        self._janela = deque()          # (instante, tokens) dos últimos 60 s
        self._restante_tokens = None    # do cabeçalho x-ratelimit-remaining-tokens
        self._reset_tokens_em = 0.0
        self._fator_saida = 0.6         # saída ≈ 60% da entrada; recalibrado a cada resposta

    def nome(self):
        host = self.url.split("//")[-1].split("/")[0]
        return f"{host}:{self.modelo}"

    def _cab(self):
        return {"Authorization": f"Bearer {self.chave}", "Content-Type": "application/json"}

    def listar_modelos(self):
        r = requests.get(f"{self.url}/models", headers=self._cab(), timeout=30)
        if r.status_code == 401:
            raise ErroModelo(f"Chave {self.chave_env} recusada (401). Confira o .env.")
        r.raise_for_status()
        return sorted(m["id"] for m in r.json().get("data", []))

    def checar(self):
        disponiveis = self.listar_modelos()
        if self.modelo not in disponiveis:
            raise ErroModelo(f"Modelo {self.modelo} não encontrado. Disponíveis: {disponiveis[:25]}")
        return True

    # ---- controle de ritmo por tokens

    def _tokens_na_janela(self):
        agora = time.time()
        while self._janela and agora - self._janela[0][0] > 60:
            self._janela.popleft()
        return sum(t for _, t in self._janela)

    def _aguardar_vaga(self, estimativa):
        if not self.tpm:
            return
        if estimativa > self.tpm * 0.9:
            raise LoteGrandeDemais(
                f"pedido de ~{estimativa} tokens não cabe no limite de {self.tpm} tokens/min")
        while True:
            usados = self._tokens_na_janela()
            espera = 0.0
            if usados + estimativa > self.tpm * 0.95 and self._janela:
                espera = 60 - (time.time() - self._janela[0][0]) + 0.5
            if self._restante_tokens is not None and self._restante_tokens < estimativa:
                espera = max(espera, self._reset_tokens_em - time.time() + 0.5)
            if espera <= 0:
                return
            self._dormir(min(espera, 61), f"{self.nome()}: respeitando limite de tokens/min")
            self._restante_tokens = None

    def _ler_cabecalhos(self, r):
        restante = r.headers.get("x-ratelimit-remaining-tokens")
        if restante is not None:
            try:
                self._restante_tokens = int(float(restante))
                self._reset_tokens_em = time.time() + _segundos(r.headers.get("x-ratelimit-reset-tokens"))
            except ValueError:
                self._restante_tokens = None

    # ---- chamada

    def _corpo(self, sistema, usuario, schema):
        if self.formato == "json_object":
            sistema = (sistema + "\n\nResponda APENAS com um objeto JSON válido que siga este schema:\n"
                       + json.dumps(schema, ensure_ascii=False))
            formato = {"type": "json_object"}
        else:
            estrito = self.formato == "json_schema_estrito"
            formato = {"type": "json_schema",
                       "json_schema": {"name": "resposta", "strict": estrito,
                                       "schema": schema_estrito(schema) if estrito else schema}}
        corpo = {
            "model": self.modelo,
            "messages": [{"role": "system", "content": sistema},
                         {"role": "user", "content": usuario}],
            "temperature": self.temperatura,
            "response_format": formato,
            **self.extra,
        }
        return corpo, estimar_tokens(sistema) + estimar_tokens(usuario)

    def _rebaixar_formato(self, r):
        """Se a API recusou o formato de saída, passa para o próximo mais simples."""
        texto = r.text.lower()
        if r.status_code in (400, 422) and any(p in texto for p in
                                                ("response_format", "json_schema", "schema", "strict")):
            i = FORMATOS.index(self.formato)
            if i + 1 < len(FORMATOS):
                print(f"    {self.nome()}: não aceitou '{self.formato}'; usando '{FORMATOS[i + 1]}'.")
                self.formato = FORMATOS[i + 1]
                return True
        return False

    def gerar_json(self, sistema, usuario, schema):
        corpo, entrada_est = self._corpo(sistema, usuario, schema)
        estimativa = int(entrada_est * (1 + self._fator_saida))

        for tentativa in range(1, 9):
            self._aguardar_vaga(estimativa)
            self._dormir(self.pausa - (time.time() - self._ultima))
            try:
                r = requests.post(f"{self.url}/chat/completions", headers=self._cab(),
                                  json=corpo, timeout=self.timeout)
            except requests.RequestException as e:
                self.uso["falhas"] += 1
                if tentativa >= 8:
                    raise
                self._dormir(10, f"Falha de conexão ({e.__class__.__name__})")
                continue
            self._ultima = time.time()
            self._ler_cabecalhos(r)

            if r.status_code == 413:
                self.uso["falhas"] += 1
                raise LoteGrandeDemais(f"{self.nome()}: pedido grande demais (413)")
            if r.status_code in (429, 500, 502, 503, 504):
                self.uso["falhas"] += 1
                self._mostrar_corpo(r.status_code, r.text)
                texto = r.text.lower()
                espera_pedida = _segundos(r.headers.get("retry-after"))
                m = re.search(r"try again in ([\dhms.]+)", texto)
                if m:
                    espera_pedida = max(espera_pedida, _segundos(m.group(1)))
                if r.status_code == 429 and ("per day" in texto or "(tpd)" in texto or "(rpd)" in texto
                                             or "daily" in texto or "monthly" in texto
                                             or "quota" in texto):
                    # Limite diário móvel (Groq): se libera logo, vale esperar; se não, é cota.
                    if 0 < espera_pedida <= self.espera_max_cota:
                        self._dormir(espera_pedida + 2, f"{self.nome()}: limite diário de tokens")
                        continue
                    raise ErroModelo(f"Cota esgotada em {self.nome()}: {r.text[:200]}")
                if "request too large" in texto or "reduce your message size" in texto:
                    raise LoteGrandeDemais(f"{self.nome()}: {r.text[:150]}")
                pausa = min(120, max(espera_pedida, 5 * 2 ** (tentativa - 1)))
                self._dormir(pausa, f"{self.nome()} ocupado/limite ({r.status_code})")
                continue
            if r.status_code >= 400:
                if self._rebaixar_formato(r):
                    corpo, entrada_est = self._corpo(sistema, usuario, schema)
                    continue
                raise ErroModelo(f"{self.nome()} respondeu {r.status_code}: {r.text[:300]}")

            dados = r.json()
            usage = dados.get("usage") or {}
            entrada = usage.get("prompt_tokens") or entrada_est
            saida = usage.get("completion_tokens") or 0
            self._registrar(entrada, saida)
            self._janela.append((time.time(), entrada + saida))
            if entrada:
                # recalibra a estimativa de saída (média móvel)
                self._fator_saida = 0.7 * self._fator_saida + 0.3 * (saida / entrada)
            return _extrair_json(dados["choices"][0]["message"]["content"])
        raise ErroModelo(f"{self.nome()} continuou ocupado depois de várias tentativas.")


# ----------------------------------------------------------------- reserva

class ComReserva:
    """Usa o cliente principal; se a cota dele acabar (ou ele falhar de vez), passa para a reserva."""

    def __init__(self, principal, cfg_reserva):
        self.clientes = [principal]
        self.cfg_reserva = cfg_reserva
        self.trocou = False

    @property
    def atual(self):
        return self.clientes[-1]

    @property
    def uso(self):
        total = {"requisicoes": 0, "tokens_entrada": 0, "tokens_saida": 0,
                 "falhas": 0, "espera_s": 0.0, "modelos": []}
        for c in self.clientes:
            for k, v in c.uso.items():
                if k == "modelos":
                    total[k] += [m for m in v if m not in total[k]]
                else:
                    total[k] += v
        return total

    def nome(self):
        return self.atual.nome() + ("" if self.trocou else " (com reserva)")

    def checar(self):
        return self.atual.checar()

    def gerar_json(self, sistema, usuario, schema):
        try:
            return self.atual.gerar_json(sistema, usuario, schema)
        except ErroModelo as e:
            if self.trocou or not self.cfg_reserva:
                raise
            print(f"    {self.atual.nome()} indisponível ({str(e)[:120]}).")
            self.clientes.append(criar_cliente(self.cfg_reserva))
            self.trocou = True
            print(f"    Passando para a reserva: {self.atual.nome()}")
            return self.atual.gerar_json(sistema, usuario, schema)


def criar_cliente(cfg):
    """cfg: dict com 'provedor', 'modelo' e opções (veja config.yaml)."""
    prov = cfg.get("provedor", "ollama")
    if prov == "ollama":
        return Ollama(cfg["modelo"], url=cfg.get("url"),
                      num_ctx=cfg.get("num_ctx", 4096), temperatura=cfg.get("temperatura", 0.3),
                      num_gpu=cfg.get("num_gpu"))
    if prov == "gemini":
        cli = Gemini(cfg["modelo"], temperatura=cfg.get("temperatura", 0.2),
                     pausa_entre_chamadas=cfg.get("pausa_entre_chamadas", 4.0),
                     reservas=cfg.get("modelos_reserva"), raciocinio=cfg.get("raciocinio"))
    elif prov == "openai":
        cli = OpenAICompat(cfg["modelo"], cfg["url"], cfg.get("chave", "OPENAI_API_KEY"),
                           temperatura=cfg.get("temperatura", 0.2),
                           pausa_entre_chamadas=cfg.get("pausa_entre_chamadas", 1.5),
                           limite_tokens_minuto=cfg.get("limite_tokens_minuto"),
                           limite_tokens_dia=cfg.get("limite_tokens_dia"),
                           extra=cfg.get("extra"),
                           formato=cfg.get("formato", "json_schema_estrito"),
                           raciocinio=cfg.get("raciocinio"))
    elif prov == "simulado":
        from .simulado import Simulado
        return Simulado(cfg.get("modelo", "simulado"))
    else:
        raise ValueError(f"Provedor desconhecido: {prov}")
    return ComReserva(cli, cfg["reserva"]) if cfg.get("reserva") else cli
