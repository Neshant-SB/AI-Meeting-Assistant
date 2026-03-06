"""Add english_text column to transcripts table

Revision ID: 0002_add_english_text
Revises: 0001_initial
Create Date: 2026-03-06 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0002_add_english_text'
down_revision = '0001_initial'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add english_text column to transcripts table
    op.add_column('transcripts', sa.Column('english_text', sa.Text(), nullable=True))


def downgrade() -> None:
    # Remove english_text column from transcripts table
    op.drop_column('transcripts', 'english_text')
