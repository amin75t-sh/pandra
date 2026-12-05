#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The daily tick is an internal endpoint: fail closed, then delegate."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth      # noqa: F401
import backend.app.models.billing   # noqa: F401
import backend.app.models.marketing  # noqa: F401
from backend.app.api.routes import winback as winback_routes

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "WINBACK_INTERNAL_TOKEN", "secret")
    app.dependency_overrides[get_db] = lambda: _TestSession()
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_tick_is_fail_closed_without_the_token(client):
    assert client.post("/internal/winback/tick").status_code == 403
    assert client.post("/internal/winback/tick",
                       headers={"X-Internal-Token": "nope"}).status_code == 403


def test_tick_rejects_when_no_token_is_configured(monkeypatch):
    monkeypatch.setattr(settings, "WINBACK_INTERNAL_TOKEN", "")
    app.dependency_overrides[get_db] = lambda: _TestSession()
    try:
        c = TestClient(app)
        r = c.post("/internal/winback/tick", headers={"X-Internal-Token": ""})
        assert r.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_tick_delegates_and_returns_the_summary(client, monkeypatch):
    calls = {}

    class FakeService:
        def __init__(self, db, queue=None):
            calls["queue"] = queue

        def tick(self):
            calls["ran"] = True
            return {"sends": 0, "holdout": 0}

    monkeypatch.setattr(winback_routes, "WinbackService", FakeService)
    r = client.post("/internal/winback/tick", headers={"X-Internal-Token": "secret"})
    assert r.status_code == 200
    assert r.json() == {"sends": 0, "holdout": 0}
    assert calls["ran"] is True


# ---- click tracking ---------------------------------------------------------
from backend.app.models.marketing import MarketingEvent, MarketingFlow, MarketingSend, MarketingStep


@pytest.fixture
def auth_client():
    app.dependency_overrides[get_db] = lambda: _TestSession()
    c = TestClient(app)
    phone = "09121234567"
    code = c.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = c.post("/api/auth/verify-otp",
                   json={"phone": phone, "code": code}).json()["token"]
    c.headers.update({"Authorization": f"Bearer {token}"})
    try:
        yield c
    finally:
        app.dependency_overrides.clear()


def _send_for(client, db):
    me = client.get("/api/auth/me").json()
    user_id = me["id"]
    flow = MarketingFlow(key="lapsed", title_fa="ساکت", mode="live")
    db.add(flow)
    db.flush()
    step = MarketingStep(flow_id=flow.id, step_index=1, delay_days=7,
                         push_title="t", push_body="b", inbox_title="T",
                         inbox_body="B", path="/app/home")
    db.add(step)
    db.flush()
    send = MarketingSend(user_id=user_id, flow_id=flow.id, step_id=step.id,
                         step_index=1, status="sent")
    db.add(send)
    db.commit()
    db.refresh(send)
    return send


def test_click_records_one_event_for_own_send(auth_client):
    db = _TestSession()
    try:
        send = _send_for(auth_client, db)
        r = auth_client.post(f"/api/app/winback/click/{send.id}")
        assert r.status_code == 204
        auth_client.post(f"/api/app/winback/click/{send.id}")
        db.expire_all()
        assert db.query(MarketingEvent).filter_by(
            send_id=send.id, event_name="clicked").count() == 1
    finally:
        db.close()


def test_click_on_someone_elses_send_is_404(auth_client):
    db = _TestSession()
    try:
        send = _send_for(auth_client, db)
        send.user_id = "someone-else"
        db.commit()
        assert auth_client.post(f"/api/app/winback/click/{send.id}").status_code == 404
    finally:
        db.close()
