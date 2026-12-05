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
