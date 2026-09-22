#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""API-level tests for the Tutor image-attachment upload and serve endpoints.

No shared `client` / `auth_headers` fixtures exist in this suite yet, so the
app/client/auth wiring below mirrors test_daily_challenge_api.py."""
import io

import pytest
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
from backend.app.config import settings
import backend.app.models.auth              # noqa: F401
import backend.app.models.tutor              # noqa: F401
import backend.app.models.tutor_attachment   # noqa: F401
import backend.app.models.billing            # noqa: F401
from backend.app.models.billing import Plan
from backend.app.services.billing.features import FEATURE_KEYS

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


@pytest.fixture(autouse=True)
def _reset_db():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    # A generous free plan: this module tests upload/serve behavior, not
    # billing caps, so the gated /uploads route needs a plan that never locks.
    db = _TestSession()
    db.add(Plan(key="free", title_fa="رایگان", is_free=True,
               limits={k: {"daily": 9999, "monthly": 99999} for k in FEATURE_KEYS}))
    db.commit()
    db.close()
    yield


@pytest.fixture(autouse=True)
def _tmp_upload_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ATTACHMENT_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ATTACHMENT_URL_SECRET", "test-secret")
    yield


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def auth_headers(client):
    code = client.post("/api/auth/request-otp",
                       json={"phone": "09123456789"}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": "09123456789", "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _png(w=800, h=600) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (30, 90, 60)).save(buf, format="PNG")
    return buf.getvalue()


def test_upload_returns_a_signed_url(client, auth_headers):
    res = client.post("/api/app/tutor/uploads",
                      files={"file": ("x.png", _png(), "image/png")},
                      headers=auth_headers)
    assert res.status_code == 200
    body = res.json()
    assert body["width"] == 800
    assert body["url"].startswith(f"/api/app/tutor/attachments/{body['attachment_id']}?")


def test_upload_requires_auth(client):
    res = client.post("/api/app/tutor/uploads",
                      files={"file": ("x.png", _png(), "image/png")})
    assert res.status_code == 401


def test_upload_rejects_a_non_image_with_persian_copy(client, auth_headers):
    res = client.post("/api/app/tutor/uploads",
                      files={"file": ("x.png", b"definitely not an image", "image/png")},
                      headers=auth_headers)
    assert res.status_code == 400
    assert "عکس" in res.json()["detail"]["message"]


def test_signed_url_serves_the_image_without_a_bearer_token(client, auth_headers):
    body = client.post("/api/app/tutor/uploads",
                       files={"file": ("x.png", _png(), "image/png")},
                       headers=auth_headers).json()
    res = client.get(body["url"])  # no headers: an <img> tag sends none
    assert res.status_code == 200
    assert res.headers["content-type"] == "image/jpeg"
    assert res.content[:2] == b"\xff\xd8"


def test_unsigned_fetch_is_rejected(client, auth_headers):
    body = client.post("/api/app/tutor/uploads",
                       files={"file": ("x.png", _png(), "image/png")},
                       headers=auth_headers).json()
    res = client.get(f"/api/app/tutor/attachments/{body['attachment_id']}")
    assert res.status_code in (401, 403, 422)


def test_tampered_signature_is_rejected(client, auth_headers):
    body = client.post("/api/app/tutor/uploads",
                       files={"file": ("x.png", _png(), "image/png")},
                       headers=auth_headers).json()
    res = client.get(body["url"][:-1] + ("0" if body["url"][-1] != "0" else "1"))
    assert res.status_code == 403
