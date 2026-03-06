"""
app/schemas/intelligence.py — AI Intelligence Request/Response Schemas
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel


# ── Summary ───────────────────────────────────────────────────────────────
class SummaryResponse(BaseModel):
    meeting_id: str
    summary: str
    generated_at: datetime
    transcript_segments_count: int


# ── Action Items ──────────────────────────────────────────────────────────
class ActionItemOut(BaseModel):
    id: str
    description: str
    assignee: Optional[str]
    due_date: Optional[str]
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ActionItemsResponse(BaseModel):
    meeting_id: str
    items: List[ActionItemOut]
    total: int


# ── Decisions ─────────────────────────────────────────────────────────────
class DecisionItem(BaseModel):
    decision: str
    context: Optional[str]


class DecisionsResponse(BaseModel):
    meeting_id: str
    decisions: List[DecisionItem]


# ── RAG Chat ──────────────────────────────────────────────────────────────
class ChatRequest(BaseModel):
    question: str
    top_k: int = 5


class ChatSource(BaseModel):
    speaker_name: Optional[str]
    text: str
    timestamp: datetime


class ChatResponse(BaseModel):
    question: str
    answer: str
    sources: List[ChatSource]
    meeting_id: str


# ── Export (MoM) ──────────────────────────────────────────────────────────
class MoMExport(BaseModel):
    meeting_id: str
    title: str
    language: str
    date: str
    duration_minutes: Optional[float]
    participants: List[str]
    summary: str
    action_items: List[ActionItemOut]
    decisions: List[DecisionItem]
    transcript: List[dict]
    exported_at: datetime
