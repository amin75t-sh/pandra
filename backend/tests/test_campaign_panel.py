#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""C2: the campaigns admin page, JSON API, permissions and test-send guard."""
import re
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.admin import build_admin
from backend.app.config import settings
from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.account  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.tutor_voice  # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.push  # noqa: F401
import backend.app.models.final_exam  # noqa: F401
import backend.app.models.marketing  # noqa: F401
import backend.app.models.analytics  # noqa: F401
import backend.app.models.campaigns  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.campaigns import Campaign, CampaignDelivery

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)
PASSWORD = "campaign-panel-password"
OWNER_PHONE = "+989129990101"
SUPPORT_PHONE = "+989129990102"


def _login(client, phone):
    page = client.get("/admin/login")
    token = re.search(r'name="csrftoken"\s+value="([^"]+)"', page.text).group(1)
    r = client.post("/admin/login", data={"username": phone, "password": PASSWORD,
                                          "csrftoken": token},
                    follow_redirects=False)
    assert r.status_code in (302, 303)


@pytest.fixture
def panel(monkeypatch):
    original = (settings.ADMIN_PANEL_PASSWORD, settings.ADMIN_PANEL_SECRET)
    settings.ADMIN_PANEL_PASSWORD = PASSWORD
    settings.ADMIN_PANEL_SECRET = "test-secret-key-0123456789abcdef"
    monkeypatch.setattr(settings, "CAMPAIGN_SMS_PROVIDER", "simulated")
    monkeypatch.setattr(settings, "CAMPAIGN_SMS_SIGNING_SECRET", "test-secret")
    monkeypatch.setattr(settings, "CAMPAIGN_LINK_BASE_URL", "https://app.example.ir")
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    now = datetime.now() - timedelta(days=3)
    db = _TestSession()
    db.add(User(phone=OWNER_PHONE, display_name="مدیر", is_admin=True,
                admin_role="owner"))
    db.add(User(phone=SUPPORT_PHONE, display_name="پشتیبانی", is_admin=True,
                admin_role="support"))
    learner = User(phone="+989120000777", display_name="سارا", grade="11",
                   field="riazi", created_at=now)
    db.add(learner)
    db.commit()
    db.close()
    app = FastAPI()
    build_admin(_TestSession).mount_to(app)
    client = TestClient(app)
    try:
        yield client
    finally:
        settings.ADMIN_PANEL_PASSWORD, settings.ADMIN_PANEL_SECRET = original


def _csrf(client):
    return client.cookies.get("starlette_admin_csrftoken")


def test_panel_page_is_rtl_and_has_new_campaign_controls(panel):
    _login(panel, OWNER_PHONE)
    r = panel.get("/admin/campaigns")
    assert r.status_code == 200
    assert 'dir="rtl"' in r.text
    assert "کمپین جدید" in r.text and "شبیه‌سازی" in r.text and "گزارش" in r.text


def test_owner_can_create_preview_simulate_activate_report(panel):
    _login(panel, OWNER_PHONE)
    h = {"X-CSRFToken": _csrf(panel)}
    r = panel.post("/admin/campaigns/api/create",
                   json={"template_key": "first_question", "title_fa": "اولین سؤال من",
                         "holdout_percent": 0, "sms_enabled": True}, headers=h)
    assert r.status_code == 200, r.text
    cid = r.json()["campaign"]["id"]
    r = panel.post(f"/admin/campaigns/api/{cid}/simulate", json={}, headers=h)
    assert r.status_code == 200
    sim = r.json()
    assert sim["audience"]["eligible_now"] == 1
    assert sim["audience"]["samples"][0]["phone"].count("***") == 1
    assert sim["preview"][1]["channel"] == "sms"
    assert sim["errors"] == []
    r = panel.post(f"/admin/campaigns/api/{cid}/activate", json={}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "active"
    r = panel.get(f"/admin/campaigns/api/{cid}/report")
    assert r.status_code == 200
    assert "performance" in r.json() and "r1" in r.json()
    r = panel.get("/admin/campaigns/api/list")
    assert r.status_code == 200
    assert r.json()["campaigns"][0]["id"] == cid


def test_read_only_support_can_view_but_cannot_create_update_or_activate(panel):
    _login(panel, OWNER_PHONE)
    h = {"X-CSRFToken": _csrf(panel)}
    cid = panel.post("/admin/campaigns/api/create",
                     json={"template_key": "first_question", "title_fa": "x"},
                     headers=h).json()["campaign"]["id"]
    panel.cookies.clear()
    _login(panel, SUPPORT_PHONE)
    h2 = {"X-CSRFToken": _csrf(panel)}
    assert panel.get("/admin/campaigns").status_code == 200
    assert panel.get("/admin/campaigns/api/list").status_code == 200
    assert panel.get(f"/admin/campaigns/api/{cid}/report").status_code == 200
    assert panel.post("/admin/campaigns/api/create",
                      json={"template_key": "first_question"}, headers=h2).status_code == 403
    assert panel.put(f"/admin/campaigns/api/{cid}", json={"title_fa": "y"},
                     headers=h2).status_code == 403
    assert panel.post(f"/admin/campaigns/api/{cid}/activate", json={},
                      headers=h2).status_code == 403
    assert panel.post(f"/admin/campaigns/api/{cid}/publish", json={},
                      headers=h2).status_code == 403
    db = _TestSession()
    try:
        c = db.get(Campaign, cid)
        assert c.status == "draft" and c.title_fa == "x"
    finally:
        db.close()


def test_test_send_only_allows_the_signed_in_admin_as_recipient(panel):
    _login(panel, OWNER_PHONE)
    h = {"X-CSRFToken": _csrf(panel)}
    cid = panel.post("/admin/campaigns/api/create",
                     json={"template_key": "first_question", "title_fa": "t"},
                     headers=h).json()["campaign"]["id"]
    db = _TestSession()
    try:
        other_id = db.query(User).filter_by(phone="+989120000777").one().id
        owner_id = db.query(User).filter_by(phone=OWNER_PHONE).one().id
    finally:
        db.close()
    r = panel.post(f"/admin/campaigns/api/{cid}/test-send",
                   json={"recipient_user_id": other_id}, headers=h)
    assert r.status_code == 403
    r = panel.post(f"/admin/campaigns/api/{cid}/test-send",
                   json={"recipient_user_id": owner_id}, headers=h)
    assert r.status_code == 200 and r.json()["test_only"] is True


def test_activation_dashboard_is_registered_and_read_only(panel):
    _login(panel, OWNER_PHONE)
    r = panel.get("/admin/activation")
    assert r.status_code == 200
    assert 'dir="rtl"' in r.text and "فعال‌سازی و بازگشت" in r.text
    r = panel.get("/admin/activation/api/gift-funnel")
    assert r.status_code == 200
    assert "gift_funnel" in r.json() and "feedback" in r.json()
    r = panel.get("/admin/activation/api/report",
                  params={"start": "2026-11-01T00:00:00",
                          "end": "2026-12-05T00:00:00",
                          "data_cutoff": "2026-12-06T00:00:00"})
    assert r.status_code == 200
    assert r.json()["report"]["meta"]["report"] == "activation_funnel_v1"
    assert "causes" in r.json()
