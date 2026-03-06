"""
app/models/transcript.py — Transcript Segment ORM Model
Each row is one diarized STT segment from a speaker in a meeting.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Transcript(Base):
    __tablename__ = "transcripts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    meeting_id: Mapped[str] = mapped_column(
        String(8), ForeignKey("meetings.id"), nullable=False, index=True
    )
    # Diarization label from STT provider (e.g., "SPEAKER_00")
    speaker_label: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Human-readable name resolved via participant mapping
    speaker_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # English translation of text (especially for non-English languages)
    english_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)   # ta-IN, en-IN, etc.
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    chunk_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    # Relationship
    meeting: Mapped["Meeting"] = relationship("Meeting", back_populates="transcripts")  # noqa: F821

    def __repr__(self) -> str:
        return f"<Transcript meeting={self.meeting_id!r} speaker={self.speaker_label!r} len={len(self.text)}>"
