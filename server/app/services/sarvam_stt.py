"""
app/services/sarvam_stt.py — Sarvam AI Speech-to-Text (Primary STT)

Supports multilingual Indian speech including Tamil-English code-mixing.
API docs: https://docs.sarvam.ai/api-reference-docs/endpoints/speech-to-text
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
SARVAM_TRANSLATE_URL = "https://api.sarvam.ai/speech-to-text-translate"

# Map our BCP-47 codes to Sarvam's language_code param
LANGUAGE_MAP = {
    "ta-IN": "ta-IN",
    "hi-IN": "hi-IN",
    "en-IN": "en-IN",
    "te-IN": "te-IN",
    "kn-IN": "kn-IN",
    "ml-IN": "ml-IN",
    "bn-IN": "bn-IN",
    "mr-IN": "mr-IN",
    "gu-IN": "gu-IN",
    "or-IN": "or-IN",
}


@dataclass
class SarvamSegment:
    """A single diarized transcript segment from Sarvam AI."""
    speaker_label: str
    text: str
    language: str
    confidence: Optional[float] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None


@dataclass
class SarvamSTTResult:
    transcript: str
    language_code: str
    segments: List[SarvamSegment]
    provider: str = "sarvam"


async def transcribe(
    audio_path: str | Path,
    language: str = "ta-IN",
    with_diarization: bool = False,   # Sarvam real-time API does NOT support diarization
    num_speakers: Optional[int] = None,
) -> Optional[SarvamSTTResult]:
    """
    Send audio to Sarvam AI for Speech-to-Text with optional speaker diarization.

    Args:
        audio_path: Path to the audio file (WAV preferred).
        language: BCP-47 language code.
        with_diarization: Whether to request speaker diarization.
        num_speakers: Hint for expected speaker count.

    Returns:
        SarvamSTTResult or None on failure.
    """
    if not settings.SARVAM_API_KEY:
        logger.warning("SARVAM_API_KEY not configured, skipping Sarvam STT")
        return None

    audio_path = Path(audio_path)
    if not audio_path.exists():
        logger.error("Audio file not found: %s", audio_path)
        return None

    lang_code = LANGUAGE_MAP.get(language, "ta-IN")

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            with open(audio_path, "rb") as audio_file:
                files = {"file": (audio_path.name, audio_file, "audio/wav")}
                data = {
                    "model": settings.SARVAM_STT_MODEL,
                    "language_code": lang_code,
                }
                # Diarization only available in Sarvam batch API — skip for real-time

                response = await client.post(
                    SARVAM_STT_URL,
                    files=files,
                    data=data,
                    headers={"api-subscription-key": settings.SARVAM_API_KEY},
                )

        if response.status_code != 200:
            logger.error(
                "Sarvam STT error %d: %s", response.status_code, response.text[:500]
            )
            return None

        return _parse_sarvam_response(response.json(), lang_code)

    except httpx.TimeoutException:
        logger.error("Sarvam STT timed out for %s", audio_path)
        return None
    except Exception as exc:
        logger.error("Sarvam STT unexpected error: %s", exc, exc_info=True)
        return None


async def translate_to_english(
    audio_path: str | Path,
    source_language: str = "ta-IN",
) -> Optional[SarvamSTTResult]:
    """Transcribe non-English audio and translate to English simultaneously."""
    if not settings.SARVAM_API_KEY:
        return None

    audio_path = Path(audio_path)
    lang_code = LANGUAGE_MAP.get(source_language, "ta-IN")

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            with open(audio_path, "rb") as audio_file:
                # saaras:v3 uses the standard STT endpoint with mode="translate"
                response = await client.post(
                    SARVAM_STT_URL,
                    files={"file": (audio_path.name, audio_file, "audio/wav")},
                    data={
                        "model": settings.SARVAM_STT_MODEL,
                        "language_code": lang_code,
                        "mode": "translate",
                    },
                    headers={"api-subscription-key": settings.SARVAM_API_KEY},
                )

        if response.status_code != 200:
            logger.error("Sarvam Translate error %d: %s", response.status_code, response.text[:500])
            return None

        return _parse_sarvam_response(response.json(), "en-IN")

    except Exception as exc:
        logger.error("Sarvam Translate error: %s", exc, exc_info=True)
        return None


def _parse_sarvam_response(data: dict, lang_code: str) -> SarvamSTTResult:
    """Parse Sarvam AI API response into our internal format."""
    # Priority: translated_text over transcript
    
    # saaras:v3 with mode="translate" puts the English text in "transcript" or "translated_text"
    transcript = data.get("translated_text") or data.get("translated_transcript") or data.get("transcript", "")
    
    segments: List[SarvamSegment] = []

    # Parse diarization segments if present
    raw_segments = data.get("diarized_transcript", data.get("segments", []))
    for i, seg in enumerate(raw_segments):
        speaker = seg.get("speaker", f"SPEAKER_{i:02d}")
        
        # When mode=translate, the segment text is often inside "transcript" instead of "text"
        text = seg.get("translated_text") or seg.get("translated_transcript") or seg.get("transcript", seg.get("text", ""))
        
        if text:
            segments.append(
                SarvamSegment(
                    speaker_label=speaker,
                    text=text,
                    language=lang_code,
                    confidence=seg.get("confidence"),
                    start_time=seg.get("start"),
                    end_time=seg.get("end"),
                )
            )

    # Fallback: single segment with full transcript
    if not segments and transcript:
        segments.append(
            SarvamSegment(
                speaker_label="SPEAKER_00",
                text=transcript,
                language=lang_code,
                confidence=data.get("confidence"),
            )
        )

    return SarvamSTTResult(
        transcript=transcript,
        language_code=lang_code,
        segments=segments,
    )
