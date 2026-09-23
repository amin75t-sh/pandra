#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Push devices end to end: an install registers, a logged-in learner binds it
by the app's claim, and the panel's sends reach exactly the phones they name."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
from backend.app.admin.roles import Role
from backend.app.admin.views import build_views
from backend.app.models.auth import User
from backend.app.models.push import Device, PushMessage
from backend.app.services.push import claims
from backend.app.services.push.fcm import PushNotConfigured, SendResult, build_message
from backend.app.services.push.push_service import PushService

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)

INSTALL = "3f1c2d4e-0000-4000-8000-00000000000a"
SECRET = "ab" * 32


@pytest.fixture(autouse=True)
def _reset():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


def _auth(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _register(install=INSTALL, secret=SECRET, token="fcm-token-1"):
    return client.post("/api/app/devices/register", json={
        "install_id": install, "secret": secret, "fcm_token": token,
        "platform": "android", "app_version": "1.0.0"})


def _claim(install=INSTALL, secret=SECRET, issued_at=None):
    return claims.sign(secret, install, int(time.time()) if issued_at is None else issued_at)


def _device(install=INSTALL) -> Device:
    db = _Session()
    try:
        return db.query(Device).filter_by(install_id=install).one()
    finally:
        db.close()


# ---- registration -----------------------------------------------------------
def test_an_install_registers_without_a_session():
    assert _register().status_code == 204
    device = _device()
    assert device.fcm_token == "fcm-token-1" and device.user_id is None


def test_a_token_rotation_updates_the_same_install():
    _register()
    assert _register(token="fcm-token-2").status_code == 204
    assert _device().fcm_token == "fcm-token-2"


def test_a_different_secret_cannot_take_over_an_install():
    """Knowing an install id must not be enough to re-point its pushes."""
    _register()
    res = _register(secret="cd" * 32, token="attacker-token")
    assert res.status_code == 403
    assert _device().fcm_token == "fcm-token-1"


def test_a_token_moves_to_the_install_that_now_holds_it():
    """A reinstall can get a token back before the old row hears it is dead;
    the old row must not keep receiving the new owner's pushes."""
    _register(install=INSTALL, token="shared")
    other = "3f1c2d4e-0000-4000-8000-00000000000b"
    _register(install=other, secret="cd" * 32, token="shared")
    assert _device(INSTALL).fcm_token is None
    assert _device(other).fcm_token == "shared"


# ---- binding a phone to a learner -------------------------------------------
def test_the_logged_in_web_app_binds_the_install_by_its_claim():
    _register()
    auth = _auth()
    res = client.post("/api/app/devices/claim", json={"claim": _claim()}, headers=auth)
    assert res.status_code == 200, res.text
    assert res.json() == {"install_id": INSTALL}
    db = _Session()
    user = db.query(User).filter_by(phone="+989123456789").one()
    assert _device().user_id == user.id
    db.close()


def test_claiming_needs_a_session():
    _register()
    assert client.post("/api/app/devices/claim", json={"claim": _claim()}).status_code == 401


def test_an_unregistered_install_answers_404_so_the_web_app_retries():
    res = client.post("/api/app/devices/claim", json={"claim": _claim()}, headers=_auth())
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "DEVICE_NOT_REGISTERED"


def test_a_forged_claim_is_refused():
    _register()
    res = client.post("/api/app/devices/claim",
                      json={"claim": _claim(secret="ef" * 32)}, headers=_auth())
    assert res.status_code == 403
    assert _device().user_id is None


def test_an_expired_claim_is_refused():
    _register()
    stale = _claim(issued_at=int(time.time()) - 60 * 60 * 24 * 30)
    res = client.post("/api/app/devices/claim", json={"claim": stale}, headers=_auth())
    assert res.status_code == 403


def test_the_last_learner_to_log_in_on_a_phone_owns_it():
    _register()
    client.post("/api/app/devices/claim", json={"claim": _claim()}, headers=_auth("09120000001"))
    client.post("/api/app/devices/claim", json={"claim": _claim()}, headers=_auth("09120000002"))
    db = _Session()
    second = db.query(User).filter_by(phone="+989120000002").one()
    assert _device().user_id == second.id
    db.close()


def test_logout_unbinds_but_only_for_the_owner():
    _register()
    owner = _auth("09120000001")
    client.post("/api/app/devices/claim", json={"claim": _claim()}, headers=owner)

    stranger = _auth("09120000002")
    client.post("/api/app/devices/unlink", json={"install_id": INSTALL}, headers=stranger)
    assert _device().user_id is not None

    assert client.post("/api/app/devices/unlink", json={"install_id": INSTALL},
                       headers=owner).status_code == 204
    assert _device().user_id is None


# ---- sending ----------------------------------------------------------------
class _FakeSender:
    def __init__(self, dead=()):
        self.calls = []
        self.dead = set(dead)

    def send(self, *, token=None, topic=None, title, body, path=None):
        self.calls.append({"token": token, "topic": topic, "title": title, "path": path})
        if token in self.dead:
            return SendResult(ok=False, unregistered=True, error="Requested entity was not found.")
        return SendResult(ok=True)


def _bound_device(phone="09123456789", install=INSTALL, token="fcm-token-1"):
    _register(install=install, token=token)
    client.post("/api/app/devices/claim", json={"claim": _claim(install=install)},
                headers=_auth(phone))


def test_everyone_is_one_send_to_the_topic():
    sender = _FakeSender()
    db = _Session()
    message = PushService(db).deliver(
        PushMessage(title="t", body="b", target="all"), lambda: sender)
    db.close()
    assert sender.calls == [{"token": None, "topic": "all", "title": "t", "path": None}]
    assert message.status == "sent"


def test_a_phone_reaches_every_install_bound_to_it_and_no_other():
    _bound_device(install=INSTALL, token="a")
    _bound_device(install="3f1c2d4e-0000-4000-8000-00000000000b", token="b")
    _bound_device(phone="09129999999", install="3f1c2d4e-0000-4000-8000-00000000000c",
                  token="someone-else")
    sender = _FakeSender()
    db = _Session()
    message = PushService(db).deliver(
        PushMessage(title="t", body="b", target="phone", target_phone="+989123456789",
                    path="/app/roadmap"), lambda: sender)
    db.close()
    assert sorted(c["token"] for c in sender.calls) == ["a", "b"]
    assert all(c["path"] == "/app/roadmap" for c in sender.calls)
    assert (message.status, message.sent_count, message.failed_count) == ("sent", 2, 0)


def test_a_dead_token_is_dropped_so_it_is_never_tried_again():
    _bound_device(token="gone")
    db = _Session()
    message = PushService(db).deliver(
        PushMessage(title="t", body="b", target="phone", target_phone="+989123456789"),
        lambda: _FakeSender(dead={"gone"}))
    db.commit()
    db.close()
    assert message.status == "failed" and message.failed_count == 1
    assert _device().fcm_token is None


def test_a_phone_with_no_bound_install_says_so():
    db = _Session()
    message = PushService(db).deliver(
        PushMessage(title="t", body="b", target="phone", target_phone="+989123456789"),
        lambda: _FakeSender())
    db.close()
    assert message.status == "failed"
    assert "هیچ گوشی" in message.error


def test_without_a_service_account_the_push_fails_loudly():
    def not_configured():
        raise PushNotConfigured("FCM_SERVICE_ACCOUNT_FILE تنظیم نشده")
    db = _Session()
    message = PushService(db).deliver(PushMessage(title="t", body="b", target="all"),
                                      not_configured)
    db.close()
    assert message.status == "failed" and "FCM_SERVICE_ACCOUNT_FILE" in message.error


def test_the_message_carries_the_path_to_the_launcher_and_the_apps_channel():
    msg = build_message(token="t", title="عنوان", body="متن", path="/app/roadmap")["message"]
    assert msg["data"]["path"] == "/app/roadmap"
    assert msg["notification"] == {"title": "عنوان", "body": "متن"}
    assert msg["android"]["notification"]["channel_id"] == "general"


# ---- the panel --------------------------------------------------------------
def _view(model):
    for entry in build_views():
        for v in getattr(entry, "views", [entry]):
            if getattr(v, "model", None) is model:
                return v
    raise AssertionError(model)


def _request(role):
    req = Request({"type": "http", "method": "POST", "path": "/admin",
                   "headers": [], "query_string": b""})
    req.state.admin_role = role
    return req


def test_owner_and_support_may_send_and_nobody_may_rewrite_a_sent_push():
    view = _view(PushMessage)
    assert view.can_create(_request(Role.OWNER)) is True
    assert view.can_create(_request(Role.SUPPORT)) is True
    assert view.can_create(_request(Role.CONTENT)) is False
    assert view.can_create(_request(Role.QUALITY)) is False
    for role in Role:
        assert view.can_edit(_request(role)) is False
        assert view.can_delete(_request(role)) is False


def test_a_devices_secret_never_reaches_the_panel():
    view = _view(Device)
    for surface in ("exclude_fields_from_list", "exclude_fields_from_detail",
                    "exclude_fields_from_export"):
        assert "secret" in getattr(view, surface), surface
    assert view.can_edit(_request(Role.OWNER)) is False


@pytest.mark.parametrize("data, field", [
    ({"title": "t", "body": "b", "target": "phone", "target_phone": "123"}, "target_phone"),
    ({"title": "t", "body": "b", "target": "all", "path": "https://evil.example"}, "path"),
    ({"title": "t", "body": "b", "target": "all", "path": "//evil.example"}, "path"),
])
def test_the_form_refuses_what_the_app_would_silently_drop(data, field):
    from starlette_admin.exceptions import FormValidationError
    with pytest.raises(FormValidationError) as exc:
        asyncio.run(_view(PushMessage).validate(_request(Role.OWNER), data))
    assert field in exc.value.errors


def test_saving_the_form_sends_and_records_the_outcome():
    _bound_device()
    view = _view(PushMessage)
    sender = _FakeSender()
    view.sender_factory = lambda: sender
    try:
        db = _Session()
        req = _request(Role.SUPPORT)
        req.state.session = db
        req.state.admin_user_id = "staff-1"
        obj = PushMessage(title="t", body="b", target="phone", target_phone="09123456789")
        asyncio.run(view.before_create(req, {}, obj))
        db.close()
    finally:
        view.sender_factory = None
    assert obj.target_phone == "+989123456789"
    assert (obj.status, obj.sent_count, obj.sent_by) == ("sent", 1, "staff-1")
    assert sender.calls[0]["token"] == "fcm-token-1"
