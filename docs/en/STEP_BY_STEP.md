# Step by step (Windows)

[Português](../../PASSO_A_PASSO.md) · **English**

From zero to the first translated subtitle, including the problems that actually came up during the first install and how to fix each one.

Tested on a laptop with an RTX 3050 (4 GB of VRAM), 16 GB of RAM, Windows and Python 3.14. Commands, options and folder names are in Portuguese, matching the code (`entrada` = input, `saida` = output, `trabalho` = work files, `resultados` = results).

---

## 1. Software

```powershell
winget install Python.Python.3.12      # or use the Python you already have (3.10 to 3.14)
winget install Git.Git
winget install Ollama.Ollama
winget install Gyan.FFmpeg
winget install yt-dlp.yt-dlp
winget install DenoLand.Deno           # yt-dlp needs it to download from YouTube
```

**Close and reopen the terminal (or all of VS Code) after installing.** Windows only sees newly installed programs in terminals opened after the installation. If you get "is not recognized as an internal or external command", that's why.

## 2. Project and environment

```powershell
git clone https://github.com/elleoliveir/legendador.git
cd legendador
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
ollama pull qwen3:4b
```

- After `activate`, the terminal shows `(.venv)` at the start of the line. Every command below assumes that.
- If `activate` fails with "running scripts is disabled" (PowerShell): `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
- The `nvidia-...` line lets Whisper use the GPU. Without it, it works on the CPU, just much slower.
- **Create `.venv` in the project folder** (the one with `traduzir.py`). A virtual environment can't be moved afterwards.
- In VS Code: `Ctrl+Shift+P` → **Python: Select Interpreter** → pick `.venv`. If nothing shows up, the folder is in **Restricted Mode**: click the notice and choose **Trust**.

## 3. Keys

Copy `.env.exemplo` to `.env` (in the same folder as `traduzir.py`) and fill in:

```
GROQ_API_KEY=...
GEMINI_API_KEY=...
OPENROUTER_API_KEY=...
```

No quotes, no spaces. `.env` never goes to GitHub.

Check:

```powershell
python traduzir.py --checar
python comparar_revisores.py --checar
```

## 4. Download a video

```powershell
yt-dlp --no-playlist --list-subs "URL"
```

Look at the **Available subtitles** section (human-made subtitles). "Automatic captions" is YouTube's automatic transcription.

```powershell
yt-dlp --no-playlist -f "bv*[vcodec^=avc1][height<=1080]+ba[ext=m4a]/b[ext=mp4]/bv*+ba" --merge-output-format mp4 --write-subs --sub-langs "ko,en" --convert-subs srt -o "entrada/%(id)s.%(ext)s" "URL"
```

- The format asks for H.264 video in MP4, which opens in any browser (including the review room). The MKV with AV1/VP9 that yt-dlp picks by default often plays sound only.
- A link with `&list=` downloads the whole playlist; `--no-playlist` prevents that.
- Only download what you have the right to download.

## 5. Subtitle it

**English subtitles available, no Korean ones** (the case of the test video):

```powershell
python transcrever.py --video entrada\ID.mkv --idioma ko --dicas "Jisoo, BLACKPINK"
python traduzir.py --ko saida\ID.ko.srt --en entrada\ID.en.srt --video entrada\ID.mkv --modo soft
```

With `legenda_base: en` in `config.yaml`, timing comes from the official subtitles, and Whisper's Korean is distributed word by word across the English lines.

**No subtitles at all:**

```powershell
python transcrever.py --video entrada\ID.mkv --idioma ko --traduzir --modo soft
```

**Both subtitles available:**

```powershell
python traduzir.py --ko entrada\ID.ko.srt --en entrada\ID.en.srt --video entrada\ID.mkv --modo soft
```

On-screen text from the official subtitles (`[...]`, `(...)`) comes out as its own subtitle at the top of the screen; speech stays at the bottom. To keep everything in the same subtitle, set `tela: posicao: junto` in `config.yaml`.

After the reviewer, the **adapter** reads the whole scene and makes the Portuguese sound spoken (continuity between subtitles, gerunds, no English calques). Telling it what the video is about improves gender agreement and tone:

```powershell
python traduzir.py --ko saida\ID.ko.srt --en entrada\ID.en.srt --contexto "Jisoo's gaming live; the speaker is a woman"
```

To test only the adapter on an existing review (without paying again for translators and reviewer), for example Groq's in the comparison:

```powershell
python adaptar.py --nome ID --de groq --contexto "Jisoo's gaming live; the speaker is a woman"
```

If Gemini's quota runs out, it switches to the OpenRouter fallback on its own. To see which free models your key can use: `python traduzir.py --listar-gratis`.

The result goes to `saida\`. Start with `ID.relatorio.md`: it lists the lines where the reviewer had doubts, with the Korean, the English and both translations side by side.

## 6. Check it on the video

```powershell
python revisar.py
```

Opens the **review room** in the browser (at `http://127.0.0.1:8765`, on your computer only), already loaded with the video from `entrada\` and the translation from `saida\` of the most recent episode. Speech shows at the bottom and on-screen text at the top; beside it, the list of lines with characters, reading speed and warnings.

- **Pick** another episode, another subtitle (transcription, official subtitles, each reviewer in the comparison, saved baselines) or a second subtitle in **Comparar com** (compare with).
- **Leave it open while the pipeline runs:** when the final translation appears or is updated, the page reloads by itself and says so.
- **Video without picture** (MKV with AV1/VP9): the **Converter para MP4 agora** button converts it with ffmpeg (NVIDIA GPU, or CPU if that fails) and loads the MP4 when done. The original isn't deleted.
- Shortcuts: space plays or pauses, ← → go back or forward 3 s, ↑ ↓ jump to the previous or next line. `Ctrl+C` in the terminal closes the room.

## 7. Problems that already happened

| Symptom | Cause | Fix |
|---|---|---|
| `can't open file ...\traduzir.py` | terminal in the `nucleo` subfolder or another folder | `cd` to the folder that has `traduzir.py` (`dir` shows it) |
| `API key not valid`, or a key of length 0 | `.env` in another folder, saved as `.env.txt`, or an old Windows variable | `.env` must sit next to `traduzir.py`; the script gives `.env` priority |
| `Both GOOGLE_API_KEY and GEMINI_API_KEY are set` | old variable saved in Windows | harmless; to clear it: `setx GOOGLE_API_KEY ""` and reopen the terminal |
| `Modelo ... não encontrado` (model not found) | model name changed | the error itself lists the available ones; change it in `config.yaml` |
| `open() got an unexpected keyword argument 'metadata_errors'` | new PyAV incompatible with faster-whisper's reader | already fixed: audio is extracted with ffmpeg |
| Gemini: `429 ... per day ... limit: 20` | the model's free daily quota is used up | the script switches model/provider on its own, or run it the next day (progress is saved) |
| `No supported JavaScript runtime` (yt-dlp) | Deno not installed, or an old terminal | `winget install DenoLand.Deno` and reopen the terminal |
| `huggingface_hub ... symlinks` | Windows without developer mode | harmless; the model downloads normally |
| Two folders with the same name causing confusion | zip extracted inside another folder | the project folder is the one with `traduzir.py`; the internal code lives in `nucleo` |

## 8. Compare reviewers

**First, let Ollama make better use of the GPU** (once):

```powershell
setx OLLAMA_FLASH_ATTENTION 1
setx OLLAMA_KV_CACHE_TYPE q8_0
```

Quit Ollama from the icon near the clock and open it again.

**Check Task Manager** (Performance → GPU) during the review. If **shared GPU memory** goes up (in the first test: 3.1 GB on the card + 3.3 GB shared), the driver is lending RAM to the card, which is much slower than running part of the model on the CPU. `ollama ps` and the comparison table don't notice it: they show "100% on GPU".

Two ways to fix it:

- **NVIDIA Control Panel** → Manage 3D settings → Program settings → add `ollama.exe` → **CUDA - Sysmem Fallback Policy: Prefer No Sysmem Fallback**. (If the panel won't open, it can be reinstalled from the Microsoft Store.)
- **Without the panel:** in `config.yaml`, under the `ollama` reviewer, uncomment `num_gpu: 20` (model layers on the GPU; the rest goes to the CPU). Adjust until shared memory stays near zero with dedicated memory near 3.5 GB.

```powershell
ollama pull qwen3:8b
python comparar_revisores.py --nome ID --provedores groq ollama
python comparar_revisores.py --nome ID --provedores gemini        # can be on another day
```

Then open `resultados\ID\avaliacao_cega.csv` in Excel or Google Sheets, give scores from 1 to 5 in the `nota_P`, `nota_Q`... columns (without knowing who is who) and run:

```powershell
python comparar_revisores.py --nome ID --avaliar --readme
```

The table goes to `resultados\ID\comparacao.md` and into both READMEs.

## 9. Run with Docker

Instead of steps 1 and 2, you can run everything in a container, which already includes Python, ffmpeg, Deno and yt-dlp. It needs [Docker Desktop](https://www.docker.com/products/docker-desktop/) (`winget install Docker.DockerDesktop`), which uses WSL2.

```powershell
docker compose build
docker compose --profile cpu up -d ollama
docker compose exec ollama ollama pull qwen3:4b
docker compose run --rm legendador python traduzir.py --checar
docker compose run --rm legendador yt-dlp --no-playlist -f "bv*[vcodec^=avc1][height<=1080]+ba[ext=m4a]/b[ext=mp4]/bv*+ba" --merge-output-format mp4 --write-subs --sub-langs "ko,en" --convert-subs srt -o "entrada/%(id)s.%(ext)s" "URL"
docker compose run --rm legendador python traduzir.py --ko saida/ID.ko.srt --en entrada/ID.en.srt
docker compose up legendador
```

- `.env` (step 3) stays in the project folder: Docker reads the keys from it, but it never enters the image.
- Videos, subtitles and results stay in the same project folders (`entrada\`, `saida\`, `trabalho\`, `resultados\`), so commands inside and outside Docker see the same files.
- The review room opens at `http://127.0.0.1:8765`; open the address in your browser. `Ctrl+C` closes it.
- **GPU:** replace `--profile cpu up -d ollama` with `--profile gpu up -d ollama-gpu` (and `exec ollama` with `exec ollama-gpu`). On Windows, it needs WSL2 and an up-to-date NVIDIA driver; with Docker Desktop, that's enough. With Docker Engine directly in a WSL2 distribution, also install the NVIDIA Container Toolkit. Test with `docker run --rm --gpus all ubuntu nvidia-smi`.
- **Or use the Windows Ollama**, which already uses the GPU: `$env:OLLAMA_URL="http://host.docker.internal:11434"` before `docker compose run`, without starting the `ollama` service. Don't let both load models at the same time: the card's 4 GB can't hold two.
- Whisper (`transcrever.py`) runs on the CPU inside the container, much more slowly than on the GPU in step 2.
