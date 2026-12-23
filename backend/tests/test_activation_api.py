#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A1/A2 API: client events, display witness dedupe, feedback, internal report."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.routes.auth import get_current_user
from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.tutor_voice  # noqa: F401
import backend.app.models.analytics  # noqa: F401
from backend.app.models.analytics import ActivationFeedback, AnalyticsEvent
from backend.app.models.auth import User
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.services.analytics import activation_report as ar
from backend.app.services.analytics import events as ev
from backend.app.services.analytics.cause_report import (
    build_cause_report, feedback_summary, record_feedback)

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)

SIGNUP = datetime(2026, 12, 1, 10, 0, 0)
START = datetime(2026, 11, 1)
END = datetime(2026, 12, 19)
CUTOFF = datetime(2026, 12, 20)


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture
def db():
    s = _TestSession()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def user(db):
    u = User(id="user-1", phone="+989120000111", created_at=SIGNUP)
    db.add(u)
    db.commit()
    return u


@pytest.fixture
def client(user, monkeypatch):
    monkeypatch.setattr(settings, "ANALYTICS_INTERNAL_TOKEN", "secret")
    app.dependency_overrides[get_db] = lambda: _TestSession()
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _session_msg(db, user_id="user-1"):
    db.add(TutorSession(id="s1", user_id=user_id, subject="ادبیات",
                        created_at=SIGNUP))
    db.add(TutorMessage(id="m-user", session_id="s1", author="user",
                        text="سؤال", created_at=SIGNUP + timedelta(minutes=1)))
    db.add(TutorMessage(id="m-ai", session_id="s1", author="ai",
                        text="پاسخ", grounding_status="grounded",
                        created_at=SIGNUP + timedelta(minutes=2)))
    db.commit()


def test_client_event_rejects_server_only_type(client):
    r = client.post("/api/app/analytics/events",
                    json={"event_type": "answer_completed"})
    assert r.status_code == 403


def test_display_witness_dedupes_and_matches_message(client, db, user):
    _session_msg(db)
    body = {"event_type": "answer_display_completed", "message_id": "m-ai"}
    assert client.post("/api/app/analytics/events", json=body).status_code == 204
    assert client.post("/api/app/analytics/events", json=body).status_code == 204
    rows = db.query(AnalyticsEvent).filter_by(
        event_type="answer_display_completed").all()
    assert len(rows) == 1
    assert rows[0].message_id == "m-ai"
    assert rows[0].session_id == "s1"


def test_display_witness_requires_owned_answer(client, db):
    _session_msg(db)
    # A learner cannot record a sighting against someone else's message.
    other = User(id="user-2", phone="+989120000222", created_at=SIGNUP)
    db.add(other)
    db.commit()
    db.query(TutorSession).filter_by(id="s1").update({"user_id": "user-2"})
    db.commit()
    r = client.post("/api/app/analytics/events",
                    json={"event_type": "answer_display_completed",
                          "message_id": "m-ai"})
    assert r.status_code == 404


def test_got_answer_must_target_an_ai_message(client, db):
    _session_msg(db)
    r = client.post("/api/app/analytics/events",
                    json={"event_type": "got_answer", "message_id": "m-user"})
    assert r.status_code == 403
    r = client.post("/api/app/analytics/events",
                    json={"event_type": "got_answer", "message_id": "m-ai"})
    assert r.status_code == 204
    r = client.post("/api/app/analytics/events",
                    json={"event_type": "got_answer", "message_id": "m-ai"})
    assert r.status_code == 204
    assert db.query(AnalyticsEvent).filter_by(event_type="got_answer").count() == 1


def test_feedback_is_optional_one_per_learner_and_has_no_text_in_summary(client, db):
    r = client.post("/api/app/feedback/after-first-answer",
                    json={"reason": "text_hard", "free_text": "متن درشت بود"})
    assert r.status_code == 200 and r.json()["status"] == "recorded"
    r2 = client.post("/api/app/feedback/after-first-answer",
                     json={"reason": "not_helpful"})
    assert r2.status_code == 200 and r2.json()["status"] == "already_recorded"
    assert db.query(ActivationFeedback).count() == 1
    summary = feedback_summary(db)
    assert summary["responses"] == 1
    assert summary["counts"]["text_hard"] == 1
    assert summary["counts"]["not_helpful"] == 0
    assert "متن درشت" not in str(summary)
    r3 = client.post("/api/app/feedback/after-first-answer",
                     json={"reason": "bogus"})
    assert r3.status_code == 403


def test_internal_report_is_fail_closed_then_read_only(client):
    assert client.get("/internal/analytics/activation-report").status_code == 403
    r = client.get(
        "/internal/analytics/activation-report",
        params={"start": START.isoformat(), "end": END.isoformat(),
                "data_cutoff": CUTOFF.isoformat(), "include_causes": True},
        headers={"X-Internal-Token": "secret"})
    assert r.status_code == 200
    data = r.json()
    assert data["meta"]["report"] == "activation_funnel_v1"
    assert "causes" in data
    assert data["causes"]["hypotheses"]


def test_note_turn_records_server_events_without_display_witness(db, user):
    _session_msg(db)
    db.add(TutorSession(id="s2", user_id=user.id, subject="شیمی",
                        created_at=SIGNUP + timedelta(minutes=10)))
    db.commit()
    ev.note_turn(db, user.id, "s1",
                 {"id": "m-user", "text": "سؤال"},
                 {"id": "m-ai", "text": "پاسخ", "grounding_status": "grounded"},
                 has_previous_answer=False, commit=True)
    assert ev.event_count(db, user.id, "question_accepted") == 1
    assert ev.event_count(db, user.id, "answer_completed") == 1
    assert ev.event_count(db, user.id, "answer_display_completed") == 0
    # A guard refusal is not a real answer.
    ev.note_turn(db, user.id, "s2",
                 {"id": "m-u2", "text": "سؤال دوم"},
                 {"id": "m-a2", "text": "پیدا نشد",
                  "answer_meta": {"grounding_status": "insufficient"}},
                 has_previous_answer=True, commit=True)
    assert ev.event_count(db, user.id, "answer_completed") == 1
    assert ev.event_count(db, user.id, "valid_continuation") == 1


def test_cause_report_picks_largest_drop_with_rejection_criterion(db):
    user = User(id="u1", phone="+989120000999", created_at=SIGNUP)
    db.add(user)
    db.add(TutorSession(id="sc", user_id="u1", subject="ادبیات", created_at=SIGNUP))
    db.add(TutorMessage(id="m1", session_id="sc", author="user", text="سؤال",
                        created_at=SIGNUP + timedelta(minutes=1)))
    db.add(TutorMessage(id="m2", session_id="sc", author="ai", text="پاسخ",
                        grounding_status="grounded",
                        created_at=SIGNUP + timedelta(minutes=2)))
    db.commit()
    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    feedback = {"responses": 0, "counts": {}, "free_text_responses": 0}
    causes = build_cause_report(report, feedback=feedback)
    assert causes["largest_drop_group"] == "answered_no_continuation"
    selected = causes["selected_first_change"]
    assert selected["group"] == "answered_no_continuation"
    assert selected["rejection_criterion_fa"]
    assert selected["proposed_change_fa"]
    for row in causes["hypotheses"]:
        assert {"group", "affected_users", "observed_behavior_fa",
                "interpretation_fa", "evidence_for", "evidence_against",
                "proposed_change_fa", "rejection_criterion_fa"} <= set(row)


def test_feedback_summary_response_rate(db):
    record_feedback(db, "u1", "text_hard")
    summary = feedback_summary(db, asked_count=4)
    assert summary["responses"] == 1
    assert summary["response_rate_pct"] == 25.0
