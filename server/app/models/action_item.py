"""
app/models/action_item.py — Action Item ORM Model
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ActionItem(Base):
    __tablename__ = "action_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    meeting_id: Mapped[str] = mapped_column(
        String(8), ForeignKey("meetings.id"), nullable=False, index=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    assignee: Mapped[str | None] = mapped_column(String(128), nullable=True)
    due_date: Mapped[str | None] = mapped_column(String(64), nullable=True)  # ISO date string
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open")  # open | done
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    # Relationship
    meeting: Mapped["Meeting"] = relationship("Meeting", back_populates="action_items")  # noqa: F821

    def __repr__(self) -> str:
        return f"<ActionItem meeting={self.meeting_id!r} assignee={self.assignee!r}>"
