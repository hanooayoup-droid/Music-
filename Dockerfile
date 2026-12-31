FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg git libopus0 libsodium23 ca-certificates \
    fonts-noto-core fonts-dejavu-core libfribidi0 libraqm0 && \
    rm -rf /var/lib/apt/lists/*

# YouTube needs a JavaScript runtime for yt-dlp
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "runner.py"]
