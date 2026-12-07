# syntax=docker/dockerfile:1
# Multi-stage production build for LifeScribe Archive (headless Ubuntu/Linux home server)

FROM node:22-slim AS web-builder
WORKDIR /build/web
COPY web/package.json web/package-lock.json* ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LIFESCRIBE_DATA_DIR=/data

WORKDIR /app

# Optional system utilities (exiftool, tesseract, ffmpeg) for rich media metadata, OCR, and Whisper
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        ffmpeg \
        libimage-exiftool-perl \
        tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock* README.md* ./
COPY backend/ ./backend/
COPY run.py ./run.py
COPY --from=web-builder /build/web/dist ./web/dist

RUN uv sync --frozen --no-dev --no-editable || uv sync --no-dev

# Non-root user for safe read-only vault indexing
RUN useradd --create-home --uid 10001 lifescribe \
    && mkdir -p /data /vault /exports \
    && chown -R lifescribe:lifescribe /app /data /exports

USER lifescribe

EXPOSE 8749

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8749/api/auth/status', timeout=3)" || exit 1

ENTRYPOINT ["uv", "run", "python", "run.py", "--no-browser", "--host", "0.0.0.0", "--port", "8749"]
