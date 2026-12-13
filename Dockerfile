# Root Dockerfile tailored for Hugging Face Spaces (Docker SDK, port 7860)
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./backend/requirements.txt
RUN python -m pip install --no-cache-dir -r backend/requirements.txt

COPY backend ./backend
COPY rules ./rules

ENV PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    RULES_DIR=/app/rules \
    STORAGE_BACKEND=local \
    LOCAL_STORAGE_DIR=/tmp/dpr_sentinel_blobs \
    CELERY_TASK_ALWAYS_EAGER=true \
    PORT=7860

WORKDIR /app/backend
EXPOSE 7860

CMD ["sh", "-c", "python -m alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
