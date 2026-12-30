#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Task 09: POST/GET /api/app/tutor/turns, validated SSE, mixed photos, corrections, and billing."""
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.api.routes.auth import get_current_user
from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.analytics  # noqa: F401
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.grade_interest  # noqa: F401
import backend.app.models.marketing  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.tutor_turn  # noqa: F401
import backend.app.models.tutor_voice  # noqa: F401
from backend.app.models.analytics import AnalyticsEvent
from backend.app.models.auth import User
from backend.app.models.billing import CreditLedgerEntry, FeatureCreditPrice, Plan
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.schemas.teaching import NextAction, TeachingCard, TeachingStep, TeachingV1
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.features import TUTOR_IMAGE_READ, TUTOR_MESSAGE
from backend.app.services.image_reading_service import ImageUnreadable
from backend.app.services.teaching_generator import GeneratedTeaching


@pytest.fixture
def turn_api_env(tmp_path, monkeypatch):
    import ai.config as CFG

    monkeypatch.setattr(CFG, "get_available_subjects", lambda: ["ریاضی", "فیزیک", "شیمی"])
    monkeypatch.setattr(settings, "PRIMARY_V2_ENABLED", False)

    db_path = tmp_path / "turn_api.sqlite3"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 15},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _):
        dbapi_conn.isolation_level = None
        c = dbapi_conn.cursor()
        c.execute("PRAGMA busy_timeout = 15000")
        c.close()

    @event.listens_for(engine, "begin")
    def _on_begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(engine)

    with Session() as db:
        db.add(
            Plan(
                id="plan-free",
                key="free",
                title_fa="رایگان",
                is_free=True,
                price_rials=0,
                duration_days=30,
                limits={
                    TUTOR_MESSAGE: {"daily": 0, "monthly": 0},
                    TUTOR_IMAGE_READ: {"daily": 0, "monthly": 0},
                },
                period_credits=None,
                welcome_credits=None,
            )
        )
        db.add(FeatureCreditPrice(feature_key=TUTOR_MESSAGE, credits=2))
        db.add(FeatureCreditPrice(feature_key=TUTOR_IMAGE_READ, credits=3))
        u1 = User(
            id="u-main",
            phone="+989120000901",
            display_name="سارا",
            grade="دهم",
            field="ریاضی و فیزیک",
        )
        u2 = User(
            id="u-other",
            phone="+989120000902",
            display_name="رضا",
            grade="دهم",
            field="ریاضی و فیزیک",
        )
        u_inc = User(id="u-inc", phone="+989120000903")
        db.add_all([u1, u2, u_inc])
        db.commit()
        CreditService(db).grant(u1.id, 30, "test balance")
        CreditService(db).grant(u2.id, 30, "test balance")
        repo = TutorRepository(db)
        att = repo.add_attachment(
            user_id=u1.id,
            meta={"id": "att-mix", "mime": "image/jpeg", "bytes": 100,
                  "width": 10, "height": 10, "sha256": "a" * 64},
        )
        att_unreadable = repo.add_attachment(
            user_id=u1.id,
            meta={"id": "att-bad", "mime": "image/jpeg", "bytes": 100,
                  "width": 10, "height": 10, "sha256": "b" * 64},
        )
        voice_other = repo.add_voice(
            user_id=u2.id,
            meta={"id": "v-other", "mime": "audio/webm", "ext": "webm",
                  "bytes": 100, "duration_ms": 1000, "waveform": [], "sha256": "c" * 64},
        )
        db.refresh(u1)
        db.refresh(u2)
        db.refresh(u_inc)
        att_id, att_bad_id, v_other_id = att.id, att_unreadable.id, voice_other.id

    current_holder = {"user": u1}

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: current_holder["user"]
    try:
        yield Session, current_holder, (u1, u2, u_inc), (att_id, att_bad_id, v_other_id), TestClient(app)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _fake_mixed_reading():
    return {
        "kind": "problem",
        "reading": "سؤال ۱ ریاضی، سؤال ۲ فیزیک، سؤال ۳ ریاضی",
        "subject": "",
        "grade_hint": "10",
        "topics": ["معادله", "نیرو"],
        "questions": [
            {"id": "q-1", "num": "۱", "text": "2x + 4 = 10", "subject": "ریاضی", "unclear": False},
            {"id": "q-2", "num": "۲", "text": "F = ma در فیزیک", "subject": "فیزیک", "unclear": False},
            {"id": "q-3", "num": "۳", "text": "3x = 9", "subject": "ریاضی", "unclear": False},
        ],
        "data": {},
        "verbatim": ["2x+4=10", "F=ma", "3x=9"],
        "query": "معادله",
        "unclear": [],
    }


def _fake_bundle(*, user, session, questions, focus=None, reading_text=None, **kwargs):
    cards = []
    sources = [{"chunk_id": "c1", "book": "ریاضی ۱", "grade": "10", "page_start": 10, "content": "حل معادله"}]
    for q in questions:
        cards.append(
            TeachingCard(
                id=q.id,
                number=q.number,
                title=f"حل {q.text[:20]}",
                status="solved",
                steps=[TeachingStep(id=f"{q.id}-s1", body="گام حل [منبع 1]", source_indices=[1])],
                final="پاسخ نهایی",
                suggestions=[NextAction(type="simplify", label="ساده‌تر", prompt="ساده‌تر بگو")],
            )
        )
    return GeneratedTeaching(
        teaching=TeachingV1(version=1, reading=reading_text, cards=cards),
        evidence={"sources": sources},
        grounding_status="grounded",
        answer_meta={"question_type": "step_by_step", "depth": "standard", "grounding_status": "grounded", "mode": "teaching_v1"},
        next_actions=[{"type": "simplify", "label": "ساده‌تر", "prompt": "ساده‌تر بگو"}],
    )


def test_greeting_is_plain_chat_not_a_textbook_question(turn_api_env, monkeypatch):
    from backend.app.services import tutor_dispatch as dispatch_mod

    Session, _, (user, *_), _, client = turn_api_env
    routed = []

    def choose_math(state, questions):
        routed.append(state["student_input"])
        return {k: {"type": "noul", "noul": 0.99 if label == "ریاضی" else 0.01}
                for k, label in state["subjects"].items()}

    monkeypatch.setattr(dispatch_mod, "_default_teaching_fn", _fake_bundle)
    monkeypatch.setattr(dispatch_mod, "_default_decide_fn", choose_math)
    session = None

    def send(text):
        nonlocal session
        payload = {"request_id": str(uuid4()), "text": text}
        if session:
            payload.update(session_id=session["id"], expected_revision=session["subject_revision"])
        response = client.post("/api/app/tutor/turns", json=payload)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["status"] == "done"
        if session:
            assert data["session"]["id"] == session["id"]
        session = data["session"]
        replay = client.post("/api/app/tutor/turns", json=payload)
        assert replay.json()["ai"]["id"] == data["ai"]["id"]
        return data["ai"]

    def check_greeting(text):
        reply = send(text)
        assert reply["text"].startswith("سلام")
        assert reply["answer_meta"]["question_type"] == "greeting"
        assert not reply.get("teaching")
        assert not (reply.get("evidence") or {}).get("sources")

    for text in ("سلام", "سلام پاندا", "سلام عزیزم 👋"):
        check_greeting(text)
    assert not routed
    with Session() as db:
        assert db.query(CreditLedgerEntry).filter_by(user_id=user.id, kind="spend").count() == 0
        assert db.query(TutorMessage).count() == 6

    question = "سلام، معادله 2x = 10 رو حل کن"
    assert send(question)["teaching"]["cards"]
    assert session["subject"] == "ریاضی"
    check_greeting("سلام پاندرا!")
    assert session["subject"] == "ریاضی"
    assert routed == [question]
    with Session() as db:
        assert db.query(CreditLedgerEntry).filter_by(user_id=user.id, kind="spend").count() == 1


def test_greeting_with_photo_still_routes_and_resumes_in_same_chat(turn_api_env, monkeypatch):
    from backend.app.services import tutor_dispatch as dispatch_mod

    _, _, _, (att_id, _, _), client = turn_api_env
    monkeypatch.setattr(dispatch_mod, "_default_teaching_fn", _fake_bundle)
    monkeypatch.setattr(dispatch_mod, "_default_decide_fn", lambda *_: {})

    class Reader:
        def read_neutral(self, *args, **kwargs):
            return _fake_mixed_reading()

    monkeypatch.setattr(dispatch_mod, "_default_reading_service", Reader)
    url = "/api/app/tutor/turns"
    first = client.post(url, json={"request_id": str(uuid4()), "text": "سلام پاندرابات، خوبی؟"}).json()
    session = first["session"]
    assert session["subject_en"] == "unassigned"
    payload = {
        "request_id": str(uuid4()), "session_id": session["id"], "expected_revision": 0,
        "text": "سلام", "attachment_id": att_id,
    }
    assert client.post(url, json=payload).json()["status"] == "needs_subject"
    change = client.patch(f"/api/app/tutor/sessions/{session['id']}/subject",
                          json={"subject": "ریاضی", "expected_revision": 0})
    assert change.status_code == 200
    payload["expected_revision"] = change.json()["subject_revision"]
    answer = client.post(url, json=payload).json()
    assert answer["session"]["id"] == session["id"]
    assert len(answer["ai"]["teaching"]["cards"]) == 2


def test_guest_resume_mixed_photo_then_followup(turn_api_env, monkeypatch):
    from backend.app.services import tutor_dispatch as dispatch_mod

    Session, current, (u1, u2, u_inc), (att_id, _, _), client = turn_api_env
    vision_calls = 0

    class _FakeReader:
        def read_neutral(self, user, attachment, *, user_text=""):
            nonlocal vision_calls
            vision_calls += 1
            return _fake_mixed_reading()

    monkeypatch.setattr(dispatch_mod, "_default_reading_service", lambda: _FakeReader())
    monkeypatch.setattr(dispatch_mod, "_default_teaching_fn", _fake_bundle)
    monkeypatch.setattr(
        dispatch_mod,
        "_default_decide_fn",
        lambda state, questions: {k: {"type": "noul", "noul": 0.50} for k in questions},
    )

    # 1) Mixed photo without subject -> needs_subject, 0 sessions, 0 charges, caches reading.
    req_id = str(uuid4())
    r_wait = client.post(
        "/api/app/tutor/turns",
        json={"request_id": req_id, "text": "حل کن", "attachment_id": att_id},
    )
    assert r_wait.status_code == 200, r_wait.text
    assert r_wait.json()["status"] == "needs_subject"
    assert vision_calls == 1
    with Session() as db:
        assert db.query(TutorSession).count() == 0
        assert db.query(CreditLedgerEntry).filter_by(user_id=u1.id, kind="spend").count() == 0

    # 2) Same request_id with manual_subject="ریاضی" -> reuses cached reading (vision_calls still 1!).
    r_done = client.post(
        "/api/app/tutor/turns",
        json={
            "request_id": req_id,
            "text": "حل کن",
            "attachment_id": att_id,
            "manual_subject": "ریاضی",
        },
    )
    assert r_done.status_code == 200, r_done.text
    body = r_done.json()
    assert body["status"] == "done"
    first_session_id = body["session"]["id"]
    first_ai_id = body["ai"]["id"]
    cards = body["ai"]["teaching"]["cards"]

    # Replay same request_id AFTER attachment is already linked -> still 200 with identical message IDs!
    r_replay = client.post(
        "/api/app/tutor/turns",
        json={
            "request_id": req_id,
            "text": "حل کن",
            "attachment_id": att_id,
            "manual_subject": "ریاضی",
        },
    )
    assert r_replay.status_code == 200
    assert r_replay.json()["ai"]["id"] == first_ai_id

    # Owner GET returns done; foreign user GET returns 404.
    assert client.get(f"/api/app/tutor/turns/{req_id}").json()["ai"]["id"] == first_ai_id
    current["user"] = u2
    assert client.get(f"/api/app/tutor/turns/{req_id}").status_code == 404
    current["user"] = u1

    with Session() as db:
        charges = db.query(CreditLedgerEntry).filter_by(user_id=u1.id, kind="spend").count()
        pending_count = db.query(TutorMessage).filter_by(image_reading_status="pending").count()

    assert (vision_calls, len(cards), charges, pending_count) == (1, 2, 1, 0)
    assert [c["number"] for c in cards] == ["۱", "۳"]

    # 3) Follow-up turn in same session with focus StepRef.
    r_follow = client.post(
        "/api/app/tutor/turns",
        json={
            "request_id": str(uuid4()),
            "session_id": first_session_id,
            "expected_revision": 0,
            "text": "این مرحله را بیشتر توضیح بده",
            "focus": {"message_id": first_ai_id, "question_id": "q-1", "step_id": "q-1-s1"},
        },
    )
    assert r_follow.status_code == 200, r_follow.text
    follow_session_id = r_follow.json()["session"]["id"]
    assert follow_session_id == first_session_id

    # 4) Correction turn (text-only, NO second OCR, charged as tutor.message, NOT tutor.image_read).
    with Session() as db:
        img_debits_before = db.query(CreditLedgerEntry).filter_by(
            user_id=u1.id, kind="spend", feature_key=TUTOR_IMAGE_READ
        ).count()
    r_corr = client.post(
        "/api/app/tutor/turns",
        json={
            "request_id": str(uuid4()),
            "session_id": first_session_id,
            "expected_revision": 0,
            "text": "سؤال ۱ به جای ۲x+4=10 برابر ۲x+6=10 است",
            "correction_of": first_ai_id,
        },
    )
    assert r_corr.status_code == 200, r_corr.text
    assert vision_calls == 1
    with Session() as db:
        img_debits_after = db.query(CreditLedgerEntry).filter_by(
            user_id=u1.id, kind="spend", feature_key=TUTOR_IMAGE_READ
        ).count()
        assert db.get(TutorMessage, first_ai_id) is not None  # previous message intact
    correction_image_debits = img_debits_after - img_debits_before
    assert correction_image_debits == 0


def test_turn_api_guards_refunds_402_422_and_sse(turn_api_env, monkeypatch):
    from backend.app.services import tutor_dispatch as dispatch_mod

    Session, current, (u1, u2, u_inc), (_, att_bad_id, v_other_id), client = turn_api_env

    # Incomplete profile -> 403.
    current["user"] = u_inc
    r_inc = client.post(
        "/api/app/tutor/turns",
        json={"request_id": str(uuid4()), "text": "سلام", "manual_subject": "ریاضی"},
    )
    assert r_inc.status_code == 403
    current["user"] = u1

    # Mutually exclusive attachment_id + voice_id and voice without transcript -> 400.
    assert client.post(
        "/api/app/tutor/turns",
        json={"request_id": str(uuid4()), "text": "x", "attachment_id": "a", "voice_id": "v"},
    ).status_code == 400
    assert client.post(
        "/api/app/tutor/turns",
        json={"request_id": str(uuid4()), "text": "   ", "voice_id": v_other_id},
    ).status_code == 400

    # Foreign voice -> 404.
    assert client.post(
        "/api/app/tutor/turns",
        json={"request_id": str(uuid4()), "text": "صدا", "voice_id": v_other_id, "manual_subject": "ریاضی"},
    ).status_code == 404

    # Unreadable photo -> 422, 0 charges, 0 sessions.
    class _UnreadableReader:
        def read_neutral(self, user, attachment, *, user_text=""):
            raise ImageUnreadable()

    monkeypatch.setattr(dispatch_mod, "_default_reading_service", lambda: _UnreadableReader())
    r_bad_img = client.post(
        "/api/app/tutor/turns",
        json={"request_id": str(uuid4()), "text": "", "attachment_id": att_bad_id, "manual_subject": "ریاضی"},
    )
    assert r_bad_img.status_code == 422
    with Session() as db:
        assert db.query(TutorSession).count() == 0

    # All-blocked / ungrounded answer releases reserved credit and does NOT log answer_completed.
    def _all_blocked(*, user, session, questions, **kwargs):
        return GeneratedTeaching(
            teaching=TeachingV1(
                version=1,
                cards=[
                    TeachingCard(
                        id="q-1", number="۱", title="پیدا نشد",
                        status="insufficient", steps=[], final=None,
                        guidance="در کتاب پیدا نشد", suggestions=[],
                    )
                ],
            ),
            evidence={"sources": []},
            grounding_status="insufficient",
            answer_meta={"grounding_status": "insufficient", "mode": "teaching_v1"},
            next_actions=[],
        )

    monkeypatch.setattr(dispatch_mod, "_default_teaching_fn", _all_blocked)
    with Session() as db:
        bal_before = CreditService(db).balance(u1.id)
    r_ungrounded = client.post(
        "/api/app/tutor/turns",
        json={"request_id": str(uuid4()), "text": "موضوع ناموجود", "manual_subject": "ریاضی"},
    )
    assert r_ungrounded.status_code == 200
    assert r_ungrounded.json()["status"] == "done"
    with Session() as db:
        assert CreditService(db).balance(u1.id) == bal_before
        assert db.query(AnalyticsEvent).filter_by(event_type="answer_completed").count() == 0

    # Insufficient bamboo -> 402.
    monkeypatch.setattr(dispatch_mod, "_default_teaching_fn", _fake_bundle)
    with Session() as db:
        bal = CreditService(db).balance(u1.id)
        CreditService(db).grant(u1.id, -bal, "drain")
    r_402 = client.post(
        "/api/app/tutor/turns",
        json={"request_id": str(uuid4()), "text": "سؤال پولی", "manual_subject": "ریاضی"},
    )
    assert r_402.status_code == 402

    # Validated SSE stream on text turn.
    with Session() as db:
        CreditService(db).grant(u1.id, 10, "refill")
    r_sse = client.post(
        "/api/app/tutor/turns",
        headers={"Accept": "text/event-stream"},
        json={"request_id": str(uuid4()), "text": "معادله خطی", "manual_subject": "ریاضی"},
    )
    assert r_sse.status_code == 200
    assert "text/event-stream" in r_sse.headers["content-type"]
    assert "event: done" in r_sse.text
    assert '"status": "done"' in r_sse.text
