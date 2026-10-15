#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the roadmap-suggestion lifecycle on tutor messages.

Covers: persistence on send, accept (with mocked background build), decline,
cross-user 404, retry from failed, list_messages rehydrates status.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models.tutor import TutorMessage
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services import roadmap_suggestion_service as rss_mod
import backend.app.models.tutor      # noqa: F401  register models
import backend.app.models.auth       # noqa: F401
import backend.app.models.roadmaps   # noqa: F401
import backend.app.models.notification  # noqa: F401


_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False, future=True)


class _TestSession:
    def __init__(self):
        self._s = _Session()
    def __getattr__(self, name):
        return getattr(self._s, name)
    def close(self):
        self._s.close()


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    app.dependency_overrides[get_db] = lambda: _TestSession()
    # make the background build SYNCHRONOUS so we can assert its effect
    monkeypatch.setattr(
        rss_mod.RoadmapSuggestionService, "_build_roadmap",
        lambda self, mid, uid, title, subject: _fake_build(mid, uid, title))
    yield
    app.dependency_overrides.clear()


BUILT = []


def _fake_plan(user_request, role="student", selected_book=None, selected_grade=None):
    return {
        "type": "roadmap_structure",
        "user_request": user_request,
        "roadmap_title": user_request,
        "roadmap_summary": "",
        "level": "beginner",
        "next_action_label": "شروع",
        "nodes": [{"order": 1, "id": "node_1", "header": "مفهوم",
                   "estimated_difficulty": "easy", "filters": {}}],
    }


def _fake_build(mid, uid, title):
    """Inline replacement for the real background build — opens a session and
    flips the message to 'created' so we can assert persistence."""
    BUILT.append((mid, title))
    db = _Session()
    try:
        TutorRepository(db).set_roadmap_suggestion_status(mid, "created",
                                                          linked_roadmap_id="fake-rm-1")
        db.commit()
    finally:
        db.close()


def test_tutor_roadmap_request_keeps_subject_without_implicit_book_pin():
    request = rss_mod.RoadmapSuggestionService._roadmap_request(
        title="موازنهٔ معادله‌ها", subject="شیمی", user_id="user-1")

    assert request.metadata["subject"] == "شیمی"
    assert request.selected_book is None
    assert request.selected_grade is None
    assert request.user_id == "user-1"


def _login(phone="09123456789"):
    client = TestClient(app)
    r = client.post("/api/auth/request-otp", json={"phone": phone})
    code = r.json()["dev_code"]
    r = client.post("/api/auth/verify-otp", json={"phone": phone, "code": str(code)})
    return r.json()["token"], client


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _send_worthy(client, token, session_id):
    """Send a chat message whose (mocked) reply is roadmap-worthy."""
    from backend.app.services import tutor_rag_service as trs
    def _events(self, subject, text, **_kw):
        return (
            {"grounding_status": "grounded", "sources": [],
             "roadmap_worthy": True, "roadmap_title": "موازنهٔ معادله‌ها",
             "roadmap_closing_line": "می‌خوای نقشه راه بسازم؟"},
            iter(["جواب نمونه"]),
        )
        yield  # pragma: no cover - makes this a generator function
    # Scoped: a bare class assignment outlived this test and replaced the real
    # method for every test that ran after it.
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(trs.TutorRagService, "generate_reply_events", _events)
        with client.stream("POST", f"/api/app/tutor/sessions/{session_id}/messages/stream",
                           json={"text": "موازنه را کامل درس بده"},
                           headers=_auth(token)) as r:
            body = "".join(r.iter_text())
    return body


def _parse_done(body):
    for block in body.split("\n\n"):
        if block.startswith("event: done"):
            import json
            for line in block.split("\n"):
                if line.startswith("data: "):
                    return json.loads(line[6:])["ai"]
    return None


def test_suggestion_persisted_on_send_and_returned_in_list():
    BUILT.clear()
    token, client = _login()
    s = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                    headers=_auth(token)).json()
    body = _send_worthy(client, token, s["id"])
    ai = _parse_done(body)
    assert ai["suggested_roadmap"]["title"] == "موازنهٔ معادله‌ها"
    assert ai["suggested_roadmap"]["status"] == "pending"
    # persisted: list_messages should show the suggestion too
    msgs = client.get(f"/api/app/tutor/sessions/{s['id']}/messages",
                      headers=_auth(token)).json()["messages"]
    ai_msgs = [m for m in msgs if m["author"] == "ai"]
    assert ai_msgs[-1]["suggested_roadmap"]["status"] == "pending"


def test_accept_triggers_build_and_marks_created():
    BUILT.clear()
    token, client = _login()
    s = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                    headers=_auth(token)).json()
    _send_worthy(client, token, s["id"])
    msgs = client.get(f"/api/app/tutor/sessions/{s['id']}/messages",
                      headers=_auth(token)).json()["messages"]
    ai_msg = [m for m in msgs if m["author"] == "ai"][-1]
    # NOTE: the optimistic message_id isn't yet returned by the API; for test
    # purposes look it up directly from the DB.
    db = _Session()
    try:
        row = db.query(TutorMessage).filter_by(author="ai").first()
        mid = row.id
    finally:
        db.close()
    r = client.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/accept-roadmap",
                    headers=_auth(token))
    assert r.status_code == 200
    assert r.json()["status"] == "accepted"
    assert BUILT == [(mid, "موازنهٔ معادله‌ها")]
    # after the (synchronous) build, status should be created
    msgs = client.get(f"/api/app/tutor/sessions/{s['id']}/messages",
                      headers=_auth(token)).json()["messages"]
    ai_msgs = [m for m in msgs if m["author"] == "ai"]
    assert ai_msgs[-1]["suggested_roadmap"]["status"] == "created"
    assert ai_msgs[-1]["suggested_roadmap"]["roadmap_id"] == "fake-rm-1"


def test_decline_marks_terminal():
    token, client = _login()
    s = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                    headers=_auth(token)).json()
    _send_worthy(client, token, s["id"])
    db = _Session()
    try:
        row = db.query(TutorMessage).filter_by(author="ai").first()
        mid = row.id
    finally:
        db.close()
    r = client.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/decline-roadmap",
                    headers=_auth(token))
    assert r.status_code == 200
    assert r.json()["status"] == "declined"
    # declining again is idempotent
    r2 = client.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/decline-roadmap",
                     headers=_auth(token))
    assert r2.status_code == 200


def test_cross_user_returns_404():
    token_a, client_a = _login("09120000001")
    s = client_a.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=_auth(token_a)).json()
    _send_worthy(client_a, token_a, s["id"])
    db = _Session()
    try:
        row = db.query(TutorMessage).filter_by(author="ai").first()
        mid = row.id
    finally:
        db.close()
    token_b, client_b = _login("09120000002")
    r = client_b.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/accept-roadmap",
                      headers=_auth(token_b))
    assert r.status_code == 404


def test_accept_after_created_is_conflict():
    token, client = _login()
    s = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                    headers=_auth(token)).json()
    _send_worthy(client, token, s["id"])
    db = _Session()
    try:
        row = db.query(TutorMessage).filter_by(author="ai").first()
        mid = row.id
    finally:
        db.close()
    client.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/accept-roadmap",
                headers=_auth(token))
    # second accept -> conflict
    r = client.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/accept-roadmap",
                    headers=_auth(token))
    assert r.status_code == 409
