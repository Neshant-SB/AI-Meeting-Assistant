"""
app/services/meeting_manager.py — Meeting State Management

In-memory cache of active meetings + helper DB queries.
Tracks last summary generation time to avoid rate-limiting Groq.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.meeting import Meeting
from app.models.participant import Participant
from app.models.transcript import Transcript
from app.models.action_item import ActionItem

logger = logging.getLogger(__name__)

# Minimum seconds between automatic summary refreshes per meeting
SUMMARY_COOLDOWN_SECONDS = 60


@dataclass
class ActiveMeeting:
    """In-memory state for a currently active meeting."""
    meeting_id: str
    host_user_id: str
    language: str
    participant_count: int = 0
    last_summary_at: Optional[datetime] = None
    pending_chunk_count: int = 0


_active_meetings: Dict[str, ActiveMeeting] = {}
_lock = asyncio.Lock()


# ── Lifecycle ──────────────────────────────────────────────────────────────

async def register_meeting(meeting_id: str, host_user_id: str, language: str) -> ActiveMeeting:
    async with _lock:
        state = ActiveMeeting(
            meeting_id=meeting_id,
            host_user_id=host_user_id,
            language=language,
        )
        _active_meetings[meeting_id] = state
        return state


async def deregister_meeting(meeting_id: str) -> None:
    async with _lock:
        _active_meetings.pop(meeting_id, None)
    # Also clear FAISS index
    from app.services import rag_service
    rag_service.clear_meeting_index(meeting_id)


async def increment_participants(meeting_id: str) -> int:
    async with _lock:
        if meeting_id in _active_meetings:
            _active_meetings[meeting_id].participant_count += 1
            return _active_meetings[meeting_id].participant_count
    return 0


async def decrement_participants(meeting_id: str) -> int:
    async with _lock:
        if meeting_id in _active_meetings:
            count = _active_meetings[meeting_id].participant_count
            _active_meetings[meeting_id].participant_count = max(0, count - 1)
            return _active_meetings[meeting_id].participant_count
    return 0


def get_active_meeting(meeting_id: str) -> Optional[ActiveMeeting]:
    return _active_meetings.get(meeting_id)


def is_active(meeting_id: str) -> bool:
    return meeting_id in _active_meetings


# ── Summary cooldown ───────────────────────────────────────────────────────

def should_regenerate_summary(meeting_id: str) -> bool:
    """Return True if enough time has passed since the last summary generation."""
    m = _active_meetings.get(meeting_id)
    if not m:
        return True
    if not m.last_summary_at:
        return True
    elapsed = (datetime.now(timezone.utc) - m.last_summary_at).total_seconds()
    return elapsed >= SUMMARY_COOLDOWN_SECONDS


def mark_summary_generated(meeting_id: str) -> None:
    m = _active_meetings.get(meeting_id)
    if m:
        m.last_summary_at = datetime.now(timezone.utc)


# ── DB Query Helpers ───────────────────────────────────────────────────────

async def get_meeting_or_404(meeting_id: str, db: AsyncSession) -> Meeting:
    from fastapi import HTTPException
    result = await db.execute(select(Meeting).where(Meeting.id == meeting_id))
    meeting = result.scalar_one_or_none()
    if not meeting:
        raise HTTPException(status_code=404, detail=f"Meeting '{meeting_id}' not found")
    return meeting


async def get_transcript_segments(
    meeting_id: str,
    db: AsyncSession,
    limit: int = 500,
) -> List[Transcript]:
    """Return transcript segments ordered by timestamp."""
    result = await db.execute(
        select(Transcript)
        .where(Transcript.meeting_id == meeting_id)
        .order_by(Transcript.timestamp.asc())
        .limit(limit)
    )
    return result.scalars().all()


async def get_transcript_dicts(meeting_id: str, db: AsyncSession) -> List[dict]:
    """Return transcript segments as plain dicts (for Groq prompts)."""
    segments = await get_transcript_segments(meeting_id, db)
    return [
        {
            "text": s.text,
            "speaker_label": s.speaker_label,
            "speaker_name": s.speaker_name,
            "language": s.language,
            "timestamp": s.timestamp.isoformat(),
        }
        for s in segments
    ]


async def get_participants_with_users(meeting_id: str, db: AsyncSession) -> list:
    """Return participants joined with User info."""
    from app.models.user import User
    result = await db.execute(
        select(Participant, User)
        .join(User, Participant.user_id == User.id)
        .where(Participant.meeting_id == meeting_id)
    )
    return result.all()


async def get_action_items(meeting_id: str, db: AsyncSession) -> List[ActionItem]:
    result = await db.execute(
        select(ActionItem)
        .where(ActionItem.meeting_id == meeting_id)
        .order_by(ActionItem.created_at.asc())
    )
    return result.scalars().all()


async def count_meetings_transcript_segments(meeting_id: str, db: AsyncSession) -> int:
    result = await db.execute(
        select(func.count()).select_from(Transcript).where(Transcript.meeting_id == meeting_id)
    )
    return result.scalar() or 0
