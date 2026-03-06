"""
app/models/user.py — User ORM Model
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    email: Mapped[str] = mapped_column(String(256), nullable=False, unique=True, index=True)
    pronunciation_audio_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    # Relationships
    hosted_meetings: Mapped[list["Meeting"]] = relationship(  # noqa: F821
        "Meeting", back_populates="host", foreign_keys="Meeting.host_user_id"
    )
    participations: Mapped[list["Participant"]] = relationship(  # noqa: F821
        "Participant", back_populates="user"
    )

    def __repr__(self) -> str:
        return f"<User id={self.id!r} name={self.name!r} email={self.email!r}>"
