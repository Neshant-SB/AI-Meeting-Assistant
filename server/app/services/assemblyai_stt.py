"""
app/services/assemblyai_stt.py — AssemblyAI Fallback STT

Used when Sarvam AI is unavailable or fails.
Supports speaker diarization and returns consistent SarvamSTTResult format.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import httpx

from app.core.config import get_settings
from app.services.sarvam_stt import SarvamSegment, SarvamSTTResult

logger = logging.getLogger(__name__)
settings = get_settings()

ASSEMBLYAI_UPLOAD_URL = "https://api.assemblyai.com/v2/upload"
ASSEMBLYAI_TRANSCRIPT_URL = "https://api.assemblyai.com/v2/transcript"


async def transcribe(
    audio_path: str | Path,
    language: str = "en",
    with_diarization: bool = True,
    speakers_expected: Optional[int] = None,
) -> Optional[SarvamSTTResult]:
    """
    Upload audio to AssemblyAI and poll for diarized transcript.
    Returns in SarvamSTTResult format for consistency.
    """
    if not settings.ASSEMBLYAI_API_KEY:
        logger.warning("ASSEMBLYAI_API_KEY not configured, AssemblyAI fallback unavailable")
        return None

    audio_path = Path(audio_path)
    if not audio_path.exists():
        logger.error("Audio file not found: %s", audio_path)
        return None

    headers = {"authorization": settings.ASSEMBLYAI_API_KEY}

    try:
        async with httpx.AsyncClient(timeout=300.0) as client:
            # Step 1: Upload audio
            logger.info("AssemblyAI: Uploading audio %s", audio_path.name)
            with open(audio_path, "rb") as f:
                upload_resp = await client.post(
                    ASSEMBLYAI_UPLOAD_URL,
                    headers=headers,
                    content=f.read(),
                )
            if upload_resp.status_code != 200:
                logger.error("AssemblyAI upload failed: %s", upload_resp.text[:300])
                return None

            upload_url = upload_resp.json()["upload_url"]

            # Step 2: Submit transcription job
            payload = {
                "audio_url": upload_url,
                "speech_models": ["universal-2"],   # must be a list (plural)
                "speaker_labels": with_diarization,
            }
            if speakers_expected:
                payload["speakers_expected"] = speakers_expected

            tr_resp = await client.post(
                ASSEMBLYAI_TRANSCRIPT_URL,
                json=payload,
                headers=headers,
            )
            if tr_resp.status_code != 200:
                logger.error("AssemblyAI transcript submit failed: %s", tr_resp.text[:300])
                return None

            transcript_id = tr_resp.json()["id"]

            # Step 3: Poll until complete
            poll_url = f"{ASSEMBLYAI_TRANSCRIPT_URL}/{transcript_id}"
            for attempt in range(60):  # max 5 min polling
                await asyncio.sleep(5)
                poll_resp = await client.get(poll_url, headers=headers)
                poll_data = poll_resp.json()
                status = poll_data.get("status")

                if status == "completed":
                    return _parse_assemblyai_response(poll_data)
                elif status == "error":
                    logger.error("AssemblyAI transcript error: %s", poll_data.get("error"))
                    return None
                else:
                    logger.debug("AssemblyAI status: %s (attempt %d)", status, attempt + 1)

            logger.error("AssemblyAI timed out after polling")
            return None

    except Exception as exc:
        logger.error("AssemblyAI unexpected error: %s", exc, exc_info=True)
        return None


def _parse_assemblyai_response(data: dict) -> SarvamSTTResult:
    """Convert AssemblyAI response to our SarvamSTTResult format."""
    transcript_text = data.get("text", "")
    lang = data.get("language_code", "en")
    segments = []

    utterances = data.get("utterances") or []
    for utt in utterances:
        speaker = f"SPEAKER_{utt.get('speaker', '00')}"
        segments.append(
            SarvamSegment(
                speaker_label=speaker,
                text=utt.get("text", ""),
                language=lang,
                confidence=utt.get("confidence"),
                start_time=utt.get("start", 0) / 1000.0,  # ms → seconds
                end_time=utt.get("end", 0) / 1000.0,
            )
        )

    if not segments and transcript_text:
        segments.append(
            SarvamSegment(
                speaker_label="SPEAKER_00",
                text=transcript_text,
                language=lang,
                confidence=data.get("confidence"),
            )
        )

    return SarvamSTTResult(
        transcript=transcript_text,
        language_code=lang,
        segments=segments,
        provider="assemblyai",
    )
