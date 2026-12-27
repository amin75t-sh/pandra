#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The chat quiz is built from the right sources, not from stale evidence.

Regression for a live session: a direct/ungrounded math answer (sources=0)
followed by «میشه یه سوال دیگه بگی» must not reuse older, unrelated evidence
that a follow-up reply merely inherited.
"""
import pytest

from backend.tests.test_tutor import (  # noqa: F401  (shared TestClient + DB)
    client, _auth, _login, _TestSession, _override_db)
from backend.app.services.tutor_rag_service import TutorRagService
from backend.app.services import tutor_service as TS
from backend.app.models.billing import Plan
from backend.app.services.billing.features import FEATURE_KEYS
from backend.app.main import app
from backend.app.database import get_db


@pytest.fixture(autouse=True)
def _ensure_free_plan():
    app.dependency_overrides[get_db] = _override_db
    db = _TestSession()
    try:
        if not db.query(Plan).filter_by(key="free").first():
            db.add(Plan(key="free", title_fa="رایگان", is_free=True,
                        limits={k: {"daily": 9999, "monthly": 99999}
                                for k in FEATURE_KEYS}))
            db.commit()
    finally:
        db.close()
    yield


def test_quiz_uses_router_topic_and_skips_stale_followup_evidence(monkeypatch):
    stale = [{"chunk_id": "stale-1", "content": "متن تناسب و جایگشت",
              "book": "ریاضی ۱", "grade": "10", "page_start": 133}]
    quiz_calls = []

    def _generate_reply(self, subject, text, role="student", history=None,
                        plan=None, original_text=None, grade=None, field=None,
                        **kw):
        if text == "مثال تناسب":
            return {"text": "جواب تناسب [منبع ۱]", "grounding_status": "grounded",
                    "sources": stale}
        # the airplane answer is demoted/direct: no book sources
        return {"text": "سرعت متوسط ۸۰۰ است.", "grounding_status": "direct",
                "sources": []}

    def _direct_reply(self, subject, text, history=None, plan=None, **kw):
        return {"text": "باشه، صورت تمرین را بفرست.", "grounding_status": "direct",
                "sources": []}

    def _quiz_reply(self, subject, sources, difficulty="medium", topic="",
                    **kw):
        quiz_calls.append({"subject": subject, "sources": sources,
                           "topic": topic, "difficulty": difficulty})
        question = {"question": "سرعت متوسط چگونه حساب می‌شود؟",
                    "options": ["جابه‌جایی تقسیم بر زمان", "زمان تقسیم بر جابه‌جایی",
                                "جابه‌جایی ضرب در زمان", "زمان ضرب در شتاب"],
                    "correct_index": 0, "explanation": "x", "difficulty": "medium",
                    "source_chunk_ids": ["fresh-1"], "status": "asked",
                    "selected_index": None}
        return {"text": question["question"], "grounding_status": "quiz",
                "sources": [], "evidence": {"sources": []}, "quiz": question,
                "answer_meta": {"question_type": "quick_check", "depth": "brief",
                                "grounding_status": "quiz"}}

    monkeypatch.setattr(TutorRagService, "generate_reply", _generate_reply)
    monkeypatch.setattr(TutorRagService, "direct_reply", _direct_reply)
    monkeypatch.setattr(TutorRagService, "quiz_reply", _quiz_reply)

    def _classify(msg, history=None, subject=None, **kw):
        if msg == "مثال تناسب":
            return {"intent": "rag_question", "standalone_query": msg,
                    "reason": "t", "question_type": "calculation",
                    "answer_depth": "standard"}
        if msg == "نه این نیست":
            return {"intent": "followup", "standalone_query": msg, "reason": "t",
                    "question_type": "followup", "answer_depth": "standard"}
        if msg.startswith("هواپیمای"):
            return {"intent": "rag_question", "standalone_query": msg,
                    "reason": "t", "question_type": "calculation",
                    "answer_depth": "standard"}
        if msg == "میشه یه سوال دیگه بگی":
            return {"intent": "quiz_request", "standalone_query": msg,
                    "topic": "سرعت متوسط", "difficulty": "medium",
                    "reason": "t", "question_type": "quick_check",
                    "answer_depth": "brief"}
        return {"intent": "rag_question", "standalone_query": msg, "reason": "t"}

    monkeypatch.setattr(TS, "classify_intent", _classify)
    h = _auth(_login(phone="09990000123"))
    sid = client.post("/api/app/tutor/sessions", json={"subject": "ریاضی"},
                      headers=h).json()["id"]

    for text in ("مثال تناسب",
                 "نه این نیست",
                 "هواپیمای ۱۲۰۰ کیلومتر را در ۱ ساعت و ۳۰ دقیقه طی می‌کند"):
        r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                        json={"text": text}, headers=h)
        assert r.status_code == 200, r.text

    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "میشه یه سوال دیگه بگی"}, headers=h)
    assert r.status_code == 200, r.text
    assert len(quiz_calls) == 1
    assert quiz_calls[0]["topic"] == "سرعت متوسط"
    assert quiz_calls[0]["sources"] == []   # stale followup evidence is not reused
    body = r.json()["ai"]
    assert body["text"] == "سرعت متوسط چگونه حساب می‌شود؟"
    assert body["quiz"]["question"] == "سرعت متوسط چگونه حساب می‌شود؟"
