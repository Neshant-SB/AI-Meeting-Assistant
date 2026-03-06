"""
app/models/meeting.py — Meeting ORM Model
"""
from __future__ import annotations

import random
import string
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _generate_meeting_id(length: int = 8) -> str:
    """Generate a human-readable uppercase meeting code."""
    chars = string.ascii_uppercase + string.digits
    # Remove ambiguous chars (0, O, 1, I, L)
    chars = chars.translate(str.maketrans("", "", "01ILO"))
    return "".join(random.choices(chars, k=length))


class Meeting(Base):
    __tablename__ = "meetings"

    id: Mapped[str] = mapped_column(
        String(8), primary_key=True, default=_generate_meeting_id
    )
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    host_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")  # active | ended
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="ta-IN")
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    host: Mapped["User"] = relationship(  # noqa: F821
        "User", back_populates="hosted_meetings", foreign_keys=[host_user_id]
    )
    participants: Mapped[list["Participant"]] = relationship(  # noqa: F821
        "Participant", back_populates="meeting", cascade="all, delete-orphan"
    )
    transcripts: Mapped[list["Transcript"]] = relationship(  # noqa: F821
        "Transcript", back_populates="meeting", cascade="all, delete-orphan"
    )
    action_items: Mapped[list["ActionItem"]] = relationship(  # noqa: F821
        "ActionItem", back_populates="meeting", cascade="all, delete-orphan"
    )

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    def __repr__(self) -> str:
        return f"<Meeting id={self.id!r} title={self.title!r} status={self.status!r}>"
