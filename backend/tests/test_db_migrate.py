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
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.billing       # noqa: F401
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


def test_sync_adds_bamboo_plan_columns():
    eng = _mem_engine()
    with eng.begin() as c:
        c.execute(text(
            "CREATE TABLE plans (id VARCHAR PRIMARY KEY, key VARCHAR,"
            " title_fa VARCHAR, price_rials INTEGER)"))
        c.execute(text(
            "CREATE TABLE subscriptions (id VARCHAR PRIMARY KEY,"
            " user_id VARCHAR, plan_id VARCHAR, ends_at DATETIME)"))

    _sync_missing_columns(eng)

    insp = inspect(eng)
    plan_cols = {c["name"] for c in insp.get_columns("plans")}
    sub_cols = {c["name"] for c in insp.get_columns("subscriptions")}
    assert {"period_credits", "welcome_credits", "is_featured"} <= plan_cols
    assert "period_credits_snapshot" in sub_cols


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


def test_existing_roadmap_database_gains_evidence_columns_and_tables():
    eng = _mem_engine()
    with eng.begin() as c:
        c.execute(text(
            "CREATE TABLE roadmaps (id VARCHAR PRIMARY KEY, user_request TEXT)"))
        c.execute(text(
            "CREATE TABLE roadmap_nodes ("
            " id VARCHAR PRIMARY KEY, roadmap_id VARCHAR, node_key VARCHAR,"
            " \"order\" INTEGER, header TEXT)"))

    # create_all creates the new evidence tables but leaves the old node table
    # untouched; the additive sync must then supply its missing columns.
    backend.app.models.roadmaps.Base.metadata.create_all(eng)
    _sync_missing_columns(eng)

    tables = set(inspect(eng).get_table_names())
    assert {"roadmap_coverage_snapshots", "roadmap_replacements"} <= tables
    node_columns = {c["name"] for c in inspect(eng).get_columns("roadmap_nodes")}
    assert {
        "canonical_topic",
        "evidence_group_ids",
        "source_chunk_ids",
        "source_scope",
        "coverage_score",
        "coverage_status",
        "coverage_version",
    } <= node_columns


from backend.app.database import _drop_legacy_tutor_session_unique


def _old_tutor_sessions(eng):
    """The pre-multichat table: one conversation per (user, subject)."""
    with eng.begin() as c:
        c.execute(text(
            "CREATE TABLE tutor_sessions ("
            " id VARCHAR(36) NOT NULL PRIMARY KEY, user_id VARCHAR(36),"
            " subject VARCHAR(80), subject_en VARCHAR(40), title VARCHAR(120),"
            " created_at DATETIME, updated_at DATETIME,"
            " CONSTRAINT uq_tutor_session_user_subject UNIQUE (user_id, subject))"))
        c.execute(text(
            "INSERT INTO tutor_sessions (id, user_id, subject, subject_en, title)"
            " VALUES ('s1', 'u1', 'شیمی', 'chemistry', 'شیمی')"))


def test_migration_drops_the_unique_constraint_and_keeps_rows():
    eng = _mem_engine()
    _old_tutor_sessions(eng)

    _drop_legacy_tutor_session_unique(eng)

    # the pre-existing row survived, with its values intact
    with eng.begin() as c:
        row = c.execute(text(
            "SELECT user_id, subject, subject_en, title FROM tutor_sessions"
        )).all()
    assert row == [("u1", "شیمی", "chemistry", "شیمی")]
    # and a SECOND chat of the same subject is now insertable
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO tutor_sessions (id, user_id, subject) "
            "VALUES ('s2', 'u1', 'شیمی')"))
        assert c.execute(text("SELECT COUNT(*) FROM tutor_sessions")).scalar() == 2


def test_migration_is_idempotent_and_skips_a_missing_table():
    eng = _mem_engine()
    # no tutor_sessions at all -> must be a silent no-op, not an error
    _drop_legacy_tutor_session_unique(eng)

    _old_tutor_sessions(eng)
    _drop_legacy_tutor_session_unique(eng)
    ddl_after_first = _table_sql(eng)
    _drop_legacy_tutor_session_unique(eng)
    assert _table_sql(eng) == ddl_after_first
    assert "uq_tutor_session_user_subject" not in ddl_after_first


def _table_sql(eng) -> str:
    with eng.begin() as c:
        return c.execute(text(
            "SELECT sql FROM sqlite_master WHERE type='table' "
            "AND name='tutor_sessions'")).scalar() or ""
