#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""/api/referral: summary, check, claim. Dev OTP sender (conftest), no real SMS."""
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth       # noqa: F401
import backend.app.models.referral   # noqa: F401
import backend.app.models.billing    # noqa: F401
from backend.app.models.auth import User
from backend.app.models.referral import Referral
from backend.app.services.referral_service import ReferralService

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
def _reset():
    # re-assert our get_db override: other modules replace it on the shared app
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


def _login(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    tok = client.post("/api/auth/verify-otp", json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {tok}"}


def test_summary_creates_code_and_link():
    h = _login()
    body = client.get("/api/referral", headers=h).json()
    assert len(body["code"]) == 6
    assert body["link"] == f"https://app.pandrabot.ir/?ref={body['code']}"
    assert (body["invited"], body["activated"], body["bamboo_earned"]) == (0, 0, 0)
    assert body["monthly_cap"] == 10 and body["monthly_used"] == 0
    assert body["invitees"] == []
    # committed: the same code comes back
    assert client.get("/api/referral", headers=h).json()["code"] == body["code"]


def test_summary_masks_incomplete_invitee_phone():
    inviter = _login("09120000001")
    code = client.get("/api/referral", headers=inviter).json()["code"]
    invitee = _login("09129998845")
    assert client.post("/api/referral/claim", json={"code": code},
                       headers=invitee).status_code == 200
    resp = client.get("/api/referral", headers=inviter)
    body = resp.json()
    assert body["invited"] == 1
    item = body["invitees"][0]
    assert item["label"] == "0912•••45"
    assert item["status"] == "pending" and item["bamboo"] == 0
    assert "9129998845" not in resp.text


def test_summary_bamboo_from_actual_grants():
    inviter = _login("09120000001")
    code = client.get("/api/referral", headers=inviter).json()["code"]
    invitee = _login("09129998845")
    client.post("/api/referral/claim", json={"code": code}, headers=invitee)
    db = _TestSession()
    try:
        ref = db.scalar(select(Referral))
        invitee_id = ref.invitee_id
        svc = ReferralService(db)
        svc.on_level_reached(invitee_id, 1, 3)
        db.commit()
    finally:
        db.close()
    body = client.get("/api/referral", headers=inviter).json()
    assert body["activated"] == 1 and body["bamboo_earned"] == 30
    assert body["monthly_used"] == 1
    assert body["invitees"][0]["status"] == "activated"
    assert body["invitees"][0]["bamboo"] == 30


def test_check_and_claim_roundtrip():
    inviter = _login("09120000001")
    code = client.get("/api/referral", headers=inviter).json()["code"]
    invitee = _login("09129998845")
    r = client.get("/api/referral/check", params={"code": code.lower()}, headers=invitee)
    assert r.status_code == 200 and r.json() == {"valid": True}
    r = client.post("/api/referral/claim", json={"code": code}, headers=invitee)
    assert r.status_code == 200 and r.json() == {"claimed": True}
    # retry with the same code is a no-op success
    assert client.post("/api/referral/claim", json={"code": code},
                       headers=invitee).json() == {"claimed": True}


def test_claim_errors_carry_codes():
    h = _login()
    own = client.get("/api/referral", headers=h).json()["code"]
    r = client.post("/api/referral/claim", json={"code": own}, headers=h)
    assert r.status_code == 400 and r.json()["error"]["code"] == "REFERRAL_SELF"
    r = client.get("/api/referral/check", params={"code": "ZZZZZZ"}, headers=h)
    assert r.status_code == 400 and r.json()["error"]["code"] == "REFERRAL_INVALID"


def test_referral_routes_require_auth():
    assert client.get("/api/referral").status_code == 401
    assert client.get("/api/referral/check", params={"code": "ABC234"}).status_code == 401
    assert client.post("/api/referral/claim", json={"code": "ABC234"}).status_code == 401
