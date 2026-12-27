# Legendador em container: pipeline, testes e sala de revisão.
#   docker compose build
#   docker compose run --rm legendador python traduzir.py --checar
# O .env nunca entra na imagem: o docker-compose.yml passa as chaves por env_file.

# Mesma versão de Python que o CI usa (a mais nova da matriz).
FROM python:3.13-slim

# Deno: o yt-dlp precisa de um runtime de JavaScript para baixar do YouTube.
COPY --from=denoland/deno:bin-2.9.10 /deno /usr/local/bin/deno

# ffmpeg: áudio para o Whisper, conversão para MP4 e legenda no vídeo.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependências antes do código, para o cache do Docker não reinstalar tudo a cada mudança.
# requirements-dev.txt traz pytest e ruff, para rodar os testes dentro do container.
COPY requirements.txt requirements-dev.txt ./
RUN pip install -r requirements.txt -r requirements-dev.txt "yt-dlp[default]"

COPY . .

# Mídia e resultados ficam fora da imagem, montados como volumes (veja o docker-compose.yml).
RUN mkdir -p entrada saida trabalho resultados
VOLUME ["/app/entrada", "/app/saida", "/app/trabalho", "/app/resultados"]

# Sala de revisão (revisar.py).
EXPOSE 8765
CMD ["python", "revisar.py", "--host", "0.0.0.0", "--nao-abrir"]
