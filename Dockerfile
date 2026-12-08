# Stage 1: Build virtual environment with dependencies + pre-download the Whisper "base" model
FROM python:3.11-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# Bake the Whisper models into the image so nothing is downloaded at runtime
# (base for the default, tiny for memory-constrained hosts like Render free).
RUN python -c "from faster_whisper import WhisperModel; [WhisperModel(m, device='cpu', compute_type='int8', download_root='/build/models_cache') for m in ('base', 'tiny')]"

# Stage 2: Minimal runtime image
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    HOME=/home/user \
    WHISPER_MODEL_CACHE=/home/user/models_cache \
    WHISPER_MODEL=base \
    PORT=7860

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Hugging Face Spaces runs the container as a non-root user (uid 1000).
RUN useradd -m -u 1000 user \
    && mkdir -p /home/user/models_cache /app/models_cache

COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /build/models_cache /home/user/models_cache
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

RUN chown -R user /home/user/models_cache /app/models_cache /app

USER user

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -f http://localhost:${PORT}/health || exit 1

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips='*' --ws-ping-interval 20 --ws-ping-timeout 20"]
