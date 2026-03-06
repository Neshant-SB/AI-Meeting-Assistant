"""
app/services/audio_processor.py — Audio Chunk Processing Pipeline

Handles:
- Audio format normalization (webm/ogg → wav with ffmpeg/pydub)
- STT dispatch (Sarvam primary → AssemblyAI fallback)
- Speaker name resolution via pronunciation audio comparison
- Transcript segment persistence to DB
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
import asyncio
import logging
import shutil
from pathlib import Path
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.participant import Participant
from app.models.transcript import Transcript
from app.models.user import User
from app.services import assemblyai_stt, groq_client, rag_service, sarvam_stt
from app.services.sarvam_stt import SarvamSegment, SarvamSTTResult

logger = logging.getLogger(__name__)
settings = get_settings()

TEMP_DIR = Path(settings.UPLOAD_DIR) / "temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)


async def process_audio_chunk(
    audio_bytes: bytes,
    filename: str,
    meeting_id: str,
    chunk_index: int,
    language: str,
    db: AsyncSession,
    speaker_name: str = "Unknown",
    speaker_user_id: str = "",
    requires_diarization: bool = False,
) -> List[Transcript]:
    """
    Full pipeline: save → convert → STT → persist → RAG index.

    Speaker attribution strategy (free diarization):
      Each participant records and uploads their OWN audio with their own auth token.
      We use the uploader's identity (speaker_name / speaker_user_id) as the speaker label
      for every segment in that chunk — no diarization API required.

    Returns list of saved Transcript ORM objects.
    """
    # 1. Save raw audio
    raw_path = TEMP_DIR / f"{meeting_id}_{chunk_index}_{filename}"
    raw_path.write_bytes(audio_bytes)

    # 2. Convert to WAV for compatibility
    wav_path = await _convert_to_wav(raw_path)

    try:
        # 3. STT (Sarvam primary → AssemblyAI fallback) (or pure AssemblyAI for diarization)
        result = await _run_stt(wav_path, language, meeting_id, requires_diarization)
        if not result or not result.segments:
            logger.warning("No STT result for chunk %d meeting %s", chunk_index, meeting_id)
            return []

        # 4. Build a stable speaker label from the uploader's user ID
        #    e.g. "USR_dd2a48ae" — readable and unique per user
        stable_label = f"USR_{speaker_user_id[:8]}" if speaker_user_id else "SPEAKER_00"

        # 5. For non-English languages, also get English translation
        english_segments = None
        is_indic = language and not language.startswith("en")
        if is_indic and result.language_code != "en-IN":
            # Get English translation as well
            english_result = await sarvam_stt.translate_to_english(wav_path, source_language=language)
            if english_result and english_result.segments:
                english_segments = english_result.segments
                logger.info(
                    "Sarvam translation success: %d English segments for meeting %s",
                    len(english_segments), meeting_id,
                )

        # 6. Fetch recent context for coreference resolution
        past_context = await _get_recent_context(meeting_id, db)

        # 7. Persist transcript segments to DB — override speaker info with real identity
        saved: List[Transcript] = []
        for i, seg in enumerate(result.segments):
            if requires_diarization and hasattr(seg, "speaker_label") and seg.speaker_label:
                current_speaker_name = f"Speaker {seg.speaker_label[-1]}"
                current_stable_label = f"DIAR_{seg.speaker_label}"
            else:
                current_speaker_name = speaker_name
                current_stable_label = stable_label

            # Resolve coreferences to expand pronouns based on past context
            resolved_text = await groq_client.resolve_coreferences(
                seg.text, past_context, current_speaker_name=current_speaker_name
            )
            
            # Get corresponding English translation if available
            english_text = None
            if english_segments and i < len(english_segments):
                # Also resolve coreferences in the English transcription
                resolved_english = await groq_client.resolve_coreferences(
                    english_segments[i].text, past_context, current_speaker_name=current_speaker_name
                )
                english_text = resolved_english
            
            t = Transcript(
                meeting_id=meeting_id,
                speaker_label=current_stable_label,        # unique per user
                speaker_name=current_speaker_name,          # real participant name
                text=resolved_text,
                english_text=english_text,         # English translation (for non-English languages)
                language=seg.language or language,
                confidence=seg.confidence,
                chunk_index=chunk_index,
                timestamp=datetime.now(timezone.utc),
            )
            db.add(t)
            saved.append(t)

        await db.commit()  # CRITICAL: flush() only buffers — this actually writes to disk

        # Refresh to get DB-assigned IDs (needed for RAG indexing)
        for t in saved:
            await db.refresh(t)

        # 6. Add to RAG index (non-blocking)
        asyncio.create_task(
            _index_segments(meeting_id, saved)
        )

        return saved

    finally:
        # Cleanup temp files
        _safe_delete(raw_path)
        _safe_delete(wav_path)


async def _run_stt(
    wav_path: Path,
    language: str,
    meeting_id: str,
    requires_diarization: bool = False,
) -> Optional[SarvamSTTResult]:
    """Try Sarvam AI first; fall back to AssemblyAI on failure. If diarization required, use AssemblyAI."""
    is_indic = language and not language.startswith("en")
    
    if not requires_diarization:
        # ALWAYS use transcribe for the primary transcript so we retain original words/code-mixing
        result = await sarvam_stt.transcribe(
            wav_path,
            language=language,
            with_diarization=False,
        )
            
        if result and result.segments:
            logger.info(
                "Sarvam STT success: %d segments for meeting %s",
                len(result.segments), meeting_id,
            )
            return result

        logger.info("Sarvam STT failed or empty — trying AssemblyAI for meeting %s", meeting_id)
    else:
        logger.info("Loudspeaker mode enabled, routing straight to AssemblyAI Diarization for %s", meeting_id)

    result = await assemblyai_stt.transcribe(
        wav_path,
        language=language.split("-")[0],  # AssemblyAI uses just "ta", "hi" etc.
        with_diarization=True if requires_diarization else False,
    )
    if result and result.segments:
        logger.info(
            "AssemblyAI fallback/diarization success: %d segments for meeting %s",
            len(result.segments), meeting_id,
        )
    return result


async def _convert_to_wav(audio_path: Path) -> Path:
    """Convert audio to 16kHz mono WAV using ffmpeg (preferred) or pydub fallback."""
    wav_path = audio_path.with_suffix(".wav")

    # Try ffmpeg first (better format support)
    if shutil.which("ffmpeg"):
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", str(audio_path),
            "-ar", "16000", "-ac", "1", "-f", "wav", str(wav_path),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.wait()
        if wav_path.exists():
            return wav_path

    # pydub fallback
    try:
        from pydub import AudioSegment
        audio = AudioSegment.from_file(str(audio_path))
        audio = audio.set_frame_rate(16000).set_channels(1)
        audio.export(str(wav_path), format="wav")
        return wav_path
    except Exception as exc:
        logger.warning("Audio conversion failed (%s), using original file", exc)
        return audio_path  # Try original file as-is


async def _build_speaker_map(meeting_id: str, db: AsyncSession) -> dict:
    """Build {speaker_label → user_name} mapping from DB participants."""
    result = await db.execute(
        select(Participant, User)
        .join(User, Participant.user_id == User.id)
        .where(
            Participant.meeting_id == meeting_id,
            Participant.speaker_label.isnot(None),
        )
    )
    rows = result.all()
    return {p.speaker_label: u.name for p, u in rows}


async def _index_segments(meeting_id: str, transcripts: List[Transcript]) -> None:
    """Async task: add transcript segments to FAISS index."""
    for t in transcripts:
        await rag_service.add_segment(
            meeting_id=meeting_id,
            segment_id=t.id,
            text=t.text,
            speaker_name=t.speaker_name,
            speaker_label=t.speaker_label,
            timestamp=t.timestamp,
        )


def save_pronunciation_audio(user_id: str, audio_bytes: bytes, ext: str = ".wav") -> str:
    """Save pronunciation audio to disk and return the file path."""
    pron_dir = Path(settings.UPLOAD_DIR) / "pronunciations"
    pron_dir.mkdir(parents=True, exist_ok=True)
    path = pron_dir / f"{user_id}{ext}"
    path.write_bytes(audio_bytes)
    return str(path)


async def _get_recent_context(meeting_id: str, db: AsyncSession, limit: int = 15) -> str:
    """Fetch recent transcripts to build coreference context."""
    result = await db.execute(
        select(Transcript)
        .where(Transcript.meeting_id == meeting_id)
        .order_by(Transcript.timestamp.desc())
        .limit(limit)
    )
    transcripts = result.scalars().all()
    if not transcripts:
        return ""
    
    # Chronological order
    lines = []
    for t in reversed(transcripts):
        name = t.speaker_name or t.speaker_label or "Unknown"
        lines.append(f"[{name}]: {t.text}")
    return "\n".join(lines)


def _safe_delete(path: Optional[Path]) -> None:
    try:
        if path and path.exists():
            path.unlink()
    except Exception:
        pass
