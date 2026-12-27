# Passo a passo (Windows)

**Português** · [English](docs/en/STEP_BY_STEP.md)

Do zero até a primeira legenda traduzida, com os problemas que apareceram de verdade na primeira instalação e como resolver cada um.

Testado num notebook com RTX 3050 (4 GB de VRAM), 16 GB de RAM, Windows e Python 3.14.

---

## 1. Programas

```powershell
winget install Python.Python.3.12      # ou use o Python que você já tem (3.10 a 3.14)
winget install Git.Git
winget install Ollama.Ollama
winget install Gyan.FFmpeg
winget install yt-dlp.yt-dlp
winget install DenoLand.Deno           # o yt-dlp precisa dele para baixar do YouTube
```

**Feche e abra o terminal (ou o VS Code inteiro) depois de instalar.** O Windows só enxerga programas novos em terminais abertos depois da instalação. Se aparecer "não é reconhecido como um comando interno", é isso.

## 2. Projeto e ambiente

```powershell
git clone https://github.com/elleoliveir/legendador.git
cd legendador
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
ollama pull qwen3:4b
```

- Depois do `activate`, o terminal mostra `(.venv)` no começo da linha. Todos os comandos abaixo pressupõem isso.
- Se o `activate` der erro de "execução de scripts desabilitada" (PowerShell): `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
- A linha do `nvidia-...` deixa o Whisper usar a GPU. Sem ela, funciona na CPU, só que bem mais devagar.
- **Crie o `.venv` na pasta do projeto** (a que tem o `traduzir.py`). Um ambiente virtual não pode ser movido depois.
- No VS Code: `Ctrl+Shift+P` → **Python: Select Interpreter** → escolha o `.venv`. Se não aparecer nada, a pasta está em **Restricted Mode**: clique no aviso e escolha **Trust**.

## 3. Chaves

Copie `.env.exemplo` para `.env` (na mesma pasta do `traduzir.py`) e preencha:

```
GROQ_API_KEY=...
GEMINI_API_KEY=...
OPENROUTER_API_KEY=...
```

Sem aspas e sem espaços. O `.env` nunca vai para o GitHub.

Teste:

```powershell
python traduzir.py --checar
python comparar_revisores.py --checar
```

## 4. Baixar um vídeo

```powershell
yt-dlp --no-playlist --list-subs "URL"
```

Olhe a seção **Available subtitles** (legendas feitas por pessoas). "Automatic captions" é a transcrição automática do YouTube.

```powershell
yt-dlp --no-playlist -f "bv*[vcodec^=avc1][height<=1080]+ba[ext=m4a]/b[ext=mp4]/bv*+ba" --merge-output-format mp4 --write-subs --sub-langs "ko,en" --convert-subs srt -o "entrada/%(id)s.%(ext)s" "URL"
```

- O formato pede vídeo H.264 em MP4, que abre em qualquer navegador (inclusive na sala de revisão). O MKV com AV1/VP9, que o yt-dlp escolhe por padrão, costuma tocar só o som.
- Link com `&list=` baixa a playlist inteira; o `--no-playlist` evita isso.
- Baixe só o que você tem direito de baixar.

## 5. Legendar

**Tem legenda em inglês, não tem em coreano** (o caso do vídeo de teste):

```powershell
python transcrever.py --video entrada\ID.mkv --idioma ko --dicas "Jisoo, BLACKPINK"
python traduzir.py --ko saida\ID.ko.srt --en entrada\ID.en.srt --video entrada\ID.mkv --modo soft
```

Com `legenda_base: en` no `config.yaml`, os tempos vêm da legenda oficial, e o coreano do Whisper é distribuído palavra por palavra nas falas inglesas.

**Não tem legenda nenhuma:**

```powershell
python transcrever.py --video entrada\ID.mkv --idioma ko --traduzir --modo soft
```

**Tem as duas legendas:**

```powershell
python traduzir.py --ko entrada\ID.ko.srt --en entrada\ID.en.srt --video entrada\ID.mkv --modo soft
```

O texto de tela da legenda oficial (`[...]`, `(...)`) sai numa legenda própria no topo da tela; a fala fica embaixo. Para manter tudo na mesma legenda, use `tela: posicao: junto` no `config.yaml`.

Depois do revisor, o **adaptador** lê a cena inteira e deixa o português com cara de fala (continuidade entre legendas, gerúndio, sem decalque do inglês). Contar a ele do que é o vídeo melhora a concordância e o tom:

```powershell
python traduzir.py --ko saida\ID.ko.srt --en entrada\ID.en.srt --contexto "live de jogos da Jisoo; quem fala é mulher"
```

Para testar só o adaptador sobre uma revisão que já existe (sem gastar de novo com tradutores e revisor), por exemplo a da Groq na comparação:

```powershell
python adaptar.py --nome ID --de groq --contexto "live de jogos da Jisoo; quem fala é mulher"
```

Se a cota do Gemini acabar, ele passa sozinho para a reserva da OpenRouter. Para ver quais modelos gratuitos a sua chave libera: `python traduzir.py --listar-gratis`.

O resultado fica em `saida\`. Comece pelo `ID.relatorio.md`: ele lista as falas em que o revisor ficou em dúvida, com o coreano, o inglês e as duas traduções lado a lado.

## 6. Conferir no vídeo

```powershell
python revisar.py
```

Abre a **sala de revisão** no navegador (em `http://127.0.0.1:8765`, só no seu computador), já com o vídeo de `entrada\` e a tradução de `saida\` do episódio mais recente. A fala aparece embaixo e o texto de tela no topo; ao lado, a lista de falas com caracteres, velocidade de leitura e avisos.

- **Escolha** outro episódio, outra legenda (transcrição, legenda oficial, cada revisor da comparação, linhas de base guardadas) ou uma segunda legenda em **Comparar com**.
- **Deixe aberta enquanto o pipeline roda:** quando a tradução final aparece ou é atualizada, a página recarrega sozinha e avisa.
- **Vídeo sem imagem** (MKV com AV1/VP9): o botão **Converter para MP4 agora** faz a conversão com o ffmpeg (GPU NVIDIA, ou CPU se falhar) e carrega o MP4 quando termina. O original não é apagado.
- Atalhos: espaço assiste ou pausa, ← → voltam ou avançam 3 s, ↑ ↓ vão para a fala anterior ou seguinte. `Ctrl+C` no terminal fecha a sala.

## 7. Problemas que já aconteceram

| Sintoma | Causa | Solução |
|---|---|---|
| `can't open file ...\traduzir.py` | terminal na subpasta `nucleo` ou em outra pasta | `cd` para a pasta que tem o `traduzir.py` (`dir` mostra) |
| `API key not valid` ou chave com tamanho 0 | `.env` em outra pasta, salvo como `.env.txt`, ou uma variável antiga no Windows | o `.env` tem que ficar junto do `traduzir.py`; o script dá prioridade ao `.env` |
| `Both GOOGLE_API_KEY and GEMINI_API_KEY are set` | variável antiga salva no Windows | inofensivo; para limpar: `setx GOOGLE_API_KEY ""` e reabra o terminal |
| `Modelo ... não encontrado` | nome de modelo mudou | o próprio erro lista os disponíveis; troque no `config.yaml` |
| `open() got an unexpected keyword argument 'metadata_errors'` | PyAV novo incompatível com o leitor do faster-whisper | já resolvido: o áudio é extraído pelo ffmpeg |
| Gemini: `429 ... per day ... limit: 20` | cota diária gratuita do modelo esgotada | o script troca de modelo/provedor sozinho; ou rode no dia seguinte (o progresso fica salvo) |
| `No supported JavaScript runtime` (yt-dlp) | Deno não instalado ou terminal antigo | `winget install DenoLand.Deno` e reabra o terminal |
| `huggingface_hub ... symlinks` | Windows sem modo de desenvolvedor | inofensivo; o modelo baixa normalmente |
| Duas pastas com o mesmo nome confundindo | zip descompactado dentro de outra pasta | a pasta do projeto tem o `traduzir.py`; o código interno fica em `nucleo` |

## 8. Comparar revisores

**Antes, deixe o Ollama usar melhor a GPU** (uma vez só):

```powershell
setx OLLAMA_FLASH_ATTENTION 1
setx OLLAMA_KV_CACHE_TYPE q8_0
```

Feche o Ollama pelo ícone perto do relógio e abra de novo.

**Confira no Gerenciador de Tarefas** (aba Desempenho → GPU) durante a revisão. Se a **memória compartilhada da GPU** subir (no primeiro teste: 3,1 GB na placa + 3,3 GB compartilhados), o driver está emprestando RAM para a placa, o que é muito mais lento que rodar parte do modelo na CPU. O `ollama ps` e a tabela da comparação não percebem isso: mostram "100% na GPU".

Duas formas de resolver:

- **Painel de Controle da NVIDIA** → Gerenciar as configurações em 3D → Configurações de programa → adicione o `ollama.exe` → **CUDA - Sysmem Fallback Policy: Prefer No Sysmem Fallback**. (Se o painel não abrir, ele pode ser reinstalado pela Microsoft Store.)
- **Sem o painel:** no `config.yaml`, no revisor `ollama`, descomente `num_gpu: 20` (camadas do modelo na GPU; o resto vai para a CPU). Ajuste até a memória compartilhada ficar perto de zero com a dedicada perto de 3,5 GB.

```powershell
ollama pull qwen3:8b
python comparar_revisores.py --nome ID --provedores groq ollama
python comparar_revisores.py --nome ID --provedores gemini        # pode ser em outro dia
```

Depois abra `resultados\ID\avaliacao_cega.csv` no Excel ou Google Sheets, dê notas de 1 a 5 nas colunas `nota_P`, `nota_Q`... (sem saber quem é quem) e rode:

```powershell
python comparar_revisores.py --nome ID --avaliar --readme
```

A tabela vai para `resultados\ID\comparacao.md` e para o README.

## 9. Rodar com Docker

Em vez dos passos 1 e 2, dá para rodar tudo num container, que já traz Python, ffmpeg, Deno e yt-dlp. Precisa do [Docker Desktop](https://www.docker.com/products/docker-desktop/) (`winget install Docker.DockerDesktop`), que usa o WSL2.

```powershell
docker compose build
docker compose --profile cpu up -d ollama
docker compose exec ollama ollama pull qwen3:4b
docker compose run --rm legendador python traduzir.py --checar
docker compose run --rm legendador yt-dlp --no-playlist -f "bv*[vcodec^=avc1][height<=1080]+ba[ext=m4a]/b[ext=mp4]/bv*+ba" --merge-output-format mp4 --write-subs --sub-langs "ko,en" --convert-subs srt -o "entrada/%(id)s.%(ext)s" "URL"
docker compose run --rm legendador python traduzir.py --ko saida/ID.ko.srt --en entrada/ID.en.srt
docker compose up legendador
```

- O `.env` (passo 3) continua na pasta do projeto: o Docker lê as chaves dele, mas ele nunca entra na imagem.
- Vídeos, legendas e resultados ficam nas mesmas pastas do projeto (`entrada\`, `saida\`, `trabalho\`, `resultados\`), então os comandos de fora e de dentro do Docker enxergam os mesmos arquivos.
- A sala de revisão abre em `http://127.0.0.1:8765`; abra o endereço no navegador. `Ctrl+C` fecha.
- **GPU:** troque `--profile cpu up -d ollama` por `--profile gpu up -d ollama-gpu` (e `exec ollama` por `exec ollama-gpu`). No Windows, precisa do WSL2 e do driver NVIDIA atualizado; com o Docker Desktop, isso basta. Com o Docker Engine direto numa distribuição do WSL2, instale também o NVIDIA Container Toolkit. Teste com `docker run --rm --gpus all ubuntu nvidia-smi`.
- **Ou use o Ollama do Windows**, que já usa a GPU: `$env:OLLAMA_URL="http://host.docker.internal:11434"` antes do `docker compose run`, sem subir o serviço `ollama`. Não deixe os dois carregando modelos ao mesmo tempo: os 4 GB da placa não comportam dois.
- O Whisper (`transcrever.py`) roda na CPU dentro do container, bem mais devagar que na GPU do passo 2.
