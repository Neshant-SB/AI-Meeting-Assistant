"""
app/api/websocket.py — Real-time WebSocket Route
WS /ws/{meeting_id}?token=<JWT>

Clients connect to receive live:
- transcript_segment events
- summary_update events
- action_items_update events
- participant_joined / participant_left events
- meeting_ended events
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_token
from app.core.websocket_manager import ws_manager
from app.db.session import get_db
from app.services import meeting_manager

logger = logging.getLogger(__name__)
router = APIRouter(tags=["WebSocket"])


@router.websocket("/ws/{meeting_id}")
async def websocket_endpoint(
    websocket: WebSocket,
    meeting_id: str,
    token: str = Query(..., description="JWT access token"),
    db: AsyncSession = Depends(get_db),
):
    """
    WebSocket endpoint for real-time meeting updates.
    Authenticate via `?token=<JWT>` query parameter.
    """
    meeting_id = meeting_id.upper()

    # ── Authentication ────────────────────────────────────────────────────
    try:
        payload = decode_token(token)
        user_id = payload.get("sub")
        if not user_id:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return
    except Exception:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    # ── Meeting validation ─────────────────────────────────────────────────
    try:
        meeting = await meeting_manager.get_meeting_or_404(meeting_id, db)
    except Exception:
        await websocket.close(code=4004)
        return

    if not meeting.is_active:
        await websocket.close(code=4010)
        return

    # ── Connect ────────────────────────────────────────────────────────────
    await ws_manager.connect(websocket, meeting_id)
    logger.info("WS client connected: user=%s meeting=%s", user_id, meeting_id)

    # Send welcome message with current meeting state
    await ws_manager.send_to_socket(
        websocket,
        "connected",
        {
            "meeting_id": meeting_id,
            "title": meeting.title,
            "language": meeting.language,
            "summary": meeting.summary,
            "active_connections": ws_manager.count(meeting_id),
        },
    )

    try:
        # Keep connection alive — listen for client messages (ping / updates)
        while True:
            try:
                raw = await websocket.receive_text()
                data = json.loads(raw)
                event = data.get("event", "")

                if event == "ping":
                    await ws_manager.send_to_socket(websocket, "pong", {})

                elif event == "speaker_label_update":
                    # Client maps a diarization label to a user name
                    speaker_label = data.get("speaker_label")
                    speaker_name = data.get("speaker_name")
                    if speaker_label and speaker_name:
                        await _handle_speaker_mapping(
                            meeting_id, user_id, speaker_label, speaker_name, db
                        )

            except (json.JSONDecodeError, KeyError):
                pass  # Ignore malformed messages

    except WebSocketDisconnect:
        logger.info("WS client disconnected: user=%s meeting=%s", user_id, meeting_id)
    except Exception as exc:
        logger.error("WS error for meeting=%s: %s", meeting_id, exc)
    finally:
        await ws_manager.disconnect(websocket, meeting_id)
        await meeting_manager.decrement_participants(meeting_id)

        # Notify others that this participant left
        from app.models.user import User as UserModel
        from sqlalchemy import select
        result = await db.execute(select(UserModel).where(UserModel.id == user_id))
        user = result.scalar_one_or_none()
        if user:
            await ws_manager.broadcast_participant_event(
                meeting_id,
                "participant_left",
                {"user_id": user_id, "name": user.name},
            )


async def _handle_speaker_mapping(
    meeting_id: str,
    user_id: str,
    speaker_label: str,
    speaker_name: str,
    db: AsyncSession,
) -> None:
    """Update speaker_label on participant and backfill transcript speaker_names."""
    from sqlalchemy import select, update
    from app.models.participant import Participant
    from app.models.transcript import Transcript

    # Update participant record
    await db.execute(
        update(Participant)
        .where(
            Participant.meeting_id == meeting_id,
            Participant.user_id == user_id,
        )
        .values(speaker_label=speaker_label)
    )

    # Backfill existing transcript segments that match this speaker_label
    await db.execute(
        update(Transcript)
        .where(
            Transcript.meeting_id == meeting_id,
            Transcript.speaker_label == speaker_label,
        )
        .values(speaker_name=speaker_name)
    )

    await db.commit()
    logger.info(
        "Speaker mapping updated: %s → %s in meeting %s",
        speaker_label, speaker_name, meeting_id,
    )

    # Notify all clients of the speaker mapping
    await ws_manager.broadcast_to_meeting(
        meeting_id,
        "speaker_mapped",
        {"speaker_label": speaker_label, "speaker_name": speaker_name},
    )
