#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Task 18: End-to-end chat-first release integration and migration checks."""
import shutil
import sqlite3
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import sessionmaker

import backend.app.database as database_mod
import backend.app.models.analytics  # noqa: F401
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.grade_interest  # noqa: F401
import backend.app.models.marketing  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.tutor_turn  # noqa: F401
import backend.app.models.tutor_voice  # noqa: F401
from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models.analytics import AnalyticsAccountAttribution, AnalyticsEvent
from backend.app.models.auth import User
from backend.app.models.billing import CreditLedgerEntry, FeatureCreditPrice, Plan
from backend.app.models.grade_interest import GradeInterest
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.schemas.teaching import NextAction, TeachingCard, TeachingStep, TeachingV1
from backend.app.services import tutor_dispatch as dispatch_mod
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.features import TUTOR_IMAGE_READ, TUTOR_MESSAGE
from backend.app.services.teaching_generator import GeneratedTeaching
from backend.app.services.tutor_rag_service import TutorRagService


def _make_sqlite_engine(db_path):
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 15},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _):
        dbapi_conn.isolation_level = None
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA busy_timeout = 15000")
        cursor.close()

    @event.listens_for(engine, "begin")
    def _on_begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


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
    sources = [
        {
            "chunk_id": "c1",
            "book": "ریاضی ۱",
            "grade": "10",
            "page_start": 10,
            "content": "حل معادله خطی",
        }
    ]
    cards = [
        TeachingCard(
            id=q.id,
            number=q.number,
            title=f"حل {q.text[:20]}",
            status="solved",
            steps=[TeachingStep(id=f"{q.id}-s1", body="گام حل [منبع 1]", source_indices=[1])],
            final="پاسخ نهایی",
            suggestions=[NextAction(type="simplify", label="ساده‌تر", prompt="ساده‌تر بگو")],
        )
        for q in questions
    ]
    return GeneratedTeaching(
        teaching=TeachingV1(version=1, reading=reading_text, cards=cards),
        evidence={"sources": sources},
        grounding_status="grounded",
        answer_meta={
            "question_type": "step_by_step",
            "depth": "standard",
            "grounding_status": "grounded",
            "mode": "teaching_v1",
        },
        next_actions=[{"type": "simplify", "label": "ساده‌تر", "prompt": "ساده‌تر بگو"}],
    )


def test_upgrade_retry_and_legacy_history(tmp_path, monkeypatch):
    import ai.config as CFG

    monkeypatch.setattr(CFG, "get_available_subjects", lambda: ["ریاضی", "فیزیک", "شیمی"])
    monkeypatch.setattr(settings, "PRIMARY_V2_ENABLED", False)
    monkeypatch.setattr(settings, "OTP_DEV_MODE", True)
    monkeypatch.setattr(settings, "OTP_SENDER", "dev_log")

    db_path = tmp_path / "release.sqlite3"
    engine = _make_sqlite_engine(db_path)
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
        db.commit()

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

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
        "_default_classify_fn",
        lambda svc, user, session, text, history, notes: {
            "intent": "rag_question", "standalone_query": text, "reason": "test",
            "question_type": "conceptual", "answer_depth": "standard",
            "learning_signals": [], "next_action_types": [], "roadmap": {},
        },
    )
    monkeypatch.setattr(
        dispatch_mod,
        "_default_decide_fn",
        lambda state, questions: {k: {"type": "noul", "noul": 0.50} for k in questions},
    )
    monkeypatch.setattr(
        TutorRagService,
        "generate_image_teaching_reply",
        lambda self, *args, **kwargs: {
            "text": "پاسخ تأییدشدهٔ قدیمی بر اساس کتاب [منبع 1]",
            "grounding_status": "grounded",
            "answer_meta": {
                "question_type": "image",
                "depth": "standard",
                "grounding_status": "grounded",
            },
            "evidence": {
                "sources": [
                    {
                        "chunk_id": "c-legacy",
                        "book": "ریاضی ۱",
                        "grade": "10",
                        "page_start": 12,
                        "content": "روش حل معادله",
                    }
                ]
            },
            "next_actions": [],
        },
    )

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)
    try:
        # 1) Guest visit + allowed closed-vocabulary events.
        v_res = client.post(
            "/api/app/analytics/visits",
            json={
                "install_id": "inst-release-1",
                "open_id": "open-release-1",
                "channel": "web",
                "version": "1.0.0",
            },
        )
        assert v_res.status_code == 200, v_res.text
        visit_token = v_res.json()["token"]
        for ev_type, entry, kind in [
            ("home_viewed", "signin", None),
            ("draft_started", "send", "text"),
            ("photo_selected", "send", "photo"),
            ("auth_opened", "send", "photo"),
        ]:
            payload = {"event_id": f"ev-{ev_type}", "type": ev_type, "entry": entry}
            if kind:
                payload["input_kind"] = kind
            r_ev = client.post(
                "/api/app/analytics/visits/events",
                headers={"Visit-Token": visit_token},
                json=payload,
            )
            assert r_ev.status_code == 204, r_ev.text

        # 2) Dev OTP login: wrong code rejected, valid code binds visit.
        otp_req = client.post("/api/auth/request-otp", json={"phone": "09120001801"})
        assert otp_req.status_code == 200, otp_req.text
        dev_code = otp_req.json()["dev_code"]
        assert dev_code

        bad_verify = client.post(
            "/api/auth/verify-otp",
            json={"phone": "09120001801", "code": "00000", "visit_token": visit_token},
        )
        assert bad_verify.status_code == 401

        good_verify = client.post(
            "/api/auth/verify-otp",
            json={"phone": "09120001801", "code": dev_code, "visit_token": visit_token},
        )
        assert good_verify.status_code == 200, good_verify.text
        token1 = good_verify.json()["token"]
        user1_id = good_verify.json()["user"]["id"]
        h1 = {"Authorization": f"Bearer {token1}"}

        with Session() as db:
            assert db.query(AnalyticsAccountAttribution).count() == 1
            CreditService(db).grant(user1_id, 5, "release test balance")

        # 3) Capabilities + idempotent grade interest + incomplete profile blocked.
        cap = client.get("/api/auth/capabilities", headers=h1)
        assert cap.status_code == 200, cap.text
        assert len(cap.json()["grades"]) == 12

        gi1 = client.post("/api/auth/grade-interest", headers=h1, json={"grade": 7})
        gi2 = client.post("/api/auth/grade-interest", headers=h1, json={"grade": 7})
        assert gi1.status_code == 200 and gi1.json() == {"registered": True}
        assert gi2.status_code == 200 and gi2.json() == {"registered": True}
        with Session() as db:
            assert db.query(GradeInterest).filter_by(user_id=user1_id, grade=7).count() == 1
            assert db.get(User, user1_id).grade is None

        inc_turn = client.post(
            "/api/app/tutor/turns",
            headers=h1,
            json={"request_id": str(uuid4()), "text": "سلام"},
        )
        assert 400 <= inc_turn.status_code < 500
        with Session() as db:
            assert db.query(CreditLedgerEntry).filter_by(user_id=user1_id, kind="spend").count() == 0

        prof = client.patch(
            "/api/auth/me",
            headers=h1,
            json={"display_name": "سارا", "grade": "دهم", "field": "ریاضی و فیزیک"},
        )
        assert prof.status_code == 200 and prof.json()["is_complete"] is True

        # 4) Mixed-subject photo -> needs_subject -> manual choice reuses cached OCR.
        with Session() as db:
            att = TutorRepository(db).add_attachment(
                user_id=user1_id,
                meta={
                    "id": "att-release-mix",
                    "mime": "image/jpeg",
                    "bytes": 120,
                    "width": 10,
                    "height": 10,
                    "sha256": "d" * 64,
                },
            )
            att_id = att.id

        r1 = str(uuid4())
        wait_res = client.post(
            "/api/app/tutor/turns",
            headers=h1,
            json={"request_id": r1, "text": "حل کن", "attachment_id": att_id},
        )
        assert wait_res.status_code == 200, wait_res.text
        assert wait_res.json()["status"] == "needs_subject"
        assert vision_calls == 1
        with Session() as db:
            assert db.query(TutorSession).count() == 0
            assert db.query(CreditLedgerEntry).filter_by(user_id=user1_id, kind="spend").count() == 0

        done_res = client.post(
            "/api/app/tutor/turns",
            headers=h1,
            json={
                "request_id": r1,
                "text": "حل کن",
                "attachment_id": att_id,
                "manual_subject": "ریاضی",
            },
        )
        assert done_res.status_code == 200, done_res.text
        done_body = done_res.json()
        assert done_body["status"] == "done"
        assert vision_calls == 1
        sid = done_body["session"]["id"]
        ai_id = done_body["ai"]["id"]
        rev = done_body["session"]["subject_revision"]
        solved_cards = [c for c in done_body["ai"]["teaching"]["cards"] if c["status"] == "solved"]
        assert [c["number"] for c in solved_cards] == ["۱", "۳"]
        saved_solution_cards = len(solved_cards)

        # 5) Display witness deduped across reload.
        for _ in range(2):
            ev_seen = client.post(
                "/api/app/analytics/events",
                headers=h1,
                json={"event_type": "first_step_seen", "session_id": sid, "message_id": ai_id},
            )
            assert ev_seen.status_code == 204, ev_seen.text
        with Session() as db:
            display_witnesses = (
                db.query(AnalyticsEvent).filter_by(event_type="first_step_seen").count()
            )
            billed_turns = (
                db.query(CreditLedgerEntry)
                .filter_by(user_id=user1_id, kind="spend", feature_key=TUTOR_IMAGE_READ)
                .count()
            )

        # 6) Replay after simulated dropped response returns identical AI id, no double charge.
        replay = client.post(
            "/api/app/tutor/turns",
            headers=h1,
            json={
                "request_id": r1,
                "text": "حل کن",
                "attachment_id": att_id,
                "manual_subject": "ریاضی",
            },
        )
        assert replay.status_code == 200 and replay.json()["ai"]["id"] == ai_id
        poll = client.get(f"/api/app/tutor/turns/{r1}", headers=h1)
        assert poll.status_code == 200 and poll.json()["ai"]["id"] == ai_id
        with Session() as db:
            billed_turns = (
                db.query(CreditLedgerEntry)
                .filter_by(user_id=user1_id, kind="spend", feature_key=TUTOR_IMAGE_READ)
                .count()
            )

        # 7) Text-only correction: no second OCR, charges TUTOR_MESSAGE (2), keeps subject.
        r2 = str(uuid4())
        corr = client.post(
            "/api/app/tutor/turns",
            headers=h1,
            json={
                "request_id": r2,
                "session_id": sid,
                "expected_revision": rev,
                "text": "منظورم معادله اول بود",
                "correction_of": ai_id,
            },
        )
        assert corr.status_code == 200, corr.text
        assert vision_calls == 1
        no_automatic_subject_switch = corr.json()["session"]["subject"] == "ریاضی"
        with Session() as db:
            assert (
                db.query(CreditLedgerEntry)
                .filter_by(user_id=user1_id, kind="spend", feature_key=TUTOR_MESSAGE)
                .count()
                == 1
            )

        # 8) Balance is now 0 -> next turn returns 402.
        r3 = str(uuid4())
        low_bal = client.post(
            "/api/app/tutor/turns",
            headers=h1,
            json={
                "request_id": r3,
                "session_id": sid,
                "expected_revision": corr.json()["session"]["subject_revision"],
                "text": "سؤال بعدی",
            },
        )
        assert low_bal.status_code == 402, low_bal.text

        # 9) Legacy client readability & legacy pending reading confirmation.
        hist = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h1)
        assert hist.status_code == 200, hist.text
        ai_msgs = [m for m in hist.json()["messages"] if m["author"] == "ai"]
        old_client_readable = bool(ai_msgs and ai_msgs[0]["text"].strip())

        with Session() as db:
            repo = TutorRepository(db)
            repo.add_message(session_id=sid, author="user", text="عکس قدیمی")
            pending_ai = repo.add_message(
                session_id=sid,
                author="ai",
                text="از تصویر خواندم: 2x = 8",
                image_reading={
                    "kind": "problem",
                    "reading": "2x = 8",
                    "subject": "ریاضی",
                    "grade_hint": "10",
                    "topics": ["معادله"],
                    "questions": [{"num": "۱", "text": "2x = 8"}],
                    "data": {},
                    "verbatim": ["2x = 8"],
                    "query": "حل معادله",
                    "unclear": [],
                },
                image_reading_status="pending",
            )
            pending_msg_id = pending_ai.id

        confirm = client.post(
            f"/api/app/tutor/sessions/{sid}/messages/{pending_msg_id}/confirm-reading",
            headers=h1,
        )
        old_pending_confirmable = confirm.status_code == 200 and bool(
            confirm.json()["ai"]["text"].strip()
        )

        # 10) Switching account leaks nothing from user 1.
        otp2 = client.post("/api/auth/request-otp", json={"phone": "09120001802"})
        assert otp2.status_code == 200
        v2 = client.post(
            "/api/auth/verify-otp",
            json={"phone": "09120001802", "code": otp2.json()["dev_code"]},
        )
        assert v2.status_code == 200
        h2 = {"Authorization": f"Bearer {v2.json()['token']}"}
        p2 = client.patch(
            "/api/auth/me",
            headers=h2,
            json={"display_name": "مریم", "grade": "دهم", "field": "ریاضی و فیزیک"},
        )
        assert p2.status_code == 200
        no_leaked_draft = (
            client.get(f"/api/app/tutor/turns/{r1}", headers=h2).status_code == 404
            and client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h2).status_code == 404
            and client.get("/api/app/tutor/sessions", headers=h2).json()["sessions"] == []
        )

        assert (saved_solution_cards, billed_turns, display_witnesses) == (2, 1, 1)
        assert old_client_readable and old_pending_confirmable
        assert no_leaked_draft and no_automatic_subject_switch
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_migration_idempotent_and_rollback_on_copy(tmp_path, monkeypatch):
    legacy_path = tmp_path / "legacy.sqlite3"
    backup_path = tmp_path / "legacy_backup.sqlite3"
    migrated_path = tmp_path / "migrated.sqlite3"
    rolled_back_path = tmp_path / "rolled_back.sqlite3"

    conn = sqlite3.connect(legacy_path)
    try:
        conn.executescript(
            """
            CREATE TABLE users (
                id VARCHAR(36) NOT NULL PRIMARY KEY,
                phone VARCHAR(20) NOT NULL UNIQUE,
                display_name VARCHAR(80),
                grade VARCHAR(30),
                field VARCHAR(60),
                is_admin BOOLEAN DEFAULT 0,
                created_at DATETIME
            );
            CREATE TABLE tutor_sessions (
                id VARCHAR(36) NOT NULL PRIMARY KEY,
                user_id VARCHAR(36),
                subject VARCHAR(80),
                subject_en VARCHAR(40),
                title VARCHAR(120),
                created_at DATETIME,
                updated_at DATETIME
            );
            CREATE TABLE tutor_messages (
                id VARCHAR(36) NOT NULL PRIMARY KEY,
                session_id VARCHAR(36),
                author VARCHAR(16),
                text TEXT,
                created_at DATETIME
            );
            INSERT INTO users (id, phone, display_name, grade, field, is_admin)
            VALUES ('legacy-u1', '+989120001899', 'علی', 'دهم', 'ریاضی و فیزیک', 0);
            INSERT INTO tutor_sessions (id, user_id, subject, subject_en, title)
            VALUES ('legacy-s1', 'legacy-u1', 'ریاضی', 'math', 'تمرین قدیمی');
            INSERT INTO tutor_messages (id, session_id, author, text)
            VALUES ('legacy-m1', 'legacy-s1', 'user', 'سلام'),
                   ('legacy-m2', 'legacy-s1', 'ai', 'پاسخ قدیمی');
            """
        )
        conn.commit()
    finally:
        conn.close()

    shutil.copy2(legacy_path, backup_path)
    shutil.copy2(legacy_path, migrated_path)

    # Match backend/app/database.py's SQLite engine configuration (deferred tx):
    # _sync_missing_columns() inspects via a second connection inside bind.begin().
    test_engine = create_engine(
        f"sqlite:///{migrated_path}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    test_session_local = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, future=True
    )
    monkeypatch.setattr(database_mod, "engine", test_engine)
    monkeypatch.setattr(database_mod, "SessionLocal", test_session_local)

    try:
        database_mod.init_db()
        database_mod.init_db()

        insp = inspect(test_engine)
        tables = set(insp.get_table_names())
        for table_name in (
            "grade_interests",
            "analytics_visits",
            "analytics_visit_events",
            "analytics_account_attributions",
            "tutor_turns",
        ):
            assert table_name in tables

        session_cols = {c["name"] for c in insp.get_columns("tutor_sessions")}
        message_cols = {c["name"] for c in insp.get_columns("tutor_messages")}
        assert "subject_revision" in session_cols
        assert "subject_at_send" in message_cols
        assert "teaching" in message_cols

        with test_session_local() as db:
            user = db.get(User, "legacy-u1")
            sess = db.get(TutorSession, "legacy-s1")
            msgs = db.query(TutorMessage).filter_by(session_id="legacy-s1").all()
            assert user is not None and user.display_name == "علی"
            assert sess is not None and sess.subject == "ریاضی"
            assert {m.id for m in msgs} == {"legacy-m1", "legacy-m2"}
    finally:
        test_engine.dispose()

    # Rollback drill on copy: restore pre-migration backup and verify untouched schema/data.
    shutil.copy2(backup_path, rolled_back_path)
    rb_conn = sqlite3.connect(rolled_back_path)
    try:
        rb_tables = {
            row[0]
            for row in rb_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "tutor_turns" not in rb_tables
        assert "analytics_visits" not in rb_tables
        sess_cols = {row[1] for row in rb_conn.execute("PRAGMA table_info(tutor_sessions)")}
        msg_cols = {row[1] for row in rb_conn.execute("PRAGMA table_info(tutor_messages)")}
        assert "subject_revision" not in sess_cols
        assert "teaching" not in msg_cols
        rows = rb_conn.execute("SELECT id, author, text FROM tutor_messages ORDER BY id").fetchall()
        assert rows == [
            ("legacy-m1", "user", "سلام"),
            ("legacy-m2", "ai", "پاسخ قدیمی"),
        ]
    finally:
        rb_conn.close()
