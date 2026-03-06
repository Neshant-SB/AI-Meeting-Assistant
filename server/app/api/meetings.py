"""
app/api/meetings.py — Meeting Management Routes
POST  /meetings/create
POST  /meetings/join/{meeting_id}
GET   /meetings/{meeting_id}
POST  /meetings/{meeting_id}/end
GET   /meetings/
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import get_current_user
from app.core.websocket_manager import ws_manager
from app.db.session import get_db
from app.models.meeting import Meeting
from app.models.participant import Participant
from app.models.user import User
from app.schemas.meeting import (
    CreateMeetingRequest,
    MeetingListItem,
    MeetingResponse,
    ParticipantOut,
)
from app.services import meeting_manager

logger = logging.getLogger(__name__)
settings = get_settings()
router = APIRouter(prefix="/meetings", tags=["Meetings"])


@router.post("/create", response_model=MeetingResponse, status_code=status.HTTP_201_CREATED)
async def create_meeting(
    payload: CreateMeetingRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new meeting. Only authenticated users can create meetings."""
    # Generate a unique meeting ID (retry up to 5 times on collision)
    for _ in range(5):
        meeting = Meeting(
            title=payload.title,
            host_user_id=current_user.id,
            language=payload.language,
        )
        db.add(meeting)
        try:
            await db.flush()
            break
        except Exception:
            await db.rollback()
            continue

    # Add host as first participant
    participant = Participant(
        meeting_id=meeting.id,
        user_id=current_user.id,
    )
    db.add(participant)
    await db.commit()
    await db.refresh(meeting)

    # Register in active meeting state
    await meeting_manager.register_meeting(
        meeting_id=meeting.id,
        host_user_id=current_user.id,
        language=payload.language,
    )

    logger.info("Meeting created: %s by %s", meeting.id, current_user.name)
    return _meeting_to_response(meeting, [_participant_out(participant, current_user)])


@router.post("/join/{meeting_id}", response_model=MeetingResponse)
async def join_meeting(
    meeting_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Join an existing active meeting."""
    meeting = await meeting_manager.get_meeting_or_404(meeting_id.upper(), db)

    if not meeting.is_active:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This meeting has ended",
        )

    # Check participant limit
    result = await db.execute(
        select(Participant).where(Participant.meeting_id == meeting.id)
    )
    existing_participants = result.scalars().all()

    if len(existing_participants) >= settings.MAX_PARTICIPANTS_PER_MEETING:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Meeting is full",
        )

    # Check if already a participant
    already_joined = any(p.user_id == current_user.id for p in existing_participants)
    if not already_joined:
        new_participant = Participant(
            meeting_id=meeting.id,
            user_id=current_user.id,
        )
        db.add(new_participant)
        await db.commit()
        existing_participants.append(new_participant)

    await meeting_manager.increment_participants(meeting.id)

    # Notify other participants via WebSocket
    await ws_manager.broadcast_participant_event(
        meeting.id,
        "participant_joined",
        {"user_id": current_user.id, "name": current_user.name},
    )

    logger.info("User %s joined meeting %s", current_user.name, meeting.id)

    # Build response with full participant info
    participants_out = await _build_participants_response(meeting.id, db)
    return _meeting_to_response(meeting, participants_out)


@router.get("/{meeting_id}", response_model=MeetingResponse)
async def get_meeting(
    meeting_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get meeting details including current participants."""
    meeting = await meeting_manager.get_meeting_or_404(meeting_id.upper(), db)
    participants_out = await _build_participants_response(meeting.id, db)
    return _meeting_to_response(meeting, participants_out)


@router.post("/{meeting_id}/end", status_code=status.HTTP_200_OK)
async def end_meeting(
    meeting_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """End a meeting. Only the host can end a meeting."""
    meeting = await meeting_manager.get_meeting_or_404(meeting_id.upper(), db)

    if meeting.host_user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the meeting host can end the meeting",
        )

    if not meeting.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Meeting already ended")

    meeting.status = "ended"
    meeting.ended_at = datetime.now(timezone.utc)
    await db.commit()

    # Deregister from active state
    await meeting_manager.deregister_meeting(meeting.id)

    # Notify all connected clients
    await ws_manager.broadcast_meeting_ended(meeting.id)

    logger.info("Meeting %s ended by host %s", meeting.id, current_user.name)
    return {"meeting_id": meeting.id, "status": "ended", "ended_at": meeting.ended_at.isoformat()}


@router.get("/", response_model=list[MeetingListItem])
async def list_my_meetings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all meetings the current user has participated in."""
    result = await db.execute(
        select(Meeting)
        .join(Participant, Participant.meeting_id == Meeting.id)
        .where(Participant.user_id == current_user.id)
        .order_by(Meeting.created_at.desc())
        .limit(50)
    )
    meetings = result.scalars().all()

    items = []
    for m in meetings:
        count_result = await db.execute(
            select(Participant).where(Participant.meeting_id == m.id)
        )
        count = len(count_result.scalars().all())
        items.append(MeetingListItem(
            id=m.id,
            title=m.title,
            status=m.status,
            language=m.language,
            created_at=m.created_at,
            ended_at=m.ended_at,
            participant_count=count,
        ))

    return items


# ── Helpers ────────────────────────────────────────────────────────────────

def _meeting_to_response(meeting: Meeting, participants: list) -> MeetingResponse:
    return MeetingResponse(
        id=meeting.id,
        title=meeting.title,
        host_user_id=meeting.host_user_id,
        status=meeting.status,
        language=meeting.language,
        summary=meeting.summary,
        created_at=meeting.created_at,
        ended_at=meeting.ended_at,
        participants=participants,
    )


def _participant_out(participant: Participant, user: User) -> ParticipantOut:
    return ParticipantOut(
        user_id=user.id,
        name=user.name,
        email=user.email,
        speaker_label=participant.speaker_label,
        joined_at=participant.joined_at,
        left_at=participant.left_at,
    )


async def _build_participants_response(meeting_id: str, db: AsyncSession) -> list:
    rows = await meeting_manager.get_participants_with_users(meeting_id, db)
    return [_participant_out(p, u) for p, u in rows]
