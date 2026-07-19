"""SQLAlchemy engine, session, declarative base, and schema bootstrap.

SQLite is the default; the engine uses ``check_same_thread=False`` so it works
inside Flask's threaded dev server. Tables are created with
``Base.metadata.create_all`` on startup — no Alembic. ``configure_engine`` lets
tests swap the engine/session to an isolated DB after import.
"""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


def _engine_kwargs(url: str) -> dict:
    if url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    return {}


class Base(DeclarativeBase):
    """Declarative base for every model in :mod:`server.models`."""


# Engine + session factory. Module-level so all routes share one; tests may
# call ``configure_engine`` to rebind them to an isolated DB.
engine: Engine = create_engine(settings.database_url, future=True, **_engine_kwargs(settings.database_url))
SessionLocal: sessionmaker = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True, class_=Session)


def configure_engine(new_engine: Engine) -> None:
    """Rebind the global engine + session factory (tests use this for isolation)."""
    global engine, SessionLocal
    engine = new_engine
    SessionLocal.configure(bind=new_engine)


def get_db():
    """Flask-friendly session factory: yields a session and always closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create all tables. Idempotent — safe to call on every startup.

    ``create_all`` only adds missing *tables*, not missing *columns*. We run a
    tiny in-process migration for the additive columns this codebase has grown
    (e.g. ``chat_messages.session_id`` when upgrading a pre-sessions dev DB),
    so existing local SQLite keeps working without a manual ``rm server.db``.
    """
    # Import for its model-defining side effects before create_all.
    from . import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _additive_migrations(engine)


def _additive_migrations(eng: Engine) -> None:
    """ADD COLUMN for additive schema changes on SQLite (idempotent).

    SQLite supports ``ALTER TABLE … ADD COLUMN`` but not ``IF NOT EXISTS`` and
    errors if the column is already present — so we probe PRAGMA first. Only
    additive (nullable/defaulted) columns are safe this way; no destructive
    migration happens here.
    """
    from sqlalchemy import text

    additive = {
        "chat_messages": ["session_id"],
    }
    with eng.begin() as conn:
        for table, cols in additive.items():
            existing = {
                row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")
            } if _table_exists(conn, table) else set()
            for col in cols:
                if col not in existing:
                    conn.exec_driver_sql(
                        f"ALTER TABLE {table} ADD COLUMN {col} VARCHAR(36) REFERENCES chat_sessions(id) ON DELETE CASCADE"
                    )


def _table_exists(conn, table: str) -> bool:
    row = conn.exec_driver_sql(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=:n",
        {"n": table},
    ).fetchone()
    return row is not None
