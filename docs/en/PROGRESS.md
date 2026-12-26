# Progress log

[Português](../PROGRESSO.md) · **English**

A record of what was tested on the test episode (`cgpGGA_jyXA`, 15 min, 316 lines of speech and 189 on-screen texts), the problems that came up, how they were solved, and what comes next. The design decisions that came out of this are explained in [`DECISIONS.md`](DECISIONS.md).

## Where we are (Dec 26, 2026)

The full pipeline works end to end: Whisper transcription, word-level alignment, two local translations, reviewer, **adapter** (new), checks, shortener, and subtitles with on-screen text at the top. The review room (`revisar.py`) shows video and subtitles side by side and compares versions.

### Reviewer comparison (final)

Same inputs, same prompt, economy mode, with the duplicated on-screen text fix in place (problem 9 below). The full table, with tokens and costs, is in the [README](../../README.en.md#reviewer-comparison).

| Reviewer | Total time | Requests | Within spec | Flags | Glossary | On-screen text | Human score (1–5) |
|---|---|---|---|---|---|---|---|
| Groq `gpt-oss-120b` | 18 min 14 s (16 min 05 s waiting on limits) | 65 | 97% | 0 | 100% | 189/189 | 2.90 |
| Gemini `3.8-flash` | 36 min 48 s (9 min 38 s waiting on limits) | 8 | 98% | 0 | 100% | 189/189 | 3.67 |
| Ollama `qwen3:8b` (local, 41% on GPU) | 28 min 49 s | 29 | 93% | 0 | 50% | 189/189 | 3.03 |
| Mistral | — | — | — | — | — | — | dropped (the API started requiring the Experiment plan) |

> Human score: blind evaluation of 30 lines (shuffled options, without the reviewer's name), picked from those where the reviewers disagree most.

### Adapter (first test)

Run on Groq's review, with the context "Jisoo's gaming live; the speaker is a woman":

- 208 of 316 lines rewritten, 8 changes discarded by the guards (all for exceeding the character limit);
- 8 Gemini requests (summary + 4 blocks + shortener) and 36,679 / 7,604 tokens: cents, if it were paid;
- 96% within spec after the shortener.

| Before (reviewer) | After (adapter) | Pattern fixed |
|---|---|---|
| Vou ter muita diversão jogando | Vou me divertir bastante jogando. | "have fun" calque |
| Sinto que sou alguém que transmite jogos | Tô me sentindo uma streamer de verdade agora! | literal, stiff |
| Isso reduz a lista... | A lista diminuiu! | "that narrows it down" |
| Você já esteve em um grupo? | Já fez parte de um grupo? | *to be* word for word |
| Uau! Que arrepio | Nossa, fiquei arrepiada! | interjection, feminine agreement |

The adapter also used the episode context to change "jogo de tiro" (shooting game) into "jogo da SUE" (the ramyeon and dress-up minigames). It's probably the fix of a recognition error ("슈 게임", *Sue game*, read as "슈팅", *shooting*), but it still has to be checked against the video.

## Problems found and solutions

| # | Problem | Cause | Solution |
|---|---|---|---|
| 1 | Gemini's quota ran out in the middle of the first episode | 20 requests per day per model, and each reviewer batch was one request | Rotation between Gemini models, automatic fallback to another provider, and Gemini moved to the adapter, which needs few calls |
| 2 | Mistral refused the large model (403), then everything (402) | Large isn't on the free plan; later the API started requiring an active Experiment plan | Mistral dropped; Groq became the primary reviewer |
| 3 | Ollama took 84 min to review one episode | The NVIDIA driver lent system RAM to the GPU (shared memory), which is much slower | Smaller `num_ctx`, `keep_alive`, a `num_gpu` option and the driver setting documented; economy review (non-AI triage + the model writes only what changes). Now: 47 min |
| 4 | The shortener erased on-screen text (34 of 95 disappeared) | Speech and on-screen text were in the same subtitle | Separate layers: on-screen text has its own translator and reviewer, is never shortened, and goes to the top with `{\an8}` |
| 5 | The video showed no picture in the review room | MKV with AV1/VP9, which the browser can't play | Notice with the ffmpeg command, a convert-to-MP4 button, and yt-dlp downloading H.264 |
| 6 | VS Code "frozen" for over 1 h | The Gemini library retried silently, honoring a "retry in hours", with no timeout | 3-minute timeout, no library retries; our code decides whether to wait or switch, and says so in the terminal |
| 7 | A Gemini 504 crashed the script | 504 wasn't on the transient-error list, and two overloaded models could ping-pong forever | 500/502/504/timeouts count as instability: wait, try each model once, then fall back (OpenRouter) |
| 8 | Correct but overly literal subtitles | Translators see few lines, the reviewer picks between A and B, the triage accepts literal versions, and Groq sees 25 lines at a time | Whole-scene adapter ([decision 15](DECISIONS.md#15-whole-scene-adapter)); the shortener now keeps the colloquial register |
| 9 | On-screen text appearing twice (top and bottom) | Old translations, from before the on-screen/speech split, had no source record: `None == None` let them through and on-screen text became speech | A translation for a line with no speech is discarded, and the output only puts speech on lines that have Korean or English |
| 10 | The table mixed old measurements and the blind evaluation came out too early | Measurements with different inputs went into the same table | Only measurements with the current input signature count; the blind evaluation waits for every reviewer |

## Next steps

**Monday (Nov 30)**

1. **Prompts:** glossary rules (JISOO, feminine agreement, beret, idol, debut, singular "they") and stronger reviewer flag criteria.
2. **Adapter and shortener:** shorten only when necessary and without losing meaning, using it mainly to convey the way of speaking (formal, informal, relaxed). Handle the duplication between `()`/`[]` text and speech, which often repeats what the person says.
3. **Stray Whisper fragments:** Korean words that fall outside any English line become one-word subtitles ("Eu", "Meu"). Attach them to the neighboring line or drop them when they're only a fragment.
4. ~~**Finish the comparison** with the fixed inputs: Groq, Gemini and Ollama again, a check in `revisar.py`, blind evaluation and the README table.~~ **Done (Dec 26, 2026); still to check in `revisar.py`.**

**Later**

5. **An interface** to run the program: paste a link or upload an MP4 and choose the output (`.srt` or subtitled MP4).
6. **OCR / computer vision for on-screen text:** find where the editors' Korean caption is in the frame, read it, blur or cover it and write the translation in the same place (it may run slightly larger), without colliding with the speech subtitle.
7. **Place each on-screen text exactly where it belongs**, including what isn't translated today (for example, Akinator's speech bubbles).
8. **A local-only model comparison** (`qwen3:4b` as reviewer).
9. **Videos without a subtitle file:**
   - with English subtitles burned into the picture: read the English via OCR, with the times it appears and disappears, and use it as source B (same groundwork as item 6);
   - with no subtitles at all: this already works with Whisper alone (`transcrever.py --traduzir`), but with a single source and no double check. Evaluate a second source (for example, the transcript translated directly by Whisper or by another model) and test on a real video.

**Quality goal:** reach the level of fansubs that adapt both speech and on-screen text, such as checkmatesubs (BLACKPINK).
