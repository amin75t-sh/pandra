#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Push in the staff panel, through a booted app.

test_push_api.py drives PushMessageView's methods directly. These go through
the mounted panel instead — login, CSRF, the rendered form, the POST, the
redirect — because the parts that break there (a field that does not render,
a footer offering an edit the view refuses, a submit that never reaches
`before_create`) are invisible to a method call.
"""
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
from backend.app.models.push import Device, PushMessage
from backend.app.services.push import push_service
from backend.app.services.push.fcm import SendResult
import backend.app.models.billing  # noqa: F401  register the rest of the metadata
import backend.app.models.tutor  # noqa: F401
import backend.app.models.progress  # noqa: F401
import backend.app.models.roadmaps  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
import backend.app.models.account  # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.daily_challenge  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.admin_audit  # noqa: F401

PASSWORD = "staff-password-for-tests"
OWNER = "+989121112233"
SUPPORT = "+989125556677"
CONTENT = "+989126667788"
LEARNER = "+989124445566"

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


class _FakeSender:
    def __init__(self):
        self.calls = []

    def send(self, *, token=None, topic=None, title, body, path=None):
        self.calls.append({"token": token, "topic": topic, "title": title, "path": path})
        return SendResult(ok=True)


@pytest.fixture
def sender(monkeypatch):
    fake = _FakeSender()
    # `before_create` resolves default_sender from the module at call time.
    monkeypatch.setattr(push_service, "default_sender", lambda: fake)
    return fake


@pytest.fixture
def panel():
    original = (settings.ADMIN_PANEL_ENABLED, settings.ADMIN_PANEL_PASSWORD,
                settings.ADMIN_PANEL_SECRET)
    settings.ADMIN_PANEL_ENABLED = True
    settings.ADMIN_PANEL_PASSWORD = PASSWORD
    settings.ADMIN_PANEL_SECRET = "test-secret-key-0123456789abcdef"

    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _Session()
    db.add(User(phone=OWNER, is_admin=True, admin_role="owner"))
    db.add(User(phone=SUPPORT, is_admin=True, admin_role="support"))
    db.add(User(phone=CONTENT, is_admin=True, admin_role="content"))
    learner = User(phone=LEARNER)
    db.add(learner)
    db.flush()
    db.add(Device(install_id="install-aaaaaaaa", secret="ab" * 32,
                  fcm_token="learner-token", user_id=learner.id))
    db.commit()
    db.close()

    app = FastAPI()
    build_admin(_Session).mount_to(app)
    yield TestClient(app)

    (settings.ADMIN_PANEL_ENABLED, settings.ADMIN_PANEL_PASSWORD,
     settings.ADMIN_PANEL_SECRET) = original


def _csrf(page) -> str:
    return re.search(r'name="csrftoken"\s+value="([^"]+)"', page.text).group(1)


def _login(client, phone=OWNER):
    page = client.get("/admin/login")
    client.post("/admin/login", data={"username": phone, "password": PASSWORD,
                                      "csrftoken": _csrf(page)})


def _submit(client, **fields):
    form = client.get("/admin/push-message/create")
    return client.post("/admin/push-message/create",
                       data={"csrftoken": _csrf(form), **fields},
                       follow_redirects=False)


def _messages() -> list[PushMessage]:
    db = _Session()
    try:
        return db.query(PushMessage).all()
    finally:
        db.close()


def test_the_notifications_menu_is_in_the_panel(panel):
    _login(panel)
    home = panel.get("/admin/")
    assert "اعلان‌ها" in home.text
    assert "ارسال اعلان" in home.text and "دستگاه‌ها" in home.text


def test_the_send_form_renders_in_persian_and_says_what_saving_does(panel):
    _login(panel)
    form = panel.get("/admin/push-message/create")
    assert form.status_code == 200
    for name in ("title", "body", "target", "target_phone", "path"):
        assert f'name="{name}"' in form.text, name
    assert "همهٔ کاربران" in form.text and "یک شماره" in form.text
    # The submit button names the action, and the footer does not offer an
    # edit page the view would refuse.
    assert "ارسال اعلان" in form.text
    assert 'name="_continue_editing"' not in form.text


def test_editable_views_still_offer_continue_editing(panel):
    """The footer override is conditional, not a removal."""
    _login(panel)
    assert 'name="_continue_editing"' in panel.get("/admin/plan/create").text


def test_sending_to_a_phone_from_the_panel_reaches_its_device(panel, sender):
    _login(panel)
    res = _submit(panel, title="یادآوری", body="درس امروز منتظر توست",
                  target="phone", target_phone="09124445566", path="/app/roadmap")
    assert res.status_code == 303 and res.headers["location"].endswith("/push-message/list")
    assert sender.calls == [{"token": "learner-token", "topic": None,
                             "title": "یادآوری", "path": "/app/roadmap"}]
    [message] = _messages()
    assert (message.status, message.sent_count, message.target_phone) == \
        ("sent", 1, LEARNER)
    assert message.sent_by is not None


def test_sending_to_everyone_is_one_topic_send(panel, sender):
    _login(panel)
    _submit(panel, title="t", body="b", target="all", target_phone="", path="")
    assert sender.calls == [{"token": None, "topic": "all", "title": "t", "path": None}]


def test_the_form_explains_what_it_refuses(panel, sender):
    _login(panel)
    res = _submit(panel, title="t", body="b", target="phone",
                  target_phone="123", path="https://example.com")
    assert res.status_code == 422
    assert "شمارهٔ موبایل معتبر نیست" in res.text
    assert "مسیر باید با" in res.text
    assert sender.calls == [] and _messages() == []


def test_without_firebase_configured_the_row_says_why(panel):
    original = settings.FCM_SERVICE_ACCOUNT_FILE
    settings.FCM_SERVICE_ACCOUNT_FILE = ""
    try:
        _login(panel)
        _submit(panel, title="t", body="b", target="all", target_phone="", path="")
    finally:
        settings.FCM_SERVICE_ACCOUNT_FILE = original
    [message] = _messages()
    assert message.status == "failed"
    assert "FCM_SERVICE_ACCOUNT_FILE" in message.error
    assert "FCM_SERVICE_ACCOUNT_FILE" in panel.get("/admin/push-message/list").text


def test_support_may_send_and_content_may_not_see_it(panel, sender):
    _login(panel, SUPPORT)
    assert _submit(panel, title="t", body="b", target="all",
                   target_phone="", path="").status_code == 303

    content = TestClient(panel.app)
    _login(content, CONTENT)
    assert "ارسال اعلان" not in content.get("/admin/").text
    assert content.get("/admin/push-message/create").status_code in (302, 303, 403)


def test_the_device_list_shows_whose_phone_it_is_but_never_its_secret(panel):
    _login(panel)
    page = panel.get("/admin/device/list")
    assert page.status_code == 200
    detail = panel.get("/admin/device/detail", params={"pk": _device_id()})
    assert detail.status_code == 200
    assert "ab" * 32 not in page.text and "ab" * 32 not in detail.text


def _device_id() -> str:
    db = _Session()
    try:
        return db.query(Device).one().id
    finally:
        db.close()
