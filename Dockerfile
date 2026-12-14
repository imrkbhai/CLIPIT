FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=4173 \
    CLIPIT_HOST=0.0.0.0 \
    CLIPIT_TRUST_PROXY=true \
    CLIPIT_COOKIE_SECURE=true \
    CLIPPER_DATA_DIR=/data/clips \
    HF_HOME=/data/huggingface \
    XDG_CACHE_HOME=/data/cache

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libass9 fonts-liberation espeak-ng nodejs ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY clipper/requirements.txt clipper/requirements.txt
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir -r clipper/requirements.txt

COPY . .

EXPOSE 4173
CMD ["node", "server.js"]
