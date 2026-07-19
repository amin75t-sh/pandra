"""Subject-scoped tutor chat tests.

Covers: the subject picker, get-or-create sessions per (user, subject),
separate threads per subject, subject scope reaching the provider, and the
error paths. No live services — the provider is the deterministic stub.
"""
from __future__ import annotations

import os
import sys

import pytest
from sqlalchemy import create_engine

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))


@pytest.fixture()
def client(tmp_path):
    import server.db as db
    import server.app as appmod

    db_path = tmp_path / "test.db"
    db.configure_engine(
        create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
            future=True,
        )
    )
    db.init_db()
    return appmod.app.test_client()


def _authed(client) -> str:
    r = client.post("/api/auth/request-otp", json={"phone": "09120000000"})
    code = r.get_json()["dev_code"]
    r = client.post("/api/auth/verify-otp", json={"phone": "09120000000", "code": code})
    return r.get_json()["token"]


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ── subjects ─────────────────────────────────────────────────────────────────
def test_subjects_require_auth(client):
    assert client.get("/api/app/tutor/subjects").status_code == 401


def test_subjects_list_known_set(client):
    token = _authed(client)
    r = client.get("/api/app/tutor/subjects", headers=_h(token))
    assert r.status_code == 200
    labels = {s["subject"] for s in r.get_json()["subjects"]}
    # every known subject is listed (availability may be false if corpus absent)
    assert {"شیمی", "فیزیک", "ریاضی"} <= labels
    for s in r.get_json()["subjects"]:
        assert "available" in s and "subject_en" in s


# ── sessions ─────────────────────────────────────────────────────────────────
def test_create_session_is_idempotent(client):
    token = _authed(client)
    h = _h(token)
    r1 = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h)
    r2 = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h)
    assert r1.status_code == 201 and r2.status_code == 200  # create then get
    assert r1.get_json()["id"] == r2.get_json()["id"]
    assert r1.get_json()["subject"] == "شیمی"


def test_create_session_accepts_english_id(client):
    token = _authed(client)
    r = client.post("/api/app/tutor/sessions", json={"subject": "math"}, headers=_h(token))
    assert r.status_code == 201
    assert r.get_json()["subject"] == "ریاضی"  # normalized to Persian label


def test_create_session_rejects_unknown_subject(client):
    token = _authed(client)
    r = client.post("/api/app/tutor/sessions", json={"subject": "فلسفه"}, headers=_h(token))
    assert r.status_code == 400
    assert r.get_json()["error"]["code"] == "BAD_REQUEST"


# ── separate threads per subject ─────────────────────────────────────────────
def test_each_subject_is_its_own_thread(client):
    token = _authed(client)
    h = _h(token)
    chem = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).get_json()
    math = client.post("/api/app/tutor/sessions", json={"subject": "ریاضی"}, headers=h).get_json()
    assert chem["id"] != math["id"]

    # post in شیمی
    client.post(f"/api/app/tutor/sessions/{chem['id']}/messages",
                json={"text": "اسید چیست؟"}, headers=h)
    # post in ریاضی
    client.post(f"/api/app/tutor/sessions/{math['id']}/messages",
                json={"text": "سینوس چیست؟"}, headers=h)

    chem_msgs = client.get(f"/api/app/tutor/sessions/{chem['id']}/messages", headers=h).get_json()["messages"]
    math_msgs = client.get(f"/api/app/tutor/sessions/{math['id']}/messages", headers=h).get_json()["messages"]
    # each thread contains only its own conversation
    chem_texts = " ".join(m["text"] for m in chem_msgs)
    math_texts = " ".join(m["text"] for m in math_msgs)
    assert "اسید" in chem_texts and "سینوس" not in chem_texts
    assert "سینوس" in math_texts and "اسید" not in math_texts


def test_session_opener_is_subject_scoped(client):
    """First open of a session seeds an AI opener that names the subject."""
    token = _authed(client)
    h = _h(token)
    chem = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).get_json()
    msgs = client.get(f"/api/app/tutor/sessions/{chem['id']}/messages", headers=h).get_json()["messages"]
    assert len(msgs) == 1
    assert msgs[0]["author"] == "ai"
    assert "شیمی" in msgs[0]["text"]


def test_subject_scope_reaches_provider(client, monkeypatch):
    """The selected subject must be passed to chat_reply so the (future) RAG
    call is scoped to the right textbook. We assert via a spy provider."""
    import server.routes.tutor_routes as routes
    import server.services.ai_stubs as stubs

    seen: dict = {}

    class _Spy:
        def chat_reply(self, user_text, subject=None):
            seen["subject"] = subject
            seen["text"] = user_text
            return f"REPLY[{subject}]"

        # other provider methods are irrelevant here
        def plan_roadmap(self, goal): return stubs.StubAiProvider().plan_roadmap(goal)
        def generate_lesson(self, step_title, topic): return stubs.StubAiProvider().generate_lesson(step_title, topic)
        def make_quiz_question(self, topic): return None

    monkeypatch.setattr(routes, "get_provider", lambda: _Spy())
    token = _authed(client)
    h = _h(token)
    phys = client.post("/api/app/tutor/sessions", json={"subject": "فیزیک"}, headers=h).get_json()
    r = client.post(f"/api/app/tutor/sessions/{phys['id']}/messages",
                    json={"text": "سرعت چیست؟"}, headers=h)
    assert r.status_code == 200
    assert seen["subject"] == "فیزیک"                 # scope reached the provider
    assert seen["text"] == "سرعت چیست؟"
    assert r.get_json()["ai"]["text"] == "REPLY[فیزیک]"


def test_unknown_session_404(client):
    token = _authed(client)
    r = client.get("/api/app/tutor/sessions/no-such/messages", headers=_h(token))
    assert r.status_code == 404
    assert r.get_json()["error"]["code"] == "NOT_FOUND"


def test_empty_message_rejected(client):
    token = _authed(client)
    h = _h(token)
    chem = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).get_json()
    r = client.post(f"/api/app/tutor/sessions/{chem['id']}/messages",
                    json={"text": "   "}, headers=h)
    assert r.status_code == 400


def test_cannot_access_other_users_session(client):
    t1 = _authed(client)
    # second user
    r = client.post("/api/auth/request-otp", json={"phone": "09121111111"})
    code = r.get_json()["dev_code"]
    r = client.post("/api/auth/verify-otp", json={"phone": "09121111111", "code": code})
    t2 = r.get_json()["token"]
    chem = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=_h(t1)).get_json()
    # user 2 must not see user 1's session
    r = client.get(f"/api/app/tutor/sessions/{chem['id']}/messages", headers=_h(t2))
    assert r.status_code == 404
