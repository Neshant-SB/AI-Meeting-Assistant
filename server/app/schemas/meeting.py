"""
app/schemas/meeting.py — Meeting Request/Response Pydantic Schemas
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, field_validator


class CreateMeetingRequest(BaseModel):
    title: str
    language: str = "ta-IN"   # BCP-47 language code

    @field_validator("title")
    @classmethod
    def title_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("title cannot be empty")
        return v.strip()

    @field_validator("language")
    @classmethod
    def validate_language(cls, v: str) -> str:
        allowed = {
            "ta-IN", "hi-IN", "en-IN", "te-IN", "kn-IN",
            "ml-IN", "bn-IN", "mr-IN", "gu-IN", "or-IN",
        }
        if v not in allowed:
            raise ValueError(f"language must be one of {allowed}")
        return v


class ParticipantOut(BaseModel):
    user_id: str
    name: str
    email: str
    speaker_label: Optional[str]
    joined_at: datetime
    left_at: Optional[datetime]

    model_config = {"from_attributes": True}


class MeetingResponse(BaseModel):
    id: str
    title: str
    host_user_id: str
    status: str
    language: str
    summary: Optional[str]
    created_at: datetime
    ended_at: Optional[datetime]
    participants: List[ParticipantOut] = []

    model_config = {"from_attributes": True}


class MeetingListItem(BaseModel):
    id: str
    title: str
    status: str
    language: str
    created_at: datetime
    ended_at: Optional[datetime]
    participant_count: int = 0

    model_config = {"from_attributes": True}
