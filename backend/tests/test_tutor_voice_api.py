#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-end tests for Tutor voice upload, signed playback, and linking."""
import io
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth              # noqa: F401
import backend.app.models.billing           # noqa: F401
import backend.app.models.tutor             # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.tutor_voice       # noqa: F401
from backend.app.models.billing import Plan
from backend.app.models.tutor_voice import TutorVoice
from backend.app.services.billing.features import FEATURE_KEYS
from backend.app.services.tutor_rag_service import TutorRagService
from backend.app.services.tutor_service import TutorService

WEBM_SAMPLE = b"\x1a\x45\xdf\xa3" + b"\x00" * 32
MP4_SAMPLE = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 24
OGG_SAMPLE = b"OggS" + b"\x00" * 32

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


@pytest.fixture(autouse=True)
def _reset_db():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    db.add(Plan(key="free", title_fa="رایگان", is_free=True,
                limits={k: {"daily": 9999, "monthly": 99999} for k in FEATURE_KEYS}))
    db.commit()
    db.close()
    yield


@pytest.fixture(autouse=True)
def _tmp_upload_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ATTACHMENT_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ATTACHMENT_URL_SECRET", "voice-test-secret")
    yield


@pytest.fixture
def client():
    return TestClient(app)


def _auth(client: TestClient, phone: str) -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def stub_tutor(monkeypatch):
    monkeypatch.setattr(TutorService, "_plan_turn",
                        lambda self, *a, **kw: {"intent": "followup"})
    monkeypatch.setattr(
        TutorRagService, "direct_reply",
        lambda self, *a, **kw: {
            "text": "پاسخ تستی برای پیام صوتی.",
            "grounding_status": "direct",
            "answer_meta": {"question_type": "conceptual", "depth": "standard",
                            "grounding_status": "direct"},
            "evidence": {"sources": []},
            "next_actions": [],
        },
    )
    monkeypatch.setattr(
        TutorRagService, "direct_reply_stream",
        lambda self, *a, **kw: (
            {
                "grounding_status": "direct",
                "answer_meta": {"question_type": "conceptual", "depth": "standard",
                                "grounding_status": "direct"},
                "evidence": {"sources": []},
                "next_actions": [],
            },
            iter(["پاسخ ", "استریم‌شده."]),
        ),
    )


def test_upload_and_serve_voice_signed_url(client):
    headers = _auth(client, "09121111111")
    res = client.post(
        "/api/app/tutor/voices",
        headers=headers,
        files={"file": ("voice.webm", io.BytesIO(WEBM_SAMPLE), "audio/webm")},
        data={"duration_ms": "7350", "waveform": json.dumps([10, 50, 120, -5])},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["voice_id"]
    assert body["duration_ms"] == 7350
    assert body["waveform"] == [10, 50, 100, 0]
    assert body["url"].startswith(f"/api/app/tutor/voices/{body['voice_id']}?")

    # Signed playback succeeds without Authorization header (<audio> tag).
    play = client.get(body["url"])
    assert play.status_code == 200
    assert play.headers["content-type"].startswith("audio/webm")
    assert play.content == WEBM_SAMPLE

    # Missing or tampered signature is rejected with 403.
    assert client.get(f"/api/app/tutor/voices/{body['voice_id']}").status_code == 403
    assert client.get(body["url"] + "x").status_code == 403


def test_upload_accepts_mp4_and_ogg_and_rejects_invalid(client, monkeypatch):
    headers = _auth(client, "09122222222")
    for name, payload, expected_mime in [
        ("voice.m4a", MP4_SAMPLE, "audio/mp4"),
        ("voice.ogg", OGG_SAMPLE, "audio/ogg"),
    ]:
        r = client.post(
            "/api/app/tutor/voices",
            headers=headers,
            files={"file": (name, io.BytesIO(payload), expected_mime)},
            data={"duration_ms": "3000"},
        )
        assert r.status_code == 200, r.text
        play = client.get(r.json()["url"])
        assert play.status_code == 200
        assert play.headers["content-type"].startswith(expected_mime)

    bad = client.post(
        "/api/app/tutor/voices",
        headers=headers,
        files={"file": ("evil.webm", io.BytesIO(b"not-real-audio-data"), "audio/webm")},
    )
    assert bad.status_code == 400

    monkeypatch.setattr(settings, "VOICE_MAX_BYTES", 16)
    too_big = client.post(
        "/api/app/tutor/voices",
        headers=headers,
        files={"file": ("big.webm", io.BytesIO(WEBM_SAMPLE), "audio/webm")},
    )
    assert too_big.status_code == 400


def test_stream_message_links_voice_and_persists_in_history(client, stub_tutor):
    headers = _auth(client, "09123333333")
    session_id = client.post(
        "/api/app/tutor/sessions", headers=headers, json={"subject": "فیزیک"},
    ).json()["id"]

    up = client.post(
        "/api/app/tutor/voices",
        headers=headers,
        files={"file": ("clip.webm", io.BytesIO(WEBM_SAMPLE), "audio/webm")},
        data={"duration_ms": "4200", "waveform": json.dumps([20, 60, 80])},
    ).json()

    stream = client.post(
        f"/api/app/tutor/sessions/{session_id}/messages/stream",
        headers=headers,
        json={"text": "قانون دوم نیوتن چیه", "voice_id": up["voice_id"]},
    )
    assert stream.status_code == 200, stream.text
    done_payload = None
    for block in stream.text.split("\n\n"):
        if block.startswith("event: done"):
            for line in block.splitlines():
                if line.startswith("data: "):
                    done_payload = json.loads(line[6:])
    assert done_payload is not None
    assert done_payload["user"]["text"] == "قانون دوم نیوتن چیه"
    assert done_payload["user"]["voice_url"].startswith(f"/api/app/tutor/voices/{up['voice_id']}?")
    assert done_payload["user"]["voice_duration_ms"] == 4200
    assert done_payload["user"]["voice_waveform"] == [20, 60, 80]

    # Reloading history returns the same voice metadata.
    msgs = client.get(
        f"/api/app/tutor/sessions/{session_id}/messages", headers=headers,
    ).json()["messages"]
    user_msg = next(m for m in msgs if m["author"] == "user")
    assert user_msg["voice_url"].startswith(f"/api/app/tutor/voices/{up['voice_id']}?")
    assert user_msg["voice_duration_ms"] == 4200
    assert user_msg["voice_waveform"] == [20, 60, 80]

    # Reusing the same voice_id on another message fails.
    reuse = client.post(
        f"/api/app/tutor/sessions/{session_id}/messages",
        headers=headers,
        json={"text": "سوال دوم", "voice_id": up["voice_id"]},
    )
    assert reuse.status_code >= 400

    # Deleting the session cascades and removes the TutorVoice row.
    del_res = client.delete(f"/api/app/tutor/sessions/{session_id}", headers=headers)
    assert del_res.status_code == 204
    db = _TestSession()
    try:
        assert db.get(TutorVoice, up["voice_id"]) is None
    finally:
        db.close()


def test_foreign_voice_id_is_rejected(client, stub_tutor):
    h1 = _auth(client, "09124444444")
    h2 = _auth(client, "09125555555")
    up = client.post(
        "/api/app/tutor/voices",
        headers=h1,
        files={"file": ("clip.webm", io.BytesIO(WEBM_SAMPLE), "audio/webm")},
        data={"duration_ms": "1500"},
    ).json()
    s2 = client.post(
        "/api/app/tutor/sessions", headers=h2, json={"subject": "فیزیک"},
    ).json()["id"]
    res = client.post(
        f"/api/app/tutor/sessions/{s2}/messages",
        headers=h2,
        json={"text": "سلام", "voice_id": up["voice_id"]},
    )
    assert res.status_code >= 400
