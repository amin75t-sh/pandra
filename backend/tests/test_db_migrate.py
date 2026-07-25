#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression test for the additive column self-heal in `init_db`.

Reproduces the real production incident: a DB created before a model gained new
columns. `create_all()` alone leaves those columns missing on the existing table
(it only creates missing *tables*), so runtime inserts blow up with
"table X has no column Y". `_sync_missing_columns` must ADD the missing columns.
"""
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

# register every model so Base.metadata carries the full, current schema
import backend.app.models.roadmaps      # noqa: F401
import backend.app.models.auth          # noqa: F401
import backend.app.models.tutor         # noqa: F401
import backend.app.models.notification  # noqa: F401
from backend.app.database import _sync_missing_columns


def _mem_engine():
    # StaticPool -> one shared in-memory DB across connections
    return create_engine("sqlite://", connect_args={"check_same_thread": False},
                         poolclass=StaticPool)


def test_sync_adds_columns_missing_from_an_old_table():
    eng = _mem_engine()
    # simulate the OLD tutor_messages: only the pre-suggestion columns
    with eng.begin() as c:
        c.execute(text(
            "CREATE TABLE tutor_messages ("
            " id VARCHAR PRIMARY KEY, session_id VARCHAR, author VARCHAR,"
            " text TEXT, grounding_status VARCHAR, created_at DATETIME)"))

    _sync_missing_columns(eng)

    cols = {c["name"] for c in inspect(eng).get_columns("tutor_messages")}
    assert {"roadmap_suggestion", "roadmap_suggestion_status",
            "linked_roadmap_id"} <= cols
    # and it did not disturb the original columns
    assert {"id", "session_id", "author", "text", "grounding_status",
            "created_at"} <= cols


def test_sync_is_idempotent_and_skips_absent_tables():
    eng = _mem_engine()
    with eng.begin() as c:
        c.execute(text(
            "CREATE TABLE tutor_messages ("
            " id VARCHAR PRIMARY KEY, session_id VARCHAR, author VARCHAR,"
            " text TEXT, grounding_status VARCHAR, created_at DATETIME)"))
    # roadmap_nodes / notifications / etc. simply don't exist here — must be skipped,
    # not error. A second run must be a clean no-op.
    _sync_missing_columns(eng)
    before = {c["name"] for c in inspect(eng).get_columns("tutor_messages")}
    _sync_missing_columns(eng)
    after = {c["name"] for c in inspect(eng).get_columns("tutor_messages")}
    assert before == after
    assert "roadmap_nodes" not in inspect(eng).get_table_names()
