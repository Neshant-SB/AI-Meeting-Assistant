# ─────────────────────────────────────────────────
# IndicMeet AI — Embedding Microservice Dockerfile
# Serves BAAI/bge-m3 via a minimal FastAPI wrapper
# ─────────────────────────────────────────────────
FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN pip install --no-cache-dir \
    fastapi==0.115.6 \
    uvicorn==0.32.1 \
    sentence-transformers==3.3.1 \
    numpy==1.26.4

COPY main.py .

EXPOSE 8001

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
