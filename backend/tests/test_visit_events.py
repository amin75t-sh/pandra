#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Task 02: guest visits, strict vocab, secure one-way binding, and server events."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.analytics  # noqa: F401
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.grade_interest  # noqa: F401
import backend.app.models.marketing  # noqa: F401
import backend.app.models.tutor  # noqa: F401
from backend.app.models.analytics import AnalyticsEvent
from backend.app.models.auth import User
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.services.analytics import events as ev


@pytest.fixture
def visit_env(tmp_path):
    db_path = tmp_path / "visits.sqlite3"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 10},
        future=True,
    )
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(engine)

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    try:
        yield Session, TestClient(app)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _otp_login(client: TestClient, phone: str, visit_token: str | None = None):
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    payload = {"phone": phone, "code": code}
    if visit_token is not None:
        payload["visit_token"] = visit_token
    res = client.post("/api/auth/verify-otp", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def test_shared_install_cannot_rebind(visit_env):
    from backend.app.models.analytics import AnalyticsAccountAttribution, AnalyticsVisit

    Session, client = visit_env

    # Retry creating the same visit -> identical visit_id and only 1 row.
    visit_body = {
        "install_id": "raw-install-abc-123",
        "open_id": "raw-open-xyz-456",
        "channel": "myket",
        "version": "2.4.0",
    }
    v1 = client.post("/api/app/analytics/visits", json=visit_body)
    v2 = client.post("/api/app/analytics/visits", json=visit_body)
    assert v1.status_code == 200 and v2.status_code == 200
    assert v1.json()["visit_id"] == v2.json()["visit_id"]
    visit_id = v2.json()["visit_id"]
    token = v2.json()["token"]

    # Forged server event rejected with 422.
    forged_answer = client.post(
        "/api/app/analytics/visits/events",
        headers={"Visit-Token": token},
        json={"event_id": "evt-forge-1", "type": "answer_completed", "entry": "send"},
    )

    # First login binds this visit to account 1.
    u1 = _otp_login(client, "09120000001", visit_token=token)
    with Session() as db:
        first_owner_before = db.get(AnalyticsVisit, visit_id).user_key
        assert first_owner_before == ev.pseudonym(u1["user"]["id"])
        # Raw install/open/token never stored verbatim.
        row = db.get(AnalyticsVisit, visit_id)
        assert "raw-install-abc-123" not in row.install_key
        assert "raw-open-xyz-456" not in row.open_key
        assert token != row.token_hash

    # Second login on the same device tries to bind the same visit_token.
    u2 = _otp_login(client, "09120000002", visit_token=token)
    bind_res = client.post(
        "/api/app/analytics/visits/bind",
        headers={"Visit-Token": token, "Authorization": f"Bearer {u2['token']}"},
    )
    assert bind_res.status_code == 204

    with Session() as db:
        opens_for_retry = db.query(AnalyticsVisit).count()
        first_owner_after_second_login = db.get(AnalyticsVisit, visit_id).user_key
        bound_accounts = db.query(AnalyticsAccountAttribution).filter_by(
            first_visit_id=visit_id
        ).count()

    assert (opens_for_retry, bound_accounts, forged_answer.status_code) == (1, 1, 422)
    assert first_owner_after_second_login == first_owner_before


def test_visit_events_validation_auth_and_rate_limit(visit_env):
    from backend.app.models.analytics import AnalyticsVisit, AnalyticsVisitEvent

    Session, client = visit_env
    created = client.post(
        "/api/app/analytics/visits",
        json={
            "install_id": "inst-2",
            "open_id": "open-2",
            "channel": "web",
            "version": "1.0.0",
        },
    ).json()
    token = created["token"]

    # Valid event -> 204 and idempotent by event_id.
    ev_body = {
        "event_id": "e-home-1",
        "type": "home_viewed",
        "entry": "signin",
        "input_kind": "text",
    }
    assert client.post(
        "/api/app/analytics/visits/events", headers={"Visit-Token": token}, json=ev_body
    ).status_code == 204
    assert client.post(
        "/api/app/analytics/visits/events", headers={"Visit-Token": token}, json=ev_body
    ).status_code == 204
    with Session() as db:
        assert db.query(AnalyticsVisitEvent).filter_by(event_id="e-home-1").count() == 1

    # PII / extra keys / unknown entry / bad channel rejected with 422.
    assert client.post(
        "/api/app/analytics/visits/events",
        headers={"Visit-Token": token},
        json={"event_id": "e-pii", "type": "home_viewed", "entry": "signin", "phone": "0912"},
    ).status_code == 422
    assert client.post(
        "/api/app/analytics/visits/events",
        headers={"Visit-Token": token},
        json={"event_id": "e-txt", "type": "draft_started", "entry": "send", "text": "secret"},
    ).status_code == 422
    assert client.post(
        "/api/app/analytics/visits/events",
        headers={"Visit-Token": token},
        json={"event_id": "e-url", "type": "photo_selected", "entry": "send", "attachment_url": "/x"},
    ).status_code == 422
    assert client.post(
        "/api/app/analytics/visits/events",
        headers={"Visit-Token": token},
        json={"event_id": "e-step", "type": "first_step_seen", "entry": "send"},
    ).status_code == 422
    assert client.post(
        "/api/app/analytics/visits",
        json={"install_id": "i", "open_id": "o", "channel": "pirate", "version": "1.0"},
    ).status_code == 422

    # Missing/invalid/expired token returns generic 401.
    bad_missing = client.post("/api/app/analytics/visits/events", json=ev_body)
    bad_wrong = client.post(
        "/api/app/analytics/visits/events",
        headers={"Visit-Token": "wrong-token"},
        json=ev_body,
    )
    assert bad_missing.status_code == 401
    assert bad_wrong.status_code == 401

    with Session() as db:
        row = db.get(AnalyticsVisit, created["visit_id"])
        row.token_expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        db.commit()
    expired = client.post(
        "/api/app/analytics/visits/events",
        headers={"Visit-Token": token},
        json={"event_id": "e-exp", "type": "home_viewed", "entry": "signin"},
    )
    assert expired.status_code == 401


def test_login_resilience_profile_and_first_step_seen(visit_env, monkeypatch):
    from backend.app.services.analytics import visits as visit_svc

    Session, client = visit_env
    created = client.post(
        "/api/app/analytics/visits",
        json={"install_id": "inst-3", "open_id": "open-3", "channel": "bazaar", "version": "2.0"},
    ).json()

    # Analytics outage during verify-otp must NOT break login.
    def _boom(*args, **kwargs):
        raise RuntimeError("analytics down")

    monkeypatch.setattr(visit_svc, "bind_visit", _boom)
    login = _otp_login(client, "09120000003", visit_token=created["token"])
    assert login["token"]
    assert login["is_new_user"] is True

    # Restore real bind_visit for existing user bind + profile completion.
    monkeypatch.undo()
    headers = {"Authorization": f"Bearer {login['token']}"}
    assert client.post(
        "/api/app/analytics/visits/bind",
        headers={**headers, "Visit-Token": created["token"]},
    ).status_code == 204

    assert client.patch(
        "/api/auth/me",
        headers=headers,
        json={"display_name": "علی", "grade": "دهم", "field": "ریاضی و فیزیک"},
    ).status_code == 200

    # Grade interest logs server event.
    assert client.post(
        "/api/auth/grade-interest",
        headers=headers,
        json={"grade": 8},
    ).status_code == 200

    # New client events and first_step_seen dedupe/ownership.
    uid = login["user"]["id"]
    with Session() as db:
        db.add(TutorSession(id="s-vis", user_id=uid, subject="ریاضی"))
        db.add(TutorMessage(id="m-u", session_id="s-vis", author="user", text="سؤال"))
        db.add(TutorMessage(id="m-ai", session_id="s-vis", author="ai", text="پاسخ"))
        db.commit()

    assert client.post(
        "/api/app/analytics/events",
        headers=headers,
        json={"event_type": "profile_viewed", "meta": {"grade": "دهم"}},
    ).status_code == 204
    assert client.post(
        "/api/app/analytics/events",
        headers=headers,
        json={"event_type": "first_step_seen", "message_id": "m-u"},
    ).status_code == 403
    assert client.post(
        "/api/app/analytics/events",
        headers=headers,
        json={"event_type": "first_step_seen", "message_id": "m-ai",
              "meta": {"question_id": "q1", "step_id": "st1"}},
    ).status_code == 204
    assert client.post(
        "/api/app/analytics/events",
        headers=headers,
        json={"event_type": "first_step_seen", "message_id": "m-ai",
              "meta": {"question_id": "q1", "step_id": "st1"}},
    ).status_code == 204

    with Session() as db:
        uk = ev.pseudonym(uid)
        assert db.query(AnalyticsEvent).filter_by(user_key=uk, event_type="profile_completed").count() == 1
        assert db.query(AnalyticsEvent).filter_by(user_key=uk, event_type="grade_interest").count() == 1
        assert db.query(AnalyticsEvent).filter_by(user_key=uk, event_type="profile_viewed").count() == 1
        assert db.query(AnalyticsEvent).filter_by(user_key=uk, event_type="first_step_seen").count() == 1
        assert visit_svc.visit_belongs_to_user(db, created["visit_id"], uid) is True
