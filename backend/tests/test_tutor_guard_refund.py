#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verify non-billable guard/refusal tutor turns refund their reserved bamboo."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.progress  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
from backend.app.models.billing import FeatureCreditPrice, Plan
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.tutor_rag_service import TutorRagService
import backend.app.services.tutor_service as tutor_service_mod

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


def _override_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)


@pytest.fixture(autouse=True)
def _seed_billing():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    try:
        # Free plan has no daily quota for tutor.message so every turn pays with bamboo.
        db.add(Plan(key="free", title_fa="رایگان", is_free=True, limits={}))
        db.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
        db.commit()
    finally:
        db.close()
    yield


def _login_and_auth(phone: str, bamboo: int = 10) -> tuple[dict, str]:
    r = client.post("/api/auth/request-otp", json={"phone": phone})
    assert r.status_code == 200
    code = r.json()["dev_code"]
    v = client.post("/api/auth/verify-otp", json={"phone": phone, "code": code})
    assert v.status_code == 200
    headers = {"Authorization": f"Bearer {v.json()['token']}"}
    u = client.patch("/api/auth/me", json={
        "display_name": "تست", "grade": "دهم", "field": "علوم تجربی",
    }, headers=headers)
    assert u.status_code == 200
    uid = u.json()["id"]
    db = _TestSession()
    try:
        CreditService(db).grant(uid, bamboo, "test_seed")
    finally:
        db.close()
    return headers, uid


def _balance(uid: str) -> int:
    db = _TestSession()
    try:
        return CreditService(db).balance(uid)
    finally:
        db.close()


@pytest.mark.parametrize("intent,method,status,phone", [
    ("unrelated", "unrelated_reply", "unrelated", "09981110001"),
    ("off_subject", "off_subject_reply", "off_subject", "09981110002"),
])
def test_post_message_refunds_bamboo_on_guard_refusal(monkeypatch, intent, method, status, phone):
    monkeypatch.setattr(tutor_service_mod, "classify_intent",
                        lambda *a, **k: {"intent": intent, "detected_subject": "ریاضی"})
    monkeypatch.setattr(TutorRagService, method, lambda self, *a, **k: {
        "text": "راهنمایی دوستانه",
        "grounding_status": status,
        "sources": [],
        "evidence": {"sources": []},
        "answer_meta": {"grounding_status": status},
    })
    headers, uid = _login_and_auth(phone)
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=headers).json()["id"]
    before = _balance(uid)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages", json={"text": "سلام"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["ai"]["answer_meta"]["grounding_status"] == status
    assert _balance(uid) == before


def test_post_message_refunds_bamboo_on_insufficient(monkeypatch):
    monkeypatch.setattr(tutor_service_mod, "classify_intent",
                        lambda *a, **k: {"intent": "rag_question", "standalone_query": "x"})
    monkeypatch.setattr(TutorRagService, "generate_reply", lambda self, *a, **k: {
        "text": "در کتاب پیدا نشد.",
        "grounding_status": "insufficient",
        "sources": [],
        "evidence": {"sources": []},
        "answer_meta": {"grounding_status": "insufficient"},
    })
    headers, uid = _login_and_auth("09981110003")
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=headers).json()["id"]
    before = _balance(uid)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages", json={"text": "x"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["ai"]["answer_meta"]["grounding_status"] == "insufficient"
    assert _balance(uid) == before


def test_post_message_still_charges_on_grounded_answer(monkeypatch):
    monkeypatch.setattr(tutor_service_mod, "classify_intent",
                        lambda *a, **k: {"intent": "rag_question", "standalone_query": "مول چیه"})
    monkeypatch.setattr(TutorRagService, "generate_reply", lambda self, *a, **k: {
        "text": "مول یکای شمارش ذرات است [منبع 1].",
        "grounding_status": "grounded",
        "sources": [],
        "evidence": {"sources": [{"content": "x"}]},
        "answer_meta": {"grounding_status": "grounded"},
    })
    headers, uid = _login_and_auth("09982223344")
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=headers).json()["id"]
    before = _balance(uid)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages", json={"text": "مول چیه"}, headers=headers)
    assert r.status_code == 200, r.text
    assert _balance(uid) == before - 1


def test_stream_message_refunds_bamboo_on_unrelated(monkeypatch):
    monkeypatch.setattr(tutor_service_mod, "classify_intent",
                        lambda *a, **k: {"intent": "unrelated"})
    monkeypatch.setattr(TutorRagService, "unrelated_reply_stream", lambda self, *a, **k: (
        {"grounding_status": "unrelated", "sources": [], "evidence": {"sources": []},
         "answer_meta": {"grounding_status": "unrelated"}},
        iter(["سلام! ", "هر سؤالی از شیمی داری بپرس."]),
    ))
    headers, uid = _login_and_auth("09983334455")
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=headers).json()["id"]
    before = _balance(uid)
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "سلام خوبی؟"}, headers=headers) as r:
        assert r.status_code == 200
        body = "".join(r.iter_text())
    assert "event: done" in body
    assert _balance(uid) == before


def test_stream_message_refunds_bamboo_on_empty_uncited_insufficient(monkeypatch):
    def _uncited_empty(self, *a, **k):
        return ({"grounding_status": "grounded", "sources": [{"content": "x"}],
                 "evidence": {"sources": [{"content": "x"}]},
                 "answer_meta": {"grounding_status": "grounded"}},
                iter(["[منبع ۹]"]))

    def _events(self, *a, **k):
        return _uncited_empty(self, *a, **k)
        yield  # pragma: no cover

    monkeypatch.setattr(tutor_service_mod, "classify_intent",
                        lambda *a, **k: {"intent": "rag_question", "standalone_query": "x"})
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _events)
    headers, uid = _login_and_auth("09984445566")
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=headers).json()["id"]
    before = _balance(uid)
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "اسید چیه؟"}, headers=headers) as r:
        assert r.status_code == 200
        body = "".join(r.iter_text())
    assert "event: done" in body
    assert '"grounding_status": "insufficient"' in body or '"grounding_status":"insufficient"' in body
    assert _balance(uid) == before


def test_stream_message_keeps_nonempty_uncited_reply_as_direct_and_charges(monkeypatch):
    def _uncited(self, *a, **k):
        return ({"grounding_status": "grounded", "sources": [{"content": "x"}],
                 "evidence": {"sources": [{"content": "x"}]},
                 "answer_meta": {"grounding_status": "grounded"}},
                iter(["پاسخ آموزشی بدون ارجاع"]))

    def _events(self, *a, **k):
        return _uncited(self, *a, **k)
        yield  # pragma: no cover

    monkeypatch.setattr(tutor_service_mod, "classify_intent",
                        lambda *a, **k: {"intent": "rag_question", "standalone_query": "x"})
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _events)
    headers, uid = _login_and_auth("09984445567")
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=headers).json()["id"]
    before = _balance(uid)
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "اسید چیه؟"}, headers=headers) as r:
        assert r.status_code == 200
        body = "".join(r.iter_text())
    assert "event: done" in body
    assert '"grounding_status": "direct"' in body or '"grounding_status":"direct"' in body
    assert "پاسخ آموزشی بدون ارجاع" in body
    assert _balance(uid) == before - 1


def test_stream_message_still_charges_on_grounded_cited_answer(monkeypatch):
    def _cited(self, *a, **k):
        return ({"grounding_status": "grounded", "sources": [{"content": "x"}],
                 "evidence": {"sources": [{"content": "x"}]},
                 "answer_meta": {"grounding_status": "grounded"}},
                iter(["مول یکای شمارش ذرات است ", "[منبع 1]."]))

    def _events(self, *a, **k):
        return _cited(self, *a, **k)
        yield  # pragma: no cover

    monkeypatch.setattr(tutor_service_mod, "classify_intent",
                        lambda *a, **k: {"intent": "rag_question", "standalone_query": "مول چیه"})
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _events)
    headers, uid = _login_and_auth("09985556677")
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=headers).json()["id"]
    before = _balance(uid)
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "مول چیه؟"}, headers=headers) as r:
        assert r.status_code == 200
        body = "".join(r.iter_text())
    assert "event: done" in body
    assert '"grounding_status": "grounded"' in body or '"grounding_status":"grounded"' in body
    assert _balance(uid) == before - 1
