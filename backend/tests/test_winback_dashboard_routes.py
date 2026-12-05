#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The dashboard as a browser sees it: correct URLs, CSRF on actions, live data."""
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.admin import build_admin
from backend.app.config import settings
from backend.app.database import Base
from backend.app.models.auth import User
import backend.app.models.billing   # noqa: F401
from backend.app.models.marketing import MarketingFlow
from backend.app.services.marketing.seed import seed_marketing_flows

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)

PASSWORD = "winback-panel-password"
ADMIN_PHONE = "+989129990001"


@pytest.fixture
def panel():
    original = (settings.ADMIN_PANEL_PASSWORD, settings.ADMIN_PANEL_SECRET)
    settings.ADMIN_PANEL_PASSWORD = PASSWORD
    settings.ADMIN_PANEL_SECRET = "test-secret-key-0123456789abcdef"
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    db.add(User(phone=ADMIN_PHONE, display_name="مدیر", is_admin=True,
                admin_role="owner"))
    seed_marketing_flows(db)
    db.close()

    app = FastAPI()
    build_admin(_TestSession).mount_to(app)
    client = TestClient(app)
    page = client.get("/admin/login")
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', page.text).group(1)
    client.post("/admin/login",
                data={"username": ADMIN_PHONE, "password": PASSWORD,
                      "csrftoken": token}, follow_redirects=False)
    try:
        yield client
    finally:
        settings.ADMIN_PANEL_PASSWORD, settings.ADMIN_PANEL_SECRET = original


def _csrf(client):
    return client.cookies.get("starlette_admin_csrftoken")


def test_page_calls_its_own_subpaths_and_sends_csrf(panel):
    r = panel.get("/admin/winback")
    assert r.status_code == 200
    assert "X-CSRFToken" in r.text
    assert "location.pathname" in r.text


def test_data_route_returns_the_flows(panel):
    r = panel.get("/admin/winback/data")
    assert r.status_code == 200
    body = r.json()
    assert {f["key"] for f in body["flows"]} == {
        "profile_incomplete", "expired_paid", "never_chatted", "lapsed"}


def test_pause_all_route_needs_csrf_and_turns_everything_off(panel):
    assert panel.post("/admin/winback/pause-all").status_code == 403
    r = panel.post("/admin/winback/pause-all",
                   headers={"X-CSRFToken": _csrf(panel)})
    assert r.status_code == 200 and r.json() == {"paused": 4}
    db = _TestSession()
    try:
        assert all(f.mode == "off" for f in db.query(MarketingFlow))
    finally:
        db.close()


def test_test_send_route_needs_csrf(panel):
    assert panel.post("/admin/winback/test-send").status_code == 403
