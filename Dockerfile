# ActionBoard — FastAPI + SQLite, container image
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    ACTIONBOARD_DB=/data/actionboard.db

WORKDIR /app

# Non-root user; /data is the mountable SQLite volume path.
RUN groupadd -r appuser && useradd -r -g appuser appuser \
    && mkdir -p /data && chown appuser:appuser /data

# Install dependencies first so this layer is cached when only app code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chown -R appuser:appuser /app

USER appuser

EXPOSE $PORT

CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
