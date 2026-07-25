#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy 2.x engine/session. SQLite for local dev, PostgreSQL via DATABASE_URL."""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker, Session
from backend.app.config import settings

_connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}

# for a file-based sqlite URL, make sure the parent directory exists
if settings.DATABASE_URL.startswith("sqlite") and ":memory:" not in settings.DATABASE_URL:
    _db_path = settings.DATABASE_URL.split("sqlite:///", 1)[-1]
    _parent = os.path.dirname(os.path.abspath(_db_path))
    os.makedirs(_parent, exist_ok=True)

engine = create_engine(settings.DATABASE_URL, connect_args=_connect_args, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

class Base(DeclarativeBase):
    pass

def init_db() -> None:
    """Create tables. (Project has no Alembic; create_all is the dev pattern.)"""
    import backend.app.models.roadmaps  # noqa: F401  ensure models are registered
    import backend.app.models.auth      # noqa: F401  users / otp codes / auth tokens
    import backend.app.models.tutor     # noqa: F401  tutor sessions / messages
    import backend.app.models.notification  # noqa: F401  notifications
    Base.metadata.create_all(bind=engine)

def get_db() -> Session:
    """FastAPI dependency yielding a session and always closing it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
