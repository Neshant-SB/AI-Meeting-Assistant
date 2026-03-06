"""
app/db/base.py — SQLAlchemy Declarative Base
All models import this Base to register with Alembic metadata.
"""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
