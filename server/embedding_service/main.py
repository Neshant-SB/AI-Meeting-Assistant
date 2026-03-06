"""
IndicMeet AI — Embedding Microservice
Serves BAAI/bge-m3 embeddings via a minimal FastAPI wrapper.
Model is downloaded on first startup and cached in /root/.cache/huggingface.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import List

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)

# ── Global model instance ──────────────────────────────────────────────────
_model: SentenceTransformer | None = None
MODEL_NAME = "BAAI/bge-m3"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load model on startup, release on shutdown."""
    global _model
    logger.info("Loading embedding model: %s …", MODEL_NAME)
    _model = SentenceTransformer(MODEL_NAME)
    logger.info("Embedding model loaded successfully.")
    yield
    _model = None
    logger.info("Embedding model released.")


app = FastAPI(
    title="IndicMeet Embedding Service",
    description="BAAI/bge-m3 embedding endpoint for IndicMeet AI",
    version="1.0.0",
    lifespan=lifespan,
)


# ── Schemas ───────────────────────────────────────────────────────────────
class EmbedRequest(BaseModel):
    text: str
    normalize: bool = True


class BatchEmbedRequest(BaseModel):
    texts: List[str]
    normalize: bool = True


class EmbedResponse(BaseModel):
    embedding: List[float]
    dimension: int
    model: str


class BatchEmbedResponse(BaseModel):
    embeddings: List[List[float]]
    dimension: int
    model: str
    count: int


# ── Endpoints ─────────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "ok", "model": MODEL_NAME, "loaded": _model is not None}


@app.post("/embed", response_model=EmbedResponse)
async def embed_text(request: EmbedRequest):
    if _model is None:
        raise HTTPException(status_code=503, detail="Model not loaded yet")
    try:
        embedding = _model.encode(
            request.text,
            normalize_embeddings=request.normalize,
        ).tolist()
        return EmbedResponse(
            embedding=embedding,
            dimension=len(embedding),
            model=MODEL_NAME,
        )
    except Exception as e:
        logger.error("Embedding error: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/embed/batch", response_model=BatchEmbedResponse)
async def embed_batch(request: BatchEmbedRequest):
    if _model is None:
        raise HTTPException(status_code=503, detail="Model not loaded yet")
    if not request.texts:
        raise HTTPException(status_code=400, detail="texts list cannot be empty")
    try:
        embeddings = _model.encode(
            request.texts,
            normalize_embeddings=request.normalize,
            show_progress_bar=False,
        ).tolist()
        return BatchEmbedResponse(
            embeddings=embeddings,
            dimension=len(embeddings[0]) if embeddings else 0,
            model=MODEL_NAME,
            count=len(embeddings),
        )
    except Exception as e:
        logger.error("Batch embedding error: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
