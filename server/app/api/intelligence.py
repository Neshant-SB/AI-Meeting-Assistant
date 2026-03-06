"""
app/api/intelligence.py — AI Intelligence Routes
GET  /meeting/{meeting_id}/summary
GET  /meeting/{meeting_id}/actions
GET  /meeting/{meeting_id}/decisions
POST /meeting/{meeting_id}/chat
GET  /meeting/{meeting_id}/transcript
GET  /meeting/{meeting_id}/export
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.session import get_db
from app.models.action_item import ActionItem
from app.models.meeting import Meeting
from app.models.user import User
from app.schemas.audio import TranscriptSegmentOut
from app.schemas.intelligence import (
    ActionItemOut,
    ActionItemsResponse,
    ChatRequest,
    ChatResponse,
    ChatSource,
    DecisionItem,
    DecisionsResponse,
    MoMExport,
    SummaryResponse,
)
from app.services import groq_client, meeting_manager, rag_service
from app.services import email_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/meeting", tags=["Intelligence"])


# ── Meeting auth helper ─────────────────────────────────────────────────────

async def _get_meeting_for_user(
    meeting_id: str, current_user: User, db: AsyncSession
) -> Meeting:
    """Validate meeting exists and user is a participant."""
    from app.models.participant import Participant

    meeting = await meeting_manager.get_meeting_or_404(meeting_id.upper(), db)

    result = await db.execute(
        select(Participant).where(
            Participant.meeting_id == meeting.id,
            Participant.user_id == current_user.id,
        )
    )
    if not result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a participant of this meeting",
        )
    return meeting


# ── Summary ────────────────────────────────────────────────────────────────

@router.get("/{meeting_id}/summary", response_model=SummaryResponse)
async def get_summary(
    meeting_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the latest meeting summary. Regenerates if stale."""
    meeting = await _get_meeting_for_user(meeting_id, current_user, db)

    # Return cached summary immediately
    existing_summary = meeting.summary or ""
    count = await meeting_manager.count_meetings_transcript_segments(meeting.id, db)

    # Trigger background refresh if needed
    if meeting_manager.should_regenerate_summary(meeting.id) and count > 0:
        background_tasks.add_task(
            _refresh_summary_task, meeting_id=meeting.id, title=meeting.title
        )

    return SummaryResponse(
        meeting_id=meeting.id,
        summary=existing_summary or "Summary is being generated…",
        generated_at=datetime.now(timezone.utc),
        transcript_segments_count=count,
    )


async def _refresh_summary_task(meeting_id: str, title: str) -> None:
    from app.db.session import AsyncSessionLocal
    from app.core.websocket_manager import ws_manager

    async with AsyncSessionLocal() as db:
        transcript_dicts = await meeting_manager.get_transcript_dicts(meeting_id, db)
        if not transcript_dicts:
            return
            
        doc_names = rag_service.get_document_names(meeting_id)
        doc_context = ", ".join(doc_names) if doc_names else ""
        
        summary = await groq_client.generate_summary(transcript_dicts, title, document_context=doc_context)
        result = await db.execute(select(Meeting).where(Meeting.id == meeting_id))
        meeting = result.scalar_one_or_none()
        if meeting:
            meeting.summary = summary
            await db.commit()
        meeting_manager.mark_summary_generated(meeting_id)
        await ws_manager.broadcast_summary_update(meeting_id, summary)


# ── Action Items ───────────────────────────────────────────────────────────

@router.get("/{meeting_id}/actions", response_model=ActionItemsResponse)
async def get_action_items(
    meeting_id: str,
    regenerate: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get action items for a meeting. Pass ?regenerate=true to re-extract from transcript."""
    meeting = await _get_meeting_for_user(meeting_id, current_user, db)

    if regenerate:
        transcript_dicts = await meeting_manager.get_transcript_dicts(meeting.id, db)
        doc_names = rag_service.get_document_names(meeting.id)
        doc_context = ", ".join(doc_names) if doc_names else ""
        extracted = await groq_client.extract_action_items(transcript_dicts, document_context=doc_context)

        # Persist new action items (clear existing first)
        existing = await meeting_manager.get_action_items(meeting.id, db)
        for item in existing:
            await db.delete(item)
        await db.flush()

        for item_data in extracted:
            action = ActionItem(
                meeting_id=meeting.id,
                description=item_data.get("description", ""),
                assignee=item_data.get("assignee"),
                due_date=item_data.get("due_date"),
            )
            db.add(action)
        await db.commit()

    items = await meeting_manager.get_action_items(meeting.id, db)
    
    # Auto-regenerate if empty but we have transcripts
    if not items and not regenerate:
        count_raw = await meeting_manager.count_meetings_transcript_segments(meeting.id, db)
        count: int = count_raw if count_raw is not None else 0
        if count > 0:
            # We don't have BackgroundTasks injected here properly since it's an optional parameter.
            # However, for simplicity and immediate feedback, we will do a fast inline extraction if none exist.
            # In a heavy load app, this should be pushed to background.
            transcript_dicts = await meeting_manager.get_transcript_dicts(meeting.id, db)
            doc_names = rag_service.get_document_names(meeting.id)
            doc_context = ", ".join(doc_names) if doc_names else ""
            extracted = await groq_client.extract_action_items(transcript_dicts, document_context=doc_context)
            if extracted:
                for item_data in extracted:
                    action = ActionItem(
                        meeting_id=meeting.id,
                        description=str(item_data.get("description", "")),
                        assignee=item_data.get("assignee"), # type: ignore
                        due_date=item_data.get("due_date"), # type: ignore
                    )
                    db.add(action)
                await db.commit()
                items = await meeting_manager.get_action_items(meeting.id, db)

    items_out = [ActionItemOut.model_validate(i) for i in items]
    return ActionItemsResponse(meeting_id=meeting.id, items=items_out, total=len(items_out))


@router.put("/{meeting_id}/actions/{action_id}", response_model=ActionItemOut)
async def update_action_item(
    meeting_id: str,
    action_id: int,
    payload: dict,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update the status of an action item."""
    meeting = await _get_meeting_for_user(meeting_id, current_user, db)
    
    result = await db.execute(select(ActionItem).where(
        ActionItem.id == action_id, 
        ActionItem.meeting_id == meeting.id
    ))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Action item not found")
        
    status = payload.get("status")
    if status in ["pending", "done"]:
        item.status = status
        await db.commit()
        await db.refresh(item)
        
    return ActionItemOut.model_validate(item)


# ── Decisions ──────────────────────────────────────────────────────────────

@router.get("/{meeting_id}/decisions", response_model=DecisionsResponse)
async def get_decisions(
    meeting_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Extract and return key decisions from the meeting transcript."""
    meeting = await _get_meeting_for_user(meeting_id, current_user, db)
    transcript_dicts = await meeting_manager.get_transcript_dicts(meeting.id, db)
    doc_names = rag_service.get_document_names(meeting.id)
    doc_context = ", ".join(doc_names) if doc_names else ""
    decisions_raw = await groq_client.extract_decisions(transcript_dicts, document_context=doc_context)
    decisions = [DecisionItem(**d) for d in decisions_raw]
    return DecisionsResponse(meeting_id=meeting.id, decisions=decisions)


# ── RAG Chat ───────────────────────────────────────────────────────────────

@router.post("/{meeting_id}/chat", response_model=ChatResponse)
async def chat_with_meeting(
    meeting_id: str,
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Ask a question about the meeting. Uses RAG over the transcript."""
    meeting = await _get_meeting_for_user(meeting_id, current_user, db)

    # Retrieve relevant segments via FAISS
    retrieved = await rag_service.search(
        meeting_id=meeting.id,
        query=payload.question,
        top_k=payload.top_k,
    )

    if not retrieved:
        # Fallback: use latest segments
        segments = await meeting_manager.get_transcript_segments(meeting.id, db, limit=20)
        context_dicts = [
            {"text": s.text, "speaker_name": s.speaker_name, "timestamp": s.timestamp.isoformat()}
            for s in segments
        ]
        sources = [
            ChatSource(speaker_name=s.speaker_name, text=s.text, timestamp=s.timestamp)
            for s in segments[:5]
        ]
    else:
        context_dicts = [
            {"text": seg.text, "speaker_name": seg.speaker_name, "timestamp": seg.timestamp.isoformat()}
            for seg in retrieved
        ]
        sources = [
            ChatSource(
                speaker_name=seg.speaker_name,
                text=seg.text,
                timestamp=seg.timestamp,
            )
            for seg in retrieved
        ]

    answer = await groq_client.answer_question(
        question=payload.question,
        context_segments=context_dicts,
        meeting_title=meeting.title,
    )

    return ChatResponse(
        question=payload.question,
        answer=answer,
        sources=sources,
        meeting_id=meeting.id,
    )


# ── Transcript ─────────────────────────────────────────────────────────────

@router.get("/{meeting_id}/transcript", response_model=List[TranscriptSegmentOut])
async def get_transcript(
    meeting_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return the full ordered transcript for a meeting."""
    meeting = await _get_meeting_for_user(meeting_id, current_user, db)
    segments = await meeting_manager.get_transcript_segments(meeting.id, db, limit=1000)
    return [TranscriptSegmentOut.model_validate(s) for s in segments]


# ── MoM Export ─────────────────────────────────────────────────────────────

@router.get("/{meeting_id}/export", response_model=MoMExport)
async def export_mom(
    meeting_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Export the full Minutes of Meeting (MoM) as structured JSON."""
    meeting = await _get_meeting_for_user(meeting_id, current_user, db)

    # Participants
    rows = await meeting_manager.get_participants_with_users(meeting.id, db)
    participant_names = list({u.name for _, u in rows})

    # Transcript
    segments = await meeting_manager.get_transcript_segments(meeting.id, db, limit=1000)
    transcript_list = [
        {
            "speaker": s.speaker_name or s.speaker_label or "Unknown",
            "text": s.text,
            "language": s.language,
            "timestamp": s.timestamp.isoformat(),
        }
        for s in segments
    ]

    # Action items
    action_items = await meeting_manager.get_action_items(meeting.id, db)
    action_items_out = [ActionItemOut.model_validate(i) for i in action_items]

    # Decisions (re-extract on export)
    transcript_dicts = [
        {"text": s["text"], "speaker_name": s["speaker"]} for s in transcript_list
    ]
    decisions_raw = await groq_client.extract_decisions(transcript_dicts)
    decisions = [DecisionItem(**d) for d in decisions_raw]

    # Duration
    duration_minutes = None
    if meeting.ended_at:
        duration_minutes = (meeting.ended_at - meeting.created_at).total_seconds() / 60

    return MoMExport(
        meeting_id=meeting.id,
        title=meeting.title,
        language=meeting.language,
        date=meeting.created_at.strftime("%Y-%m-%d"),
        duration_minutes=duration_minutes,
        participants=participant_names,
        summary=meeting.summary or "No summary available.",
        action_items=action_items_out,
        decisions=decisions,
        transcript=transcript_list,
        exported_at=datetime.now(timezone.utc),
    )


# ── Send MoM Email ────────────────────────────────────────────────────────

from app.schemas.intelligence import SendMomRequest

@router.post("/{meeting_id}/send-mom")
async def send_mom_email(
    meeting_id: str,
    background_tasks: BackgroundTasks,
    payload: SendMomRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Send the full Minutes of Meeting to all participants or custom emails via email."""
    meeting = await _get_meeting_for_user(meeting_id, current_user, db)

    # Collect all participants' emails
    rows = await meeting_manager.get_participants_with_users(meeting.id, db)
    
    if payload and payload.custom_emails:
        recipient_emails = [e.strip() for e in payload.custom_emails.split(",") if e.strip()]
    else:
        recipient_emails = [u.email for _, u in rows if u.email]
    if not recipient_emails:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No participant emails found for this meeting.",
        )

    # Build MoM data (same as export endpoint)
    participant_names = list({u.name for _, u in rows})
    segments = await meeting_manager.get_transcript_segments(meeting.id, db, limit=1000)
    transcript_list = [
        {"speaker": s.speaker_name or s.speaker_label or "Unknown", "text": s.text}
        for s in segments
    ]
    action_items = await meeting_manager.get_action_items(meeting.id, db)

    duration_minutes = None
    if meeting.ended_at:
        duration_minutes = (meeting.ended_at - meeting.created_at).total_seconds() / 60

    mom_dict = {
        "meeting_id": meeting.id,
        "title": meeting.title,
        "language": meeting.language,
        "date": meeting.created_at.strftime("%Y-%m-%d"),
        "duration_minutes": duration_minutes,
        "participants": participant_names,
        "summary": meeting.summary or "No summary available.",
        "action_items": [{
            "description": i.description,
            "assignee": i.assignee,
            "due_date": i.due_date,
        } for i in action_items],
        "decisions": [],
    }

    # Send in background so the API responds immediately
    def _do_send():
        result = email_service.send_mom_email(recipient_emails, mom_dict)
        logger.info(
            "MoM email result: sent=%s failed=%s error=%s",
            result["sent"], result["failed"], result["error"],
        )

    background_tasks.add_task(_do_send)

    return {
        "status": "queued",
        "message": f"MoM email is being sent to {len(recipient_emails)} participant(s).",
        "recipients": recipient_emails,
    }

