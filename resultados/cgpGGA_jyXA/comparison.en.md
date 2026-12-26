# Reviewer comparison — cgpGGA_jyXA

Test episode: `cgpGGA_jyXA` (15 min of video, 316 lines). Same inputs and same prompt for every reviewer (Korean from Whisper, official English subtitles, translations A and B from local `qwen3:4b`). Review mode: `economico`; 25 lines where A and B already agreed were accepted without AI, the same for all.

| Reviewer | Model | Total time | Waiting on limits | Requests | Tokens (input / output) | Actual cost | Cost if paid | Cost per hour of video | Within spec | Flags | Glossary adherence | On-screen text kept | Human score (1–5) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **groq** | `openai/gpt-oss-120b`<br><sub>reasoning low · json schema estrito</sub> | 18 min 14 s | 16 min 05 s | 65 | 67,933 / 46,067 | US$ 0.00 | US$ 0.0378 | US$ 0.1497 | 97% | 0 | 100% | 189/189 | 2.90 (n=30) |
| **gemini** | `gemini-3.8-flash`<br><sub>reasoning low</sub> | 36 min 48 s | 9 min 38 s | 8 | 33,614 / 14,680 | US$ 0.00 | US$ 0.0803 | US$ 0.3177 | 98% | 0 | 100% | 189/189 | 3.67 (n=30) |
| **ollama** | `qwen3:8b`<br><sub>reasoning off · 41% on GPU</sub> | 28 min 49 s | 0 s | 29 | 45,039 / 10,649 | US$ 0.00 | local | local | 93% | 0 | 50% | 189/189 | 3.03 (n=30) |

- **Actual cost:** the APIs ran on their free tiers; Ollama runs on the laptop itself (RTX 3050, 4 GB), with no API cost. **Cost if paid:** measured tokens × price per million tokens (configurable in `config.yaml`, `comparacao` section).
- **Within spec:** lines with at most 2 rows of 42 characters and up to 17 characters per second, after the shortener.
- **Human score:** blind evaluation (options appear shuffled, without the reviewer's name) on a sample that favors lines where the reviewers disagree.
