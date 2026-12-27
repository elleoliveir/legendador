<div align="center">

# 🎬 Legendador

**AI agents that transcribe and translate video subtitles (Korean/English → Brazilian Portuguese) with a double check, while staying in sync with the speech.**

[![CI](https://github.com/elleoliveir/legendador/actions/workflows/ci.yml/badge.svg)](https://github.com/elleoliveir/legendador/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Runs locally](https://img.shields.io/badge/GPU-RTX%203050%204%20GB-76b900)

[Português](README.md) · **English**

</div>

---

## The problem

Brazilian fans of Korean content rely either on poor automatic subtitles (out of sync, literal translations) or on volunteers who take days to translate a single video. Direct machine translation from Korean misses nuance; the official English subtitles sometimes simplify. Neither one is reliable on its own.

## The solution

A pipeline that **translates twice through independent paths** (Korean → Portuguese and English → Portuguese) and puts a **reviewer agent** in charge of comparing both versions against the original, picking, merging or fixing them, and flagging what needs human eyes. All of this **without touching the timing**: timestamps come from a human-made subtitle or from the per-word timing detected by Whisper.

```mermaid
flowchart LR
    V[🎞️ Video] -->|ffmpeg| AU[Audio 16 kHz]
    AU -->|Whisper large-v3-turbo<br/>+ voice activity detection| KO[Korean<br/>with per-word timing]
    EN[Official English<br/>subtitles] --> AL
    KO --> AL{{Alignment<br/>word → line}}
    AL --> TA[Translator A<br/>KO → PT<br/>local qwen3:4b]
    AL --> TB[Translator B<br/>EN → PT<br/>local qwen3:4b]
    TA --> RV[Reviewer<br/>Groq · Gemini · Ollama]
    TB --> RV
    RV --> AD[Adapter<br/>whole scene · Gemini]
    GL[(Glossary)] -.-> TA & TB & RV & AD
    AD --> QA{{Checks<br/>42 chars/line · 17 chars/s}}
    QA -->|out of spec| EC[Shortener]
    EC --> QA
    QA --> SRT[📄 PT-BR .srt]
    QA --> REL[📋 Report<br/>flags for human review]
    SRT -->|ffmpeg| MKV[🎬 MKV / MP4]
```

## Highlights

- **A real double check:** two independent translations plus a reviewer that sees the original. Disagreements become flags in the report instead of silent errors.
- **Word-level sync:** Whisper timestamps every word; voice activity detection drops music and silence (where Whisper tends to hallucinate); subtitles are cut at real pauses.
- **Zero cost, modest hardware:** translators run locally on a laptop with a 4 GB RTX 3050; the reviewer uses free API tiers, with **automatic provider fallback** when a quota runs out.
- **Robust to API limits:** tokens-per-minute pacing (reading the `x-ratelimit-*` headers), automatic splitting of oversized batches, smart waiting on rolling daily limits, and progress saved after every batch — you can stop and resume anytime.
- **Structured, validated output:** every agent answers in schema-constrained JSON; missing IDs are requested again; a corrector that rewrites too much is ignored.
- **On-screen text separated from speech:** titles and editing captions (`[Warm-up game]`, `(Laughing hard)`) come out as their own subtitle at the top of the screen, translated and reviewed separately and never shortened; speech stays at the bottom, with the reading limit applied only to it.
- **Whole-scene adapter:** after the reviewer, an agent reads the episode in large blocks, with a summary of who speaks and the tone, and makes the Portuguese sound natural: it stitches sentences split across subtitles, undoes calques ("Vou ter muita diversão" → "Vou me divertir muito", the "I'll have a lot of fun" pattern), fixes gerunds and participles and gender agreement. It returns only what changed (a 15-minute video ≈ 4 requests), and code-side guards discard any change that drops a glossary name or blows the length limit.
- **Economy review:** a non-AI triage accepts lines where both translations already agree, and the reviewer only writes text when something changes — less time on the local model and less quota on the APIs.
- **Review room:** video and subtitles side by side with the line list, reading warnings and version comparison; it detects the downloaded video and new translations by itself.
- **Professional subtitle standard:** at most 2 lines × 42 characters and 17 characters per second; anything over the limit goes back to a shortening agent.

## Reviewer comparison

The reviewer is the step that weighs most on quality and the only one that depends on an external API. The [`comparar_revisores.py`](comparar_revisores.py) script runs **Groq, Gemini and a local model (Ollama)** on exactly the same inputs and the same prompt, and measures time, tokens, cost and quality (automatic metrics + blind human evaluation).

Each provider uses its own API features on equal footing: structured output with an API-validated schema (native on Gemini and Ollama, strict `json_schema` on Groq, with automatic fallback if a model doesn't support it) and low reasoning effort where the model has it (gpt-oss on Groq, Gemini 3.x).

<!-- RESULTS:START -->
Test episode: `cgpGGA_jyXA` (15 min of video, 316 lines). Same inputs and same prompt for every reviewer (Korean from Whisper, official English subtitles, translations A and B from local `qwen3:4b`). Review mode: `economico`; 25 lines where A and B already agreed were accepted without AI, the same for all.

| Reviewer | Model | Total time | Waiting on limits | Requests | Tokens (input / output) | Actual cost | Cost if paid | Cost per hour of video | Within spec | Flags | Glossary adherence | On-screen text kept | Human score (1–5) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **groq** | `openai/gpt-oss-120b`<br><sub>reasoning low · json schema estrito</sub> | 18 min 14 s | 16 min 05 s | 65 | 67,933 / 46,067 | US$ 0.00 | US$ 0.0378 | US$ 0.1497 | 97% | 0 | 100% | 189/189 | 2.90 (n=30) |
| **gemini** | `gemini-3.8-flash`<br><sub>reasoning low</sub> | 36 min 48 s | 9 min 38 s | 8 | 33,614 / 14,680 | US$ 0.00 | US$ 0.0803 | US$ 0.3177 | 98% | 0 | 100% | 189/189 | 3.67 (n=30) |
| **ollama** | `qwen3:8b`<br><sub>reasoning off · 41% on GPU</sub> | 28 min 49 s | 0 s | 29 | 45,039 / 10,649 | US$ 0.00 | local | local | 93% | 0 | 50% | 189/189 | 3.03 (n=30) |

- **Actual cost:** the APIs ran on their free tiers; Ollama runs on the laptop itself (RTX 3050, 4 GB), with no API cost. **Cost if paid:** measured tokens × price per million tokens (configurable in `config.yaml`, `comparacao` section).
- **Within spec:** lines with at most 2 rows of 42 characters and up to 17 characters per second, after the shortener.
- **Human score:** blind evaluation (options appear shuffled, without the reviewer's name) on a sample that favors lines where the reviewers disagree.
<!-- RESULTS:END -->

**How quality is measured**

| Metric | What it tells you |
|---|---|
| Within spec | % of lines with ≤ 2 lines of 42 characters and ≤ 17 chars/s after the shortener |
| Flags | how many lines the reviewer marked as a genuine meaning doubt |
| Glossary adherence | % of glossary-term occurrences translated as agreed |
| Human score (1–5) | **blind** evaluation: versions appear shuffled, without the reviewer's name, on a sample that favors lines where the reviewers disagree |

## Documentation

The detailed documentation is in Portuguese; English versions are in [`docs/en/`](docs/en/).

| File | Contents |
|---|---|
| [`docs/en/STEP_BY_STEP.md`](docs/en/STEP_BY_STEP.md) | Windows setup from scratch, usage, and the real problems that came up (with fixes) |
| [`docs/en/DECISIONS.md`](docs/en/DECISIONS.md) | every design decision: the problem, the choice, and what was ruled out |
| [`docs/en/PROMPTS.md`](docs/en/PROMPTS.md) | the exact text each agent receives (prompts are in Portuguese, with English translations) |
| [`docs/en/PROGRESS.md`](docs/en/PROGRESS.md) | test log: results so far, problems found, solutions and next steps |

## Installation

Tested on Windows with Python 3.14, an RTX 3050 (4 GB) and 16 GB of RAM.

```powershell
git clone https://github.com/elleoliveir/legendador.git
cd legendador
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"   # Whisper on the GPU (optional)

winget install Ollama.Ollama Gyan.FFmpeg
ollama pull qwen3:4b
```

Copy `.env.exemplo` to `.env` and fill in the keys you'll use (all have a free tier):

| Variable | Where to create it |
|---|---|
| `GROQ_API_KEY` | https://console.groq.com/keys |
| `GEMINI_API_KEY` | https://aistudio.google.com/apikey |
| `OPENROUTER_API_KEY` | https://openrouter.ai/keys (adapter fallback) |

```powershell
python traduzir.py --checar              # checks pipeline models, keys and ffmpeg
python comparar_revisores.py --checar    # checks the reviewers in the comparison
```

## Run with Docker

An alternative to the installation above: the image already includes Python 3.13, ffmpeg, Deno and yt-dlp. The project's `entrada/`, `saida/`, `trabalho/` and `resultados/` folders are mounted as volumes, and the keys come from `.env` through `env_file`, never entering the image.

```powershell
docker compose build
docker compose --profile cpu up -d ollama            # Ollama on the CPU (with a GPU: --profile gpu up -d ollama-gpu)
docker compose exec ollama ollama pull qwen3:4b      # with a GPU: exec ollama-gpu
docker compose run --rm legendador python traduzir.py --checar
docker compose run --rm legendador python traduzir.py --ko saida/EP.ko.srt --en entrada/EP.en.srt
docker compose up legendador                         # review room at http://127.0.0.1:8765
docker compose run --rm legendador python -m pytest -q
```

- **GPU on Windows:** the `gpu` profile needs WSL2 and an up-to-date NVIDIA driver on Windows. With Docker Desktop (WSL2 backend), that's enough; with Docker Engine installed directly in a WSL2 distribution (or on Linux), also install the NVIDIA Container Toolkit. Without a GPU, use the `cpu` profile: it works, just much more slowly.
- **Ollama already installed on Windows:** to use the Windows Ollama, which already sees the GPU, set `$env:OLLAMA_URL="http://host.docker.internal:11434"` before `docker compose run` and don't start the `ollama` service. Don't let both load models at the same time: the RTX 3050's 4 GB can't hold two.
- Whisper (`transcrever.py`) runs on the CPU inside the container.

## Usage

Commands and options are in Portuguese, matching the code.

**Video with no subtitles at all** — generates Korean from the audio, translates it, and adds a PT-BR track to the MKV:

```powershell
python transcrever.py --video entrada\ep01.mkv --idioma ko --dicas "Jisoo, BLACKPINK" --traduzir --modo soft
```

**Video with official English subtitles** (the most common case) — English provides the timing, and Whisper's Korean comes in as the second source:

```powershell
python transcrever.py --video entrada\ep01.mkv --idioma ko
python traduzir.py --ko saida\ep01.ko.srt --en entrada\ep01.en.srt --video entrada\ep01.mkv --modo soft
```

**Output** (`saida/`): `ep01.pt-BR.srt`, `ep01.revisada.pt-BR.srt` (the same subtitle before the adapter, for comparison), `ep01.relatorio.md` (flags, shortened lines, anything still over the limit) and the subtitled video.

| Option | Effect |
|---|---|
| `--modo soft` | subtitle as a track in the MKV (instant, lossless) |
| `--modo hard` | subtitle burned into the image (MP4, NVENC encoder with CPU fallback) |
| `--refazer a\|b\|revisao\|adaptacao\|tudo` | discards the saved progress of a step |
| `--contexto "..."` | tells the adapter what the video is and who speaks (e.g. `"Jisoo's gaming live; the speaker is a woman"`) |
| `--sem-adaptador` | skips the naturalization step |
| `--glossario file.yaml` | series-specific glossary |

**Check it on the video:** `python revisar.py` opens the review room in the browser, already loaded with the most recent episode's video and translation, speech at the bottom and on-screen text at the top, and it reloads by itself when a new translation is ready (details in the [step by step](docs/en/STEP_BY_STEP.md#6-check-it-on-the-video)).

To download videos and subtitles, use [yt-dlp](https://github.com/yt-dlp/yt-dlp) — and only content you have the right to download.

## Engineering decisions

Summary below; the full reasoning is in [`docs/en/DECISIONS.md`](docs/en/DECISIONS.md).

| Decision | Why |
|---|---|
| Local translators (`qwen3:4b`) + API reviewer | Translation is the bulk of the tokens (2× the episode); reviewing needs more intelligence but is a single pass. Local where it's heavy, API where it's critical. |
| Models run **one at a time** | 4 GB of VRAM can't hold two loaded models. |
| Audio extracted with ffmpeg, not faster-whisper's reader | Newer PyAV releases broke compatibility (`metadata_errors`); ffmpeg is already a dependency and its interface is stable. |
| Word-level alignment, not subtitle-to-subtitle | Whisper and the official subtitles split lines in different places; matching subtitle to subtitle left half of the English lines without their Korean counterpart (208 → 123 empty lines in the test, almost all on-screen text). |
| Tokens-per-minute pacing | Groq's free tier allows 8k tokens/min; instead of failing and waiting, the client estimates request size, tracks a 60 s window and the API headers, and splits batches that would never fit. |
| Automatic fallback between providers | Free quotas run out mid-episode; progress is saved per batch and the reviewer continues on another provider. |
| API-validated schema on every provider | Without it, models sometimes return malformed JSON and the request is repeated, wasting time and quota. Where the API refuses, the client falls back to a simpler format on its own. |
| Same "low" reasoning for everyone | Reasoning models bill their thinking as output; leaving one at default and another at minimum would skew the cost and time comparison. |
| On-screen text and speech as separate layers | The official subtitles put both on the same line, but Whisper only hears speech. Mixed, the reviewer lost the on-screen text when picking the Korean-based translation and the shortener cut it to fit the limit (34 of 95 disappeared in the first run). Separated, each layer follows its own flow, and on-screen text goes to the top with `{\an8}`, the streaming-service convention. |
| Adapter separate from the reviewer, with the whole scene | The reviewer gets the meaning right line by line, but the subtitles came out literal: split sentences with no continuity, English calques, *to be* word for word. Naturalizing needs long context, so it became its own step on Gemini (blocks of ~120 lines + an episode summary, about 4 requests per video) that returns only what changed and goes through code-side guards. |
| Economy review (triage + minimal output) | On a local model, generated text is what costs time: the reviewer rewrote the whole subtitle even when it just picked A or B (~50 tokens per line; almost 1 h for a 15-minute video with `qwen3:8b`). Now it returns only the choice, and lines where A and B already agree never reach the model. The triage is deterministic, so it's the same for every reviewer. |
| 4096 context on Ollama | With 4 GB of VRAM, the context (KV cache) competes with the model for space; a smaller context leaves more layers on the GPU. The comparison records how much of the model stayed on the card. |
| Blind human evaluation | Automatic metrics don't measure naturalness; scoring without knowing which model produced each version avoids bias. |

## Structure

```
traduzir.py              translation pipeline (alignment → translators → reviewer → checks → video)
transcrever.py           subtitles from audio (Whisper)
comparar_revisores.py    reviewer benchmark: cost, time, quality, blind evaluation
adaptar.py               runs only the adapter on an existing review
revisar.py               local review room: video + subtitles in the browser, reloads by itself
revisao/index.html       the review room page
Dockerfile               image with Python, ffmpeg, Deno and yt-dlp
docker-compose.yml       legendador + Ollama (CPU or GPU), data folders as volumes
config.yaml              models, limits, providers and prices
glossario.yaml           adaptation rules (honorifics, tone, terms)
nucleo/
  alinhar.py             matches KO/EN lines by time (subtitle or word)
  agentes.py             prompts and batched execution with resume
  adaptador.py           scene-level naturalization: summary, blocks, safety guards
  llm.py                 Ollama, Gemini and OpenAI-compatible clients; pacing, usage and fallback
  qa.py                  line breaking, reading speed, overlaps
  tela.py                splits on-screen text from speech; on-screen translator and reviewer
  saida.py               final subtitles (speech at the bottom, on-screen text at the top with {\an8})
  transcricao.py         Whisper, hallucination cleanup, pause-based cutting
  video.py               softsub/hardsub with ffmpeg
  simulado.py            fake model for tests
tests/                   pytest (runs without GPU, network or keys)
exemplos/                synthetic subtitles for tests and demos
```

## Tests

```powershell
pip install -r requirements-dev.txt
pytest
ruff check .
```

Tests use a simulated model and synthetic subtitles: they run in seconds, with no GPU, internet or keys. CI runs lint and tests on Python 3.11–3.13 and builds the Docker image on every push.

## Known limitations

- Music segments (openings, K-pop) and overlapping speech still need manual review.
- Whisper's Korean has recognition errors on short interjections; that's why it is one of the sources, not the only one.
- Free tiers change often; the limits in `config.yaml` reflect November 2026.
- Text that appears only in the frame (not in the official subtitles) isn't read yet, and the Portuguese subtitle can land on top of the editors' Korean caption. OCR and placement are in the [next steps](docs/en/PROGRESS.md#next-steps).

## Responsible use

This project produces **subtitle files**. Only download and use content you have the right to use, and don't redistribute third-party videos. No third-party video or subtitle is part of this repository.

## License

[MIT](LICENSE) © 2026 Adryele Oliveira
