"""
app/services/embedding_service.py — HTTP Client for the Embedding Microservice
Communicates with the BAAI/bge-m3 embedding container on port 8001.
"""
from __future__ import annotations

import logging
from typing import List, Optional

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


async def embed_text(text: str) -> Optional[List[float]]:
    """Get embedding vector for a single text string."""
    if not text.strip():
        return None
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{settings.EMBEDDING_SERVICE_URL}/embed",
                json={"text": text, "normalize": True},
            )
            response.raise_for_status()
            return response.json()["embedding"]
    except httpx.ConnectError:
        logger.warning("Embedding service unavailable at %s", settings.EMBEDDING_SERVICE_URL)
        return None
    except Exception as exc:
        logger.error("Embedding error: %s", exc)
        return None


async def embed_batch(texts: List[str]) -> Optional[List[List[float]]]:
    """Get embedding vectors for multiple text strings in one call."""
    texts = [t for t in texts if t.strip()]
    if not texts:
        return None
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{settings.EMBEDDING_SERVICE_URL}/embed/batch",
                json={"texts": texts, "normalize": True},
            )
            response.raise_for_status()
            return response.json()["embeddings"]
    except Exception as exc:
        logger.error("Batch embedding error: %s", exc)
        return None


async def is_healthy() -> bool:
    """Check if the embedding microservice is up."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{settings.EMBEDDING_SERVICE_URL}/health")
            return resp.status_code == 200 and resp.json().get("loaded", False)
    except Exception:
        return False
