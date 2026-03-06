"""
app/main.py — IndicMeet AI FastAPI Application Factory
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.db.session import init_db

settings = get_settings()

logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


# ── Startup / Shutdown ─────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting IndicMeet AI server v%s …", settings.APP_VERSION)

    # Ensure upload directories exist
    Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
    (Path(settings.UPLOAD_DIR) / "temp").mkdir(exist_ok=True)
    (Path(settings.UPLOAD_DIR) / "pronunciations").mkdir(exist_ok=True)

    # Initialize SQLite WAL mode
    await init_db()
    logger.info("Database initialized (WAL mode enabled)")

    # Check embedding service availability (non-blocking)
    from app.services.embedding_service import is_healthy as emb_healthy
    if await emb_healthy():
        logger.info("Embedding service: ✓ online")
    else:
        logger.warning(
            "Embedding service unavailable — RAG will use keyword fallback until it comes online"
        )

    yield

    logger.info("IndicMeet AI server shutting down …")


# ── App Factory ────────────────────────────────────────────────────────────
def create_app() -> FastAPI:
    app = FastAPI(
        title="IndicMeet AI",
        description=(
            "🎙️ **IndicMeet AI** — Multilingual Live Meeting Intelligence Assistant\n\n"
            "Supports Tamil-English code-mixing, real-time transcription, "
            "AI-powered summaries, action items, and RAG-based Q&A."
        ),
        version=settings.APP_VERSION,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    # ── Middleware ─────────────────────────────────────────────────────────
    origins = settings.allowed_origins_list
    allow_all = "*" in origins or "*" == settings.ALLOWED_ORIGINS
    
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if allow_all else origins,
        allow_credentials=not allow_all,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    # ── Routers ───────────────────────────────────────────────────────────
    from app.api.auth import router as auth_router
    from app.api.meetings import router as meetings_router
    from app.api.audio import router as audio_router
    from app.api.intelligence import router as intelligence_router
    from app.api.websocket import router as ws_router
    from app.api.knowledge import router as knowledge_router

    app.include_router(auth_router)
    app.include_router(meetings_router)
    app.include_router(audio_router)
    app.include_router(intelligence_router)
    app.include_router(ws_router)
    app.include_router(knowledge_router)

    # ── Health / Root ──────────────────────────────────────────────────────
    @app.get("/health", tags=["Health"], summary="Server health check")
    async def health():
        from app.services.embedding_service import is_healthy as emb_healthy
        emb_ok = await emb_healthy()
        return {
            "status": "ok",
            "version": settings.APP_VERSION,
            "embedding_service": "online" if emb_ok else "degraded (keyword fallback active)",
        }

    @app.get("/", tags=["Root"])
    async def root():
        return JSONResponse({
            "app": "IndicMeet AI",
            "version": settings.APP_VERSION,
            "docs": "/docs",
            "health": "/health",
        })

    return app


app = create_app()
