"""
app/core/config.py — Application Settings
All configuration is read from environment variables (via .env file).
"""
from __future__ import annotations

from functools import lru_cache
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── App metadata ──────────────────────────────────────────────────────
    APP_NAME: str = "IndicMeet AI"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # ── Security ──────────────────────────────────────────────────────────
    SECRET_KEY: str = "changethis"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 10080  # 7 days
    ALGORITHM: str = "HS256"

    # ── Database ──────────────────────────────────────────────────────────
    DATABASE_URL: str = "sqlite+aiosqlite:////data/indicmeet.db"

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def ensure_async_driver(cls, v: str) -> str:
        """Ensure SQLite uses aiosqlite driver."""
        if v.startswith("sqlite:///") and "+aiosqlite" not in v:
            return v.replace("sqlite:///", "sqlite+aiosqlite:///")
        return v

    # ── AI API Keys ───────────────────────────────────────────────────────
    SARVAM_API_KEY: str = ""
    ASSEMBLYAI_API_KEY: str = ""
    GROQ_API_KEY: str = ""

    # ── AI Model Settings ─────────────────────────────────────────────────
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    GROQ_MAX_TOKENS: int = 8192
    SARVAM_STT_MODEL: str = "saaras:v3"
    SARVAM_DEFAULT_LANGUAGE: str = "ta-IN"

    # ── Embedding / RAG ───────────────────────────────────────────────────
    EMBEDDING_SERVICE_URL: str = "http://embedding:8001"
    FAISS_TOP_K: int = 5
    EMBEDDING_DIMENSION: int = 1024  # BAAI/bge-m3

    # ── Storage ───────────────────────────────────────────────────────────
    UPLOAD_DIR: str = "/app/uploads"
    MAX_AUDIO_CHUNK_SIZE_MB: int = 25

    # ── Meeting ───────────────────────────────────────────────────────────
    MEETING_ID_LENGTH: int = 8
    MAX_PARTICIPANTS_PER_MEETING: int = 50

    # ── Email / SMTP ───────────────────────────────────────────────────────
    EMAIL_FROM: str = ""
    EMAIL_PASSWORD: str = ""            # Gmail App Password (16 chars)
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    EMAIL_ENABLED: bool = False          # set True after configuring EMAIL_FROM + EMAIL_PASSWORD

    ALLOWED_ORIGINS: str = "*"

    @property
    def allowed_origins_list(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
