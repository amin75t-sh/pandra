#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phone/OTP auth API tests. No network — dev-mode OTP returns the code."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401  register models
from backend.app.models.auth import OtpCode
from backend.app.utils.phone import normalize_phone, to_ascii_digits

# ---- in-memory DB shared across connections --------------------------------
_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


def _override_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_db():
    """Fresh tables per test so rate-limit / user state doesn't leak."""
    # Re-bind the get_db override to THIS module's engine: other API test
    # modules also override it at import time, and the last import wins, so we
    # re-assert ours per-test to keep the suite isolated when run together.
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


# ---- phone normalization (unit) --------------------------------------------
def test_to_ascii_digits():
    assert to_ascii_digits("۰۹۱۲۳۴۵۶۷۸۹") == "09123456789"


def test_normalize_equivalences():
    canonical = "+989123456789"
    for raw in ["09123456789", "9123456789", "989123456789", "+989123456789",
                "0912 345 6789", "۰۹۱۲۳۴۵۶۷۸۹", "0098 912 345 6789"]:
        assert normalize_phone(raw) == canonical, raw


def test_normalize_rejects_bad():
    for bad in ["", "12345", "08123456789", "+15551234567"]:
        with pytest.raises(ValueError):
            normalize_phone(bad)


# ---- helpers ---------------------------------------------------------------
def _request(phone="09123456789"):
    return client.post("/api/auth/request-otp", json={"phone": phone})


def _verify(phone, code):
    return client.post("/api/auth/verify-otp", json={"phone": phone, "code": code})


# ---- happy path ------------------------------------------------------------
def test_request_returns_dev_code():
    r = _request()
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sent"] is True
    assert body["expires_in"] == 300
    assert body["dev_code"] and len(body["dev_code"]) == 5


def test_full_flow_new_then_existing_user():
    # new user
    code = _request().json()["dev_code"]
    r = _verify("09123456789", code)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["is_new_user"] is True
    assert body["user"]["phone"] == "+989123456789"
    token = body["token"]
    assert token

    # /me with the token
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["phone"] == "+989123456789"

    # second login for same phone -> existing user
    code2 = _request().json()["dev_code"]
    r2 = _verify("09123456789", code2)
    assert r2.status_code == 200
    assert r2.json()["is_new_user"] is False


def test_login_equivalent_phone_formats_same_user():
    code = _request("09123456789").json()["dev_code"]
    id1 = _verify("09123456789", code).json()["user"]["id"]
    code2 = _request("۰۹۱۲۳۴۵۶۷۸۹").json()["dev_code"]  # Persian digits, same number
    id2 = _verify("+98 912 345 6789", code2).json()["user"]["id"]
    assert id1 == id2


# ---- failure modes ---------------------------------------------------------
def test_wrong_code_is_401():
    _request()
    r = _verify("09123456789", "00000")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_OTP"


def test_invalid_phone_is_400():
    r = _request("08123456789")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "BAD_REQUEST"


def test_expired_code_is_rejected():
    code = _request().json()["dev_code"]
    # force-expire the stored code
    with _TestSession() as db:
        otp = db.execute(select(OtpCode)).scalars().first()
        otp.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1)
        db.add(otp)
        db.commit()
    r = _verify("09123456789", code)
    assert r.status_code == 400
    assert "منقضی" in r.json()["error"]["message"]


def test_attempt_cap_burns_code():
    code = _request().json()["dev_code"]
    for _ in range(5):
        assert _verify("09123456789", "99999").status_code == 401
    # even the correct code is now refused (attempt cap hit)
    r = _verify("09123456789", code)
    assert r.status_code == 400


def test_rate_limit_per_phone():
    for _ in range(5):
        assert _request().status_code == 200
    r = _request()
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "OTP_RATE_LIMITED"


# ---- real SMS sender -------------------------------------------------------
def _use_sender(monkeypatch, send):
    from backend.app.config import settings
    from backend.app.services import otp_service

    class _Sender:
        def send(self, phone, code): send(phone, code)

    monkeypatch.setattr(settings, "OTP_SENDER", "farazsms")
    monkeypatch.setattr(otp_service, "get_sms_sender", lambda: _Sender())


def test_real_sender_never_returns_dev_code(monkeypatch):
    sent = []
    _use_sender(monkeypatch, lambda phone, code: sent.append((phone, code)))
    r = _request()
    assert r.status_code == 200, r.text
    assert r.json()["dev_code"] is None
    assert sent and sent[0][0] == "+989123456789"


def test_sms_failure_is_502(monkeypatch):
    from backend.app.services.otp_service import SmsSendError

    def boom(phone, code): raise SmsSendError("farazsms HTTP 401: secret detail")
    _use_sender(monkeypatch, boom)
    r = _request()
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "SMS_PROVIDER_ERROR"
    assert "secret" not in r.text


# ---- /me guard -------------------------------------------------------------
def test_me_requires_valid_token():
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me",
                      headers={"Authorization": "Bearer nonsense"}).status_code == 401
