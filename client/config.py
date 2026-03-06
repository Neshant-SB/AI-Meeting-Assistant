"""
config.py — IndicMeet AI Client Configuration

Reads backend URL and other settings from environment / .env file.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load .env if present (only matters when running locally)
_env_path = Path(__file__).parent / ".env"
load_dotenv(_env_path, override=False)


@dataclass
class Settings:
    # Backend
    backend_url: str = field(
        default_factory=lambda: os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
    )

    # Audio recording
    audio_chunk_duration_ms: int = 5000   # 5 seconds per chunk
    audio_sample_rate: int = 16_000
    audio_channels: int = 1

    # Dashboard auto-refresh
    poll_interval_seconds: int = 5

    # Supported meeting languages
    languages: dict[str, str] = field(default_factory=lambda: {
        "Tamil-English (Code-Mix)": "ta-IN",
        "Tamil": "ta-IN",
        "English": "en-IN",
        "Hindi": "hi-IN",
        "Telugu": "te-IN",
        "Kannada": "kn-IN",
        "Malayalam": "ml-IN",
    })

    @property
    def api_base(self) -> str:
        return self.backend_url

    def ws_url(self, meeting_id: str, token: str) -> str:
        """Return the WebSocket URL for a meeting."""
        base = self.backend_url.replace("https://", "wss://").replace("http://", "ws://")
        return f"{base}/ws/{meeting_id}?token={token}"


# Singleton — import this everywhere
settings = Settings()
