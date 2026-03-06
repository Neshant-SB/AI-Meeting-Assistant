"""
app/schemas/audio.py — Audio Upload Schemas
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class AudioUploadResponse(BaseModel):
    chunk_index: int
    meeting_id: str
    status: str  # "queued" | "processing" | "done" | "error"
    message: str


class TranscriptSegmentOut(BaseModel):
    id: str
    meeting_id: str
    speaker_label: Optional[str]
    speaker_name: Optional[str]
    text: str
    english_text: Optional[str]
    language: Optional[str]
    confidence: Optional[float]
    chunk_index: Optional[int]
    timestamp: datetime

    model_config = {"from_attributes": True}
