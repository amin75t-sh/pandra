#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy 2.x engine/session. SQLite for local dev, PostgreSQL via DATABASE_URL."""
import logging
import os
from sqlalchemy import create_engine, inspect as sa_inspect, text as sa_text
from sqlalchemy.orm import DeclarativeBase, sessionmaker, Session
from backend.app.config import settings

log = logging.getLogger("database")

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

def _sync_missing_columns(bind) -> None:
    """Additive self-heal for a schema-less (no-Alembic) project.

    `create_all()` creates missing *tables* but never alters *existing* ones, so
    adding a column to a model silently diverges from any pre-existing DB and
    inserts then fail at runtime (e.g. "table tutor_messages has no column named
    roadmap_suggestion"). This walks every model table already on disk and issues
    `ALTER TABLE ADD COLUMN` for any column the model has but the table lacks.

    Strictly additive & nullable: it never drops, retypes, or adds NOT NULL (the
    emitted DDL carries only the type, so the column is nullable — safe to add to
    a populated table on both SQLite and PostgreSQL). Idempotent no-op once in sync.
    """
    insp = sa_inspect(bind)
    existing_tables = set(insp.get_table_names())
    with bind.begin() as conn:
        for table in Base.metadata.tables.values():
            if table.name not in existing_tables:
                continue  # brand-new table — create_all() already built it in full
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                coltype = col.type.compile(dialect=bind.dialect)
                conn.execute(sa_text(
                    f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {coltype}'))
                log.warning("init_db: added missing column %s.%s (%s)",
                            table.name, col.name, coltype)


def init_db() -> None:
    """Create tables, then additively sync any columns added to models since the
    DB was first created. (Project has no Alembic; create_all is the dev pattern.)"""
    import backend.app.models.roadmaps  # noqa: F401  ensure models are registered
    import backend.app.models.auth      # noqa: F401  users / otp codes / auth tokens
    import backend.app.models.tutor     # noqa: F401  tutor sessions / messages
    import backend.app.models.notification  # noqa: F401  notifications
    import backend.app.models.progress  # noqa: F401  user_progress / xp_events / badges
    import backend.app.models.account   # noqa: F401  settings / focus sessions / quiz results
    import backend.app.models.adaptive_learning  # noqa: F401  adaptive learning sessions
    Base.metadata.create_all(bind=engine)
    _sync_missing_columns(engine)

def get_db() -> Session:
    """FastAPI dependency yielding a session and always closing it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
