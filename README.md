<div align="center">

# 🎬 Legendador

**Agentes de IA que transcrevem e traduzem legendas de vídeos (coreano/inglês → português do Brasil) com dupla checagem, mantendo a sincronia com a fala.**

[![CI](https://github.com/elleoliveir/legendador/actions/workflows/ci.yml/badge.svg)](https://github.com/elleoliveir/legendador/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-green)
![Roda local](https://img.shields.io/badge/GPU-RTX%203050%204%20GB-76b900)

**Português** · [English](README.en.md)

</div>

---

## O problema

Fãs brasileiros de conteúdo coreano dependem de legendas automáticas ruins (dessincronizadas, com tradução literal) ou de voluntários que levam dias para traduzir um vídeo. Tradução automática direta do coreano erra nuance; a legenda oficial em inglês às vezes simplifica. Nenhuma das duas sozinha é confiável.

## A solução

Um pipeline que **traduz duas vezes por caminhos independentes** (coreano → português e inglês → português) e coloca um **agente revisor** para comparar as duas versões com o original, escolher, fundir ou corrigir, e marcar o que precisa de olho humano. Tudo isso **sem mexer na minutagem**: os tempos vêm de uma legenda humana ou do tempo de cada palavra detectado pelo Whisper.

```mermaid
flowchart LR
    V[🎞️ Vídeo] -->|ffmpeg| AU[Áudio 16 kHz]
    AU -->|Whisper large-v3-turbo<br/>+ detector de voz| KO[Coreano<br/>com tempo por palavra]
    EN[Legenda oficial<br/>em inglês] --> AL
    KO --> AL{{Alinhamento<br/>palavra → fala}}
    AL --> TA[Tradutor A<br/>KO → PT<br/>qwen3:4b local]
    AL --> TB[Tradutor B<br/>EN → PT<br/>qwen3:4b local]
    TA --> RV[Revisor<br/>Groq · Gemini · Ollama]
    TB --> RV
    RV --> AD[Adaptador<br/>cena inteira · Gemini]
    GL[(Glossário)] -.-> TA & TB & RV & AD
    AD --> QA{{Checagem<br/>42 car/linha · 17 car/s}}
    QA -->|fora do padrão| EC[Encurtador]
    EC --> QA
    QA --> SRT[📄 .srt PT-BR]
    QA --> REL[📋 Relatório<br/>alertas p/ revisão humana]
    SRT -->|ffmpeg| MKV[🎬 MKV / MP4]
```

## Destaques

- **Dupla checagem real:** duas traduções independentes + um revisor que vê o original. Divergências viram alertas no relatório, em vez de erros silenciosos.
- **Sincronia por palavra:** o Whisper marca o tempo de cada palavra; o detector de voz corta música e silêncio (onde o Whisper costuma inventar texto); as legendas são cortadas nas pausas reais.
- **Custo zero, hardware modesto:** tradutores rodam localmente num notebook com RTX 3050 de 4 GB; o revisor usa camadas gratuitas de API, com **troca automática de provedor** quando uma cota acaba.
- **Robusto a limites de API:** controle de ritmo por tokens/minuto (lendo os cabeçalhos `x-ratelimit-*`), divisão automática de lotes grandes demais, espera inteligente em limites diários móveis e progresso salvo a cada lote — dá para interromper e continuar.
- **Saída estruturada e validada:** todos os agentes respondem em JSON com schema; IDs que faltam são pedidos de novo; um corretor que reescreve demais é ignorado.
- **Texto de tela separado da fala:** títulos e comentários da edição (`[Jogo de aquecimento]`, `(Rindo muito)`) saem numa legenda própria no topo da tela, traduzidos e revisados à parte e nunca encurtados; a fala fica embaixo, com o limite de leitura só para ela.
- **Adaptador de cena inteira:** depois do revisor, um agente lê o episódio em blocos grandes, com um resumo de quem fala e do tom, e naturaliza o português: costura frases partidas entre legendas, troca decalques ("Vou ter muita diversão" → "Vou me divertir muito"), acerta gerúndio e particípio e a concordância de gênero. Devolve só o que mudou (um vídeo de 15 min ≈ 4 requisições), e travas no código descartam mudança que some com nome do glossário ou estoura o limite.
- **Revisão econômica:** uma triagem sem IA aceita as falas em que as duas traduções já concordam, e o revisor só escreve texto quando muda algo — menos tempo no modelo local e menos cota nas APIs.
- **Sala de revisão:** vídeo e legenda lado a lado com a lista de falas, avisos de leitura e comparação entre versões; detecta sozinha o vídeo baixado e a tradução nova.
- **Padrão de legenda profissional:** máx. 2 linhas × 42 caracteres e 17 caracteres por segundo; o que estoura volta para o agente encurtar.

## Comparação de revisores

O revisor é a etapa que mais pesa na qualidade e a única que depende de API externa. O script [`comparar_revisores.py`](comparar_revisores.py) roda **Groq, Gemini e um modelo local (Ollama)** sobre exatamente as mesmas entradas e o mesmo prompt, e mede tempo, tokens, custo e qualidade (automática + avaliação humana cega).

Cada provedor usa os recursos da própria API no mesmo patamar: saída estruturada com schema validado pela API (nativo no Gemini e no Ollama, `json_schema` estrito na Groq, com recuo automático se o modelo não aceitar) e raciocínio no nível baixo onde o modelo tem (gpt-oss na Groq, Gemini 3.x).

<!-- RESULTADOS:INICIO -->
Episódio de teste: `cgpGGA_jyXA` (15 min de vídeo, 316 falas). Mesmas entradas e mesmo prompt para todos os revisores (KO do Whisper, legenda oficial em EN, traduções A e B do `qwen3:4b` local). Revisão no modo `economico`; 25 falas em que A e B já concordavam foram aceitas sem IA, iguais para todos.

| Revisor | Modelo | Tempo total | Espera por limites | Requisições | Tokens (entrada / saída) | Custo real | Custo se fosse pago | Custo por hora de vídeo | Dentro do padrão | Alertas | Aderência ao glossário | Texto de tela preservado | Nota humana (1–5) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **groq** | `openai/gpt-oss-120b`<br><sub>raciocínio low · json schema estrito</sub> | 18 min 14 s | 16 min 05 s | 65 | 67.933 / 46.067 | US$ 0.00 | US$ 0.0378 | US$ 0.1497 | 97% | 0 | 100% | 189/189 | 2.90 (n=30) |
| **gemini** | `gemini-3.8-flash`<br><sub>raciocínio low</sub> | 36 min 48 s | 9 min 38 s | 8 | 33.614 / 14.680 | US$ 0.00 | US$ 0.0803 | US$ 0.3177 | 98% | 0 | 100% | 189/189 | 3.67 (n=30) |
| **ollama** | `qwen3:8b`<br><sub>raciocínio desligado · 41% na GPU</sub> | 28 min 49 s | 0 s | 29 | 45.039 / 10.649 | US$ 0.00 | local | local | 93% | 0 | 50% | 189/189 | 3.03 (n=30) |

- **Custo real:** as APIs rodaram na camada gratuita; o Ollama roda no próprio notebook (RTX 3050, 4 GB), sem custo de API. **Custo se fosse pago:** tokens medidos × preço por milhão de tokens (configurável em `config.yaml`, seção `comparacao`).
- **Dentro do padrão:** falas com no máximo 2 linhas de 42 caracteres e até 17 caracteres por segundo, depois do encurtador.
- **Nota humana:** avaliação cega (as opções aparecem embaralhadas, sem o nome do revisor) numa amostra que prioriza falas em que os revisores discordam.
<!-- RESULTADOS:FIM -->

**Como a qualidade é medida**

| Métrica | O que diz |
|---|---|
| Dentro do padrão | % de falas com ≤ 2 linhas de 42 caracteres e ≤ 17 car/s depois do encurtador |
| Alertas | quantas falas o revisor marcou como dúvida real de sentido |
| Aderência ao glossário | % das ocorrências de termos do glossário traduzidas como combinado |
| Nota humana (1–5) | avaliação **cega**: as versões aparecem embaralhadas, sem o nome do revisor, numa amostra que prioriza falas em que os revisores discordam |

## Documentação

| Arquivo | Conteúdo |
|---|---|
| [`PASSO_A_PASSO.md`](PASSO_A_PASSO.md) | instalação no Windows do zero, uso e os problemas reais que apareceram (com solução) |
| [`DECISOES.md`](DECISOES.md) | cada decisão de projeto: o problema, a escolha e o que foi descartado |
| [`PROMPTS.md`](PROMPTS.md) | o texto exato que cada agente recebe, capturado do código |
| [`docs/PROGRESSO.md`](docs/PROGRESSO.md) | diário de testes: resultados até agora, problemas encontrados, soluções e próximos passos |

## Instalação

Testado no Windows com Python 3.14, RTX 3050 (4 GB) e 16 GB de RAM.

```powershell
git clone https://github.com/elleoliveir/legendador.git
cd legendador
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"   # Whisper na GPU (opcional)

winget install Ollama.Ollama Gyan.FFmpeg
ollama pull qwen3:4b
```

Copie `.env.exemplo` para `.env` e preencha as chaves que for usar (todas têm camada gratuita):

| Variável | Onde criar |
|---|---|
| `GROQ_API_KEY` | https://console.groq.com/keys |
| `GEMINI_API_KEY` | https://aistudio.google.com/apikey |
| `OPENROUTER_API_KEY` | https://openrouter.ai/keys (reserva do adaptador) |

```powershell
python traduzir.py --checar              # testa modelos do pipeline, chaves e ffmpeg
python comparar_revisores.py --checar    # testa os revisores da comparação
```

## Rodar com Docker

Alternativa à instalação acima: a imagem já traz Python 3.13, ffmpeg, Deno e yt-dlp. As pastas `entrada/`, `saida/`, `trabalho/` e `resultados/` do projeto são montadas como volumes, e as chaves vêm do `.env` pelo `env_file`, sem entrar na imagem.

```powershell
docker compose build
docker compose --profile cpu up -d ollama            # Ollama na CPU (com GPU: --profile gpu up -d ollama-gpu)
docker compose exec ollama ollama pull qwen3:4b      # com GPU: exec ollama-gpu
docker compose run --rm legendador python traduzir.py --checar
docker compose run --rm legendador python traduzir.py --ko saida/EP.ko.srt --en entrada/EP.en.srt
docker compose up legendador                         # sala de revisão em http://127.0.0.1:8765
docker compose run --rm legendador python -m pytest -q
```

- **GPU no Windows:** o perfil `gpu` precisa do WSL2 e do driver NVIDIA atualizado no Windows. Com o Docker Desktop (backend WSL2), isso basta; com o Docker Engine instalado direto numa distribuição do WSL2 (ou no Linux), instale também o NVIDIA Container Toolkit. Sem GPU, use o perfil `cpu`: funciona, só que bem mais devagar.
- **Ollama já instalado no Windows:** para usar o Ollama do próprio Windows, que já enxerga a GPU, defina `$env:OLLAMA_URL="http://host.docker.internal:11434"` antes do `docker compose run` e não suba o serviço `ollama`. Não deixe os dois carregando modelos ao mesmo tempo: os 4 GB da RTX 3050 não comportam dois.
- O Whisper (`transcrever.py`) roda na CPU dentro do container.

## Uso

**Vídeo sem legenda nenhuma** — gera o coreano do áudio, traduz e coloca a faixa PT-BR no MKV:

```powershell
python transcrever.py --video entrada\ep01.mkv --idioma ko --dicas "Jisoo, BLACKPINK" --traduzir --modo soft
```

**Vídeo com legenda oficial em inglês** (o caso mais comum) — o inglês dá os tempos, o coreano do Whisper entra como segunda fonte:

```powershell
python transcrever.py --video entrada\ep01.mkv --idioma ko
python traduzir.py --ko saida\ep01.ko.srt --en entrada\ep01.en.srt --video entrada\ep01.mkv --modo soft
```

**Saída** (`saida/`): `ep01.pt-BR.srt`, `ep01.revisada.pt-BR.srt` (a mesma legenda antes do adaptador, para comparar), `ep01.relatorio.md` (alertas, falas encurtadas, o que ainda estoura) e o vídeo com a legenda.

| Opção | Efeito |
|---|---|
| `--modo soft` | legenda como faixa no MKV (instantâneo, sem perda) |
| `--modo hard` | legenda gravada na imagem (MP4, encoder NVENC com fallback para CPU) |
| `--refazer a\|b\|revisao\|adaptacao\|tudo` | descarta o progresso salvo de uma etapa |
| `--contexto "..."` | conta ao adaptador do que é o vídeo e quem fala (ex.: `"live de jogos da Jisoo; quem fala é mulher"`) |
| `--sem-adaptador` | pula a naturalização |
| `--glossario arquivo.yaml` | glossário específico de uma série |

**Conferir no vídeo:** `python revisar.py` abre a sala de revisão no navegador, já com o vídeo e a tradução do episódio mais recente, a fala embaixo e o texto de tela no topo, e recarrega sozinha quando uma tradução nova fica pronta (detalhes no [passo a passo](PASSO_A_PASSO.md#6-conferir-no-vídeo)).

Para baixar vídeo e legendas, use o [yt-dlp](https://github.com/yt-dlp/yt-dlp) — e só conteúdo que você tem direito de baixar.

## Decisões de engenharia

Resumo abaixo; o raciocínio completo está em [`DECISOES.md`](DECISOES.md).

| Decisão | Por quê |
|---|---|
| Tradutores locais (`qwen3:4b`) + revisor via API | Tradução é o grosso dos tokens (2× o episódio); revisar exige mais inteligência, mas é uma passada só. Local onde é volumoso, API onde é crítico. |
| Modelos rodam **um de cada vez** | 4 GB de VRAM não comportam dois modelos carregados. |
| Áudio extraído pelo ffmpeg, não pelo leitor do faster-whisper | Versões novas do PyAV quebraram a compatibilidade (`metadata_errors`); o ffmpeg já é dependência e não muda de API. |
| Alinhamento por palavra, não por legenda | Whisper e legenda oficial cortam as falas em lugares diferentes; casar legenda com legenda deixava metade das falas inglesas sem o coreano correspondente (208 → 123 falas vazias no teste, quase todas texto de tela). |
| Controle de ritmo por tokens/minuto | A camada gratuita da Groq limita 8 mil tokens/min; em vez de errar e esperar, o cliente estima o tamanho do pedido, acompanha uma janela de 60 s e os cabeçalhos da API, e divide lotes que nunca caberiam. |
| Reserva automática entre provedores | Cotas gratuitas acabam no meio do episódio; o progresso é salvo por lote e o revisor continua em outro provedor. |
| Schema validado pela API em todos os provedores | Sem isso, o modelo às vezes devolve JSON fora do formato e o pedido é repetido, gastando tempo e cota. Onde a API não aceita, o cliente recua sozinho para um formato mais simples. |
| Raciocínio "low" igual para todos | Modelos que "pensam" cobram esse pensamento como saída; deixar um no padrão e outro no mínimo distorceria custo e tempo da comparação. |
| Texto de tela e fala em camadas separadas | A legenda oficial junta as duas na mesma linha, mas o Whisper só ouve a fala. Misturadas, o revisor perdia o texto de tela ao escolher a tradução do coreano e o encurtador o cortava para caber no limite (34 de 95 sumiram na primeira rodada). Separadas, cada camada segue o próprio fluxo, e o texto de tela vai para o topo com `{\an8}`, padrão dos streamings. |
| Adaptador separado do revisor, com a cena inteira | O revisor acerta o sentido fala por fala, mas a legenda saía literal: frases partidas sem continuidade, decalques do inglês, *to be* ao pé da letra. Naturalizar pede contexto longo, então virou uma etapa própria no Gemini (blocos de ~120 falas + resumo do episódio, cerca de 4 requisições por vídeo), que só devolve o que mudou e passa por travas no código. |
| Revisão econômica (triagem + saída mínima) | Num modelo local, o que custa tempo é o texto gerado: o revisor reescrevia a legenda inteira mesmo quando só escolhia A ou B (~50 tokens por fala; quase 1 h num vídeo de 15 min com o `qwen3:8b`). Agora ele devolve só a escolha, e as falas em que A e B já concordam nem vão ao modelo. A triagem é determinística, então é igual para todos os revisores. |
| Contexto de 4096 no Ollama | Com 4 GB de VRAM, o contexto (KV cache) disputa espaço com o modelo; um contexto menor deixa mais camadas na GPU. A comparação registra quanto do modelo ficou na placa. |
| Avaliação humana cega | Métricas automáticas não medem naturalidade; notas sem saber qual modelo produziu cada versão evitam viés. |

## Estrutura

```
traduzir.py              pipeline de tradução (alinhamento → tradutores → revisor → checagem → vídeo)
transcrever.py           legenda a partir do áudio (Whisper)
comparar_revisores.py    benchmark de revisores: custo, tempo, qualidade, avaliação cega
adaptar.py               roda só o adaptador sobre uma revisão que já existe
revisar.py               sala de revisão local: vídeo + legendas no navegador, recarrega sozinha
revisao/index.html       a página da sala de revisão
Dockerfile               imagem com Python, ffmpeg, Deno e yt-dlp
docker-compose.yml       legendador + Ollama (CPU ou GPU), pastas de dados como volumes
config.yaml              modelos, limites, provedores e preços
glossario.yaml           regras de adaptação (honoríficos, tom, termos)
nucleo/
  alinhar.py             casa falas KO/EN por tempo (legenda ou palavra)
  agentes.py             prompts e execução em lotes com retomada
  adaptador.py           naturalização por cena: resumo, blocos, travas de segurança
  llm.py                 clientes Ollama, Gemini, OpenAI-compatível; ritmo, uso e reserva
  qa.py                  quebra de linha, velocidade de leitura, sobreposição
  tela.py                separa texto de tela e fala; tradutor e revisor de tela
  saida.py               legenda final (fala embaixo, tela no topo com {\an8})
  transcricao.py         Whisper, limpeza de alucinações, corte por pausa
  video.py               softsub/hardsub com ffmpeg
  simulado.py            modelo falso para testes
tests/                   pytest (roda sem GPU, sem rede e sem chaves)
exemplos/                legendas sintéticas para testes e demonstração
```

## Testes

```powershell
pip install -r requirements-dev.txt
pytest
ruff check .
```

Os testes usam um modelo simulado e legendas sintéticas: rodam em segundos, sem GPU, sem internet e sem chaves. O CI roda lint e testes em Python 3.11–3.13 e constrói a imagem Docker a cada push.

## Limitações conhecidas

- Trechos de música (aberturas, K-pop) e falas sobrepostas ainda pedem revisão manual.
- O coreano do Whisper tem erros de reconhecimento em interjeições curtas; por isso ele é uma das fontes, não a única.
- As camadas gratuitas mudam com frequência; os limites no `config.yaml` refletem novembro de 2026.
- Texto que aparece só na imagem (sem estar na legenda oficial) ainda não é lido, e a legenda em português pode cair em cima da legenda coreana da edição. OCR e posicionamento estão nos [próximos passos](docs/PROGRESSO.md#próximos-passos).

## Uso responsável

Este projeto produz **arquivos de legenda**. Baixe e use apenas conteúdo que você tem direito de usar e não redistribua vídeos de terceiros. Nenhum vídeo ou legenda de terceiros faz parte deste repositório.

## Licença

[MIT](LICENSE) © 2026 Adryele Oliveira
