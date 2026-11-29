# Design decisions

[Português](../../DECISOES.md) · **English**

A record of the choices that shaped Legendador: the problem each one solves and what was ruled out. Roughly in the order they came up.

---

## 1. Two independent translations + a reviewer, instead of one direct translation

**Problem.** Direct machine translation from Korean misses nuance and honorifics; the official English subtitles sometimes simplify or adapt. Either one alone fails silently.

**Decision.** Translate through both paths (KO → PT and EN → PT) and have a third agent compare both versions against the original. When they disagree and the reviewer isn't sure, the line goes into the report with a `flag`.

**Cost.** Twice the translation tokens. Acceptable because translation runs locally.

## 2. Local translation, cloud review

**Problem.** A frontier API for everything would exhaust any free tier; a local model for everything would review poorly.

**Decision.** Translators on Ollama (`qwen3:4b`, fits entirely in the RTX 3050's 4 GB) and the reviewer via API. Translation accounts for most of the tokens (two passes per episode); review is a single pass and is where model quality matters most.

**Ruled out.** `qwen3:8b` as translator: better, but it doesn't fit in VRAM and runs 3–5× slower. It remains an option in `config.yaml`.

## 3. One model loaded at a time

4 GB of VRAM can't hold two models. The pipeline runs Translator A over the whole episode, then B, then the reviewer. Slower than parallel, but it works on the available hardware.

## 4. Timing never goes through the model

Agents receive and return only text, identified by `id`. Timestamps come from a human subtitle or from Whisper's words; line breaks, reading speed and overlaps are computed in code. No model can desync the subtitles.

## 5. Whisper with per-word timing and voice activity detection

**Problem.** YouTube's automatic captions time whole blocks and run through music and silence, where Whisper also tends to invent sentences ("시청해주셔서 감사합니다", "thanks for watching").

**Decision.** `faster-whisper` with `word_timestamps`, voice activity detection (Silero VAD) before transcription, `condition_on_previous_text=False` against repetition loops, a filter for known hallucinated phrases, and a fix for the "stretched word" (the first word after a silence, which Whisper makes start too early). Subtitles are cut at real pauses, punctuation and by length/duration.

**Result in the test.** 15 minutes of audio transcribed in 58 seconds on the GPU.

## 6. Audio extracted with ffmpeg

faster-whisper's built-in reader uses PyAV, and newer PyAV releases (shipped with Python 3.14) removed a parameter it relies on (`metadata_errors`). Instead of pinning an old version, audio is extracted with ffmpeg (mono, 16 kHz, straight into memory). ffmpeg was already a dependency for muxing subtitles into video and has a stable interface.

## 7. Word-level alignment, not subtitle-to-subtitle

**Problem.** Whisper and the official subtitles split lines in different places (227 Whisper lines vs. 417 official ones in the test video). Matching subtitle to subtitle assigned each Korean line to a single English line, and 208 of the 417 ended up without Korean.

**Decision.** When Korean comes from Whisper and timing comes from the English subtitles, each Korean **word** goes to the English line it falls in (by the word's midpoint, with 1 s tolerance).

**Result.** Lines without Korean: 208 → 123, and nearly all of the remaining ones are on-screen text (`[Akinator]`), which has no speech anyway.

## 8. API-validated structured output

Without a schema, models sometimes return malformed JSON and the batch is repeated, wasting time and quota. Each provider uses the strongest mechanism it offers: native schema (Gemini, Ollama) or strict `json_schema` (Groq, OpenRouter). If a model refuses strict mode, the client falls back on its own to plain `json_schema` and then to `json_object`. Even so, the code checks the returned `id`s and asks again for anything missing.

## 9. Respect limits instead of crashing into them

Free tiers limit different things: Gemini, requests per day (20 per model in the test); Groq, tokens per minute (8k) and per day (200k); OpenRouter, 20 requests per minute and 50 per day on free models.

- **Groq:** the client estimates each request's size, tracks a 60 s window and the `x-ratelimit-remaining-tokens` / `x-ratelimit-reset-tokens` headers, and waits before going over. Requests that would never fit raise `LoteGrandeDemais` before being sent, and the batch is split.
- **Rolling daily limit:** if the API says "try again in 1m30s", it's worth waiting; if the wait is long, the quota is exhausted.
- **Gemini:** each model has its own daily quota; the client goes through a list of backup models.
- **Across providers:** `ComReserva` switches provider when the primary's quota runs out.
- **Progress saved per batch:** any interruption resumes where it stopped.

## 10. Groq as the primary reviewer

Gemini's free quota (20 requests per day per model) ran out in the middle of the first test episode, back when every reviewer batch was one request. The first switch was to Mistral, but its large model isn't available on the free plan, and later the API started requiring an active Experiment plan (error 402), which may also use the submitted data for training. Groq (`gpt-oss-120b`) reviewed the whole episode on the free tier, with 98% of the lines within spec, and became the primary reviewer; Gemini stayed as the automatic fallback and moved to where its long context pays off most: the adapter (decision 15).

## 11. A fair comparison between reviewers

To compare Groq, Gemini and Ollama:

- **Same inputs and same prompt.** All of them review the same A and B translations, saved beforehand; changing the prompt per model would make the difference come from the prompt.
- **Same configuration level.** "Low" reasoning where the model has it (Groq gpt-oss, Gemini 3.x) and off on local `qwen3`; structured output on all. One model thinking at maximum and another at minimum would skew cost and time.
- **No fallback during measurement.** Each column is a single provider.
- **Measured cost, not guessed.** Real tokens from each response × published price; actual cost is zero (free tier or local), and the table also shows what it would cost on a paid plan.
- **Blind human evaluation.** Versions appear shuffled, without the reviewer's name, on a sample that favors lines where reviewers disagree — where the score actually says something.

## 12. Economy review

**Problem.** In the first test, the local reviewer (`qwen3:8b`, which doesn't fit entirely in 4 GB and partly runs in RAM) took almost 1 hour for a 15-minute video. The bottleneck was generated text: for every line the reviewer rewrote the whole subtitle plus choice, flag and note (~50 tokens), even when it only picked A or B. On a local model, output tokens are generated one at a time.

**Decision.**
- **Non-AI triage:** lines where A and B are 90% or more similar, and where glossary terms are translated as agreed, are accepted directly.
- **Minimal output:** for an unchanged "A" or "B" the reviewer returns an empty `texto` and the code recovers the chosen version; only "fusao" and "nova" carry text.
- **More of the model on the GPU:** 4096 context on Ollama, `keep_alive` between batches and, on the server, `OLLAMA_FLASH_ATTENTION=1` and `OLLAMA_KV_CACHE_TYPE=q8_0`. The comparison measures how much of the model stayed in VRAM.

**Why not RAG.** Retrieving context increases the input text, which makes each request slower. RAG makes sense for quality (a translation memory across episodes), not for speed.

**Comparison fairness.** The triage is deterministic and the review mode applies to every reviewer; changing the mode invalidates previous measurements (the input signature includes the mode).

**Ruled out for now.** Swapping the local reviewer for `qwen3:4b`, which fits entirely on the GPU: left for a comparison among local models only.

## 13. On-screen text and speech as separate layers

**Problem.** Official subtitles of Korean shows put the text the editors place on the image and the speech on the same line: "[Warm-up game] This is a game I've never seen before". Whisper only hears speech, so translation A (from Korean) never had the on-screen text. In the first Ollama run, 34 of the 95 lines with on-screen text lost it: the reviewer picked A, or the shortener cut the on-screen text to fit the reading limit, sometimes changing the meaning.

**Decision.**
- **Split during alignment:** everything inside `[...]` or `(...)` becomes the on-screen layer (including brackets opened on one line and closed on the next); the rest is speech.
- **Speech:** follows the normal flow (two translations, triage, reviewer, shortener), now without on-screen text interfering with the A/B comparison and the character limit.
- **On-screen text:** translated only from the subtitle it came from (there's no spoken version to compare against) and checked by its own reviewer, in the same economy mode; never shortened.
- **Output:** on-screen text becomes its own subtitle at the top of the screen (`{\an8}`), with the same timing as the speech, as streaming services do for text shown in the image. `pysubs2` strips that tag, so the SRT is written by our own function. `tela.posicao: junto` keeps it in the same subtitle for those who prefer.

**Cache that tracks the source.** Splitting the layers changes the source text of many lines. Translations now store the text that produced them; if the source changes, the translation is redone and that line's review is discarded. Without this, the old translation (with on-screen text) would stay cached.

**Result on the test video.** 188 of the 417 lines have on-screen text (144 are on-screen text only); the remaining speech gets the Korean fitted word by word.

**Next step.** Videos without official subtitles have no on-screen text at all, because Whisper doesn't see the image. Reading text from the image (OCR on video frames, or a vision model) is a separate project.

## 14. No third-party content in the repository

Videos, official subtitles, translations of the test episode and the evaluation spreadsheet stay out of Git (`.gitignore`). The repository publishes code, metrics and the comparison table. Tests use synthetic subtitles written for the project.

## 15. Whole-scene adapter

Watching the first reviewed subtitles, the meaning was right but the Portuguese sounded translated: sentences split across two subtitles with no continuity ("Eu jogava jogos de tiro e me" / "divertia muito..."), stray fragments ("Meu", "Eu"), English calques ("Vou ter muita diversão jogando", from *I'll have a lot of fun*), *to be* translated word for word, and infinitives where Portuguese uses a gerund or a participle.

The cause was the design, not just the model: the translators see only a few neighboring lines, the reviewer's job is to pick between A and B (in economy mode most lines become "keep B"), the triage accepts without AI the lines where A and B agree — often precisely on the literal version — and Groq sees only 25 lines at a time because of its tokens-per-minute limit.

So a dedicated step was added after the reviewer:

- **Long context.** The adapter reads blocks of ~120 lines, with 8 neighbors on each side as context, plus a one-call summary of the episode (who speaks, their gender, tone, recurring terms). That's why it uses Gemini: with a 1M-token context, a 15-minute video takes about 4 requests, well within 20 per day. The fallback is a pinned free OpenRouter model (no automatic routing, which would mix styles within one episode).
- **Only what changes.** The model returns only the subtitles it rewrote; the rest costs no output tokens.
- **Code-side guards.** Every change is checked: an id outside the block, empty text or the letter "A"/"B" in place of the text, a glossary name that disappeared (unless it moved to the neighboring subtitle) and a subtitle far over the limit are discarded, and the line stays as the reviewer left it.
- **Timing stays fixed.** The adapter may move words from one subtitle to its neighbor, but every `id` keeps existing; it never merges or deletes subtitles.
- **Comparable.** The previous version is kept (`texto_antes_de_adaptar` and `saida/<ep>.revisada.pt-BR.srt`), and `adaptar.py` runs the adapter on the comparison's reviews without paying again for translators and reviewer; in `revisar.py`, both versions show side by side.
