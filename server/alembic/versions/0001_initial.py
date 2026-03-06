"""Initial schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-03-06 00:30:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # users
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("email", sa.String(256), nullable=False, unique=True),
        sa.Column("pronunciation_audio_path", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    # meetings
    op.create_table(
        "meetings",
        sa.Column("id", sa.String(8), primary_key=True),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("host_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, default="active"),
        sa.Column("language", sa.String(16), nullable=False, default="ta-IN"),
        sa.Column("summary", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
    )

    # participants
    op.create_table(
        "participants",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("meeting_id", sa.String(8), sa.ForeignKey("meetings.id"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("speaker_label", sa.String(32), nullable=True),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
    )

    # transcripts
    op.create_table(
        "transcripts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("meeting_id", sa.String(8), sa.ForeignKey("meetings.id"), nullable=False),
        sa.Column("speaker_label", sa.String(32), nullable=True),
        sa.Column("speaker_name", sa.String(128), nullable=True),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("language", sa.String(16), nullable=True),
        sa.Column("confidence", sa.Float, nullable=True),
        sa.Column("chunk_index", sa.Integer, nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
    )

    # action_items
    op.create_table(
        "action_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("meeting_id", sa.String(8), sa.ForeignKey("meetings.id"), nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("assignee", sa.String(128), nullable=True),
        sa.Column("due_date", sa.String(64), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("action_items")
    op.drop_table("transcripts")
    op.drop_table("participants")
    op.drop_table("meetings")
    op.drop_table("users")
