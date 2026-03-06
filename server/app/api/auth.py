"""
app/api/auth.py — Authentication Routes
POST /auth/login   — Register or update user, return JWT
GET  /auth/me      — Get current user profile
"""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import create_access_token, get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import TokenResponse, UserProfile
from app.services.audio_processor import save_pronunciation_audio

logger = logging.getLogger(__name__)
settings = get_settings()
router = APIRouter(prefix="/auth", tags=["Authentication"])

ALLOWED_AUDIO_TYPES = {
    "audio/wav", "audio/wave", "audio/x-wav",
    "audio/webm", "audio/ogg", "audio/mpeg", "audio/mp4",
}
MAX_PRONUNCIATION_SIZE = 5 * 1024 * 1024  # 5 MB


@router.post("/login", response_model=TokenResponse, status_code=status.HTTP_200_OK)
async def login(
    name: str = Form(..., min_length=1, max_length=128),
    email: str = Form(...),
    pronunciation_audio: UploadFile | None = File(default=None),
    db: AsyncSession = Depends(get_db),
):
    """
    Register a new user or update an existing one.
    Accepts an optional pronunciation audio file for speaker name mapping.
    Returns a JWT access token.
    """
    email = email.strip().lower()

    # Find or create user
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if user is None:
        user = User(name=name.strip(), email=email)
        db.add(user)
        await db.flush()
        logger.info("New user registered: %s (%s)", name, email)
    else:
        user.name = name.strip()
        logger.info("Existing user logged in: %s (%s)", name, email)

    # Handle pronunciation audio upload
    if pronunciation_audio and pronunciation_audio.filename:
        if pronunciation_audio.content_type not in ALLOWED_AUDIO_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported audio format: {pronunciation_audio.content_type}",
            )

        audio_bytes = await pronunciation_audio.read()
        if len(audio_bytes) > MAX_PRONUNCIATION_SIZE:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Pronunciation audio must be less than 5 MB",
            )

        ext = Path(pronunciation_audio.filename).suffix or ".wav"
        pron_path = save_pronunciation_audio(user.id, audio_bytes, ext)
        user.pronunciation_audio_path = pron_path
        logger.info("Saved pronunciation audio for user %s", user.id)

    await db.commit()
    await db.refresh(user)

    token = create_access_token(data={"sub": user.id, "email": user.email})
    return TokenResponse(
        access_token=token,
        user_id=user.id,
        name=user.name,
        email=user.email,
        has_pronunciation=user.pronunciation_audio_path is not None,
    )


@router.get("/me", response_model=UserProfile)
async def get_me(current_user: User = Depends(get_current_user)):
    """Return the authenticated user's profile."""
    return current_user
