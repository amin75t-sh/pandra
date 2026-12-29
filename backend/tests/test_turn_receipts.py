#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Task 03: idempotent turn receipts, atomic completion, billing & reconciliation."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base
from backend.app.errors import APIError
import backend.app.models.analytics  # noqa: F401
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.marketing  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.tutor_turn  # noqa: F401
import backend.app.models.tutor_voice  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import CreditLedgerEntry, FeatureCreditPrice, Plan
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services.billing import windows
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.billing.features import TUTOR_IMAGE_READ, TUTOR_MESSAGE


@pytest.fixture
def turn_db(tmp_path):
    db_path = tmp_path / "turns.sqlite3"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 15},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _sqlite_on_connect(dbapi_conn, _record):
        dbapi_conn.isolation_level = None
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA busy_timeout = 15000")
        cursor.close()

    @event.listens_for(engine, "begin")
    def _sqlite_on_begin(conn):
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
                    TUTOR_MESSAGE: {"daily": 10, "monthly": 100},
                    TUTOR_IMAGE_READ: {"daily": 10, "monthly": 100},
                },
                period_credits=None,
                welcome_credits=None,
            )
        )
        db.add(FeatureCreditPrice(feature_key=TUTOR_MESSAGE, credits=2))
        db.add(FeatureCreditPrice(feature_key=TUTOR_IMAGE_READ, credits=3))
        db.add(User(id="u-1", phone="+989120000011"))
        db.add(TutorSession(id="s-1", user_id="u-1", subject="ریاضی"))
        db.commit()
    yield engine, Session
    engine.dispose()


def _grant_bamboo(Session, user_id: str, amount: int):
    with Session() as db:
        CreditService(db).grant(user_id, amount, "test grant")


def _debit_count(Session, user_id: str) -> int:
    with Session() as db:
        return (
            db.query(CreditLedgerEntry)
            .filter_by(user_id=user_id, kind="spend")
            .count()
        )


def _set_zero_quota(Session):
    with Session() as db:
        free = db.query(Plan).filter_by(key="free").one()
        free.limits = {
            TUTOR_MESSAGE: {"daily": 0, "monthly": 0},
            TUTOR_IMAGE_READ: {"daily": 0, "monthly": 0},
        }
        db.commit()


def test_double_submit_lost_reply_and_replay(turn_db):
    from backend.app.services.tutor_turns import (
        claim_turn,
        complete_turn,
        next_charge_ref,
        payload_hash_for,
        record_charge,
    )

    _, Session = turn_db
    _set_zero_quota(Session)
    _grant_bamboo(Session, "u-1", 10)
    req_id = uuid4()
    h = payload_hash_for({"text": "۲+۲ چند می‌شود؟", "session_id": "s-1"})
    generated_count = 0

    # Concurrent claims from two connections: only one owns execution.
    def _try_claim(_):
        with Session() as db:
            return claim_turn(db, "u-1", req_id, h)

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(_try_claim, range(2)))

    outcomes = sorted(c.outcome for c in claims)
    assert outcomes == ["claimed", "processing"]

    winner = next(c for c in claims if c.outcome == "claimed")
    with Session() as db:
        ent = EntitlementService(db)
        ref = next_charge_ref(winner.turn)
        charge = ent.acquire_charge("u-1", TUTOR_MESSAGE, ref=ref)
        record_charge(db, winner.turn.id, TUTOR_MESSAGE, charge.ref, charge.day)

        generated_count += 1
        repo = TutorRepository(db)
        u_msg = repo.add_message(
            session_id="s-1", author="user", text="۲+۲ چند می‌شود؟", commit=False
        )
        a_msg = repo.add_message(
            session_id="s-1", author="ai", text="۴", grounding_status="grounded", commit=False
        )
        complete_turn(db, winner.turn.id, u_msg, a_msg, session_id="s-1")

    # Simulate lost network reply: client retries same request_id + payload.
    with Session() as db:
        first = claim_turn(db, "u-1", req_id, h)
        replay = claim_turn(db, "u-1", req_id, h)
        saved_pairs = (
            db.query(TutorMessage).filter_by(session_id="s-1", author="ai").all()
        )
    debit_count = _debit_count(Session, "u-1")

    assert first.outcome == "done" and replay.outcome == "done"
    assert (len(saved_pairs), debit_count, generated_count) == (1, 1, 1)
    assert first.ai.id == replay.ai.id

    # Same request_id with different payload -> 409.
    different_hash = payload_hash_for({"text": "سؤال دیگر", "session_id": "s-1"})
    with Session() as db:
        with pytest.raises(APIError) as exc:
            claim_turn(db, "u-1", req_id, different_hash)
    different_payload = exc.value
    assert different_payload.status_code == 409


def test_last_credit_concurrency_and_midnight_refund(turn_db, monkeypatch):
    from backend.app.services.tutor_turns import (
        claim_turn,
        fail_turn,
        next_charge_ref,
        payload_hash_for,
        record_charge,
    )

    _, Session = turn_db
    _set_zero_quota(Session)
    _grant_bamboo(Session, "u-1", 2)  # exactly 1 message worth

    # Two distinct request_ids racing for the last 2 bamboo.
    def _spend_one(_):
        with Session() as db:
            req_id = uuid4()
            claim = claim_turn(db, "u-1", req_id, payload_hash_for({"text": str(req_id)}))
            try:
                charge = EntitlementService(db).acquire_charge(
                    "u-1", TUTOR_MESSAGE, ref=next_charge_ref(claim.turn)
                )
                record_charge(db, claim.turn.id, TUTOR_MESSAGE, charge.ref, charge.day)
                return 200
            except APIError as exc:
                fail_turn(db, claim.turn.id, exc.code)
                return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(_spend_one, range(2)))
    assert codes == [200, 402]
    assert _debit_count(Session, "u-1") == 1

    # Midnight crossing: reserve on day D in bamboo mode (counter bumped on D), refund on D+1.
    with Session() as db:
        free = db.query(Plan).filter_by(key="free").one()
        free.limits = {TUTOR_MESSAGE: {"daily": 1, "monthly": 5}}
        free.period_credits = 10
        db.commit()

    real_tehran_today = windows.tehran_today
    day_d = date(2026, 12, 28)
    day_next = day_d + timedelta(days=1)
    monkeypatch.setattr(
        windows, "tehran_today", lambda now=None: day_d if now is None else real_tehran_today(now)
    )
    _grant_bamboo(Session, "u-1", 10)
    with Session() as db:
        # Settle initial bamboo-mode free-credit policy grants before measuring.
        EntitlementService(db).snapshot("u-1")
        bal_before = CreditService(db).balance("u-1")
        req_id = uuid4()
        claim = claim_turn(db, "u-1", req_id, payload_hash_for({"text": "midnight"}))
        charge = EntitlementService(db).acquire_charge(
            "u-1", TUTOR_MESSAGE, ref=next_charge_ref(claim.turn), day=day_d
        )
        record_charge(db, claim.turn.id, TUTOR_MESSAGE, charge.ref, charge.day)
        assert CreditService(db).balance("u-1") == bal_before - 2
        used_d, _ = EntitlementService(db).repo.used("u-1", TUTOR_MESSAGE, day_d)
        assert used_d == 1

    # Move clock past Tehran midnight and refund via charge.day.
    monkeypatch.setattr(
        windows, "tehran_today", lambda now=None: day_next if now is None else real_tehran_today(now)
    )
    with Session() as db:
        ent = EntitlementService(db)
        ent.refund("u-1", charge.feature_key, day=charge.day, ref=charge.ref)
        # Double refund must be a safe no-op.
        ent.refund("u-1", charge.feature_key, day=charge.day, ref=charge.ref)
        used_d_after, _ = ent.repo.used("u-1", TUTOR_MESSAGE, day_d)
        used_next_after, _ = ent.repo.used("u-1", TUTOR_MESSAGE, day_next)
        assert used_d_after == 0
        assert used_next_after == 0
        assert CreditService(db).balance("u-1") == bal_before


def test_reconcile_abandoned_deleted_waiting_and_media_race(turn_db):
    from backend.app.models.tutor_turn import TutorTurn
    from backend.app.services.tutor_turns import (
        claim_turn,
        complete_turn,
        mark_waiting,
        next_charge_ref,
        payload_hash_for,
        reconcile_abandoned_turn,
        record_charge,
    )

    _, Session = turn_db
    _set_zero_quota(Session)
    _grant_bamboo(Session, "u-1", 10)

    # 1) Abandoned processing turn with charge and NO saved messages -> refunded & failed, retry gets fresh ref.
    r_crash = uuid4()
    h_crash = payload_hash_for({"text": "crash"})
    with Session() as db:
        bal_start = CreditService(db).balance("u-1")
        c = claim_turn(db, "u-1", r_crash, h_crash)
        ref1 = next_charge_ref(c.turn)
        ch = EntitlementService(db).acquire_charge("u-1", TUTOR_MESSAGE, ref=ref1)
        record_charge(db, c.turn.id, TUTOR_MESSAGE, ch.ref, ch.day)
        # Crash before complete_turn!
        status = reconcile_abandoned_turn(db, c.turn.id)
        assert status == "failed"
        assert CreditService(db).balance("u-1") == bal_start
        # Retry after refund yields new attempt & new charge_ref.
        c2 = claim_turn(db, "u-1", r_crash, h_crash)
        assert c2.outcome == "claimed"
        ref2 = next_charge_ref(c2.turn)
        assert ref2 != ref1

    # 2) Abandoned processing turn where messages WERE persisted -> reconciled to done without refund.
    r_saved = uuid4()
    h_saved = payload_hash_for({"text": "saved"})
    with Session() as db:
        c = claim_turn(db, "u-1", r_saved, h_saved)
        ref = next_charge_ref(c.turn)
        ch = EntitlementService(db).acquire_charge("u-1", TUTOR_MESSAGE, ref=ref)
        record_charge(db, c.turn.id, TUTOR_MESSAGE, ch.ref, ch.day)
        repo = TutorRepository(db)
        um = repo.add_message(session_id="s-1", author="user", text="saved")
        am = repo.add_message(session_id="s-1", author="ai", text="ok", grounding_status="grounded")
        row = db.get(TutorTurn, c.turn.id)
        row.session_id = "s-1"
        row.user_message_id = um.id
        row.ai_message_id = am.id
        db.commit()
        assert reconcile_abandoned_turn(db, c.turn.id) == "done"
        assert CreditService(db).has_refund("u-1", ref) is False

    # 3) Deleted chat: replay returns outcome="deleted" and never resurrects messages.
    with Session() as db:
        repo = TutorRepository(db)
        repo.delete_session(repo.get_session("s-1"))
        replay = claim_turn(db, "u-1", r_saved, h_saved)
        assert replay.outcome == "deleted"
        assert db.query(TutorSession).filter_by(id="s-1").first() is None

    # 4) Controlled CAS transition out of waiting preserves cached_reading.
    r_wait = uuid4()
    h_wait = payload_hash_for({"text": "photo"})
    with Session() as db:
        c = claim_turn(db, "u-1", r_wait, h_wait)
        mark_waiting(
            db,
            c.turn.id,
            waiting_payload={"status": "needs_subject", "choices": ["ریاضی", "فیزیک"]},
            cached_reading={"questions": [{"id": "q1", "text": "2x=4"}]},
        )

    def _resume(_):
        with Session() as db:
            return claim_turn(db, "u-1", r_wait, h_wait, allow_waiting_update=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        resumed = list(pool.map(_resume, range(2)))
    assert sorted(r.outcome for r in resumed) == ["claimed", "processing"]
    winner = next(r for r in resumed if r.outcome == "claimed")
    assert winner.turn.cached_reading == {"questions": [{"id": "q1", "text": "2x=4"}]}

    # 5) Concurrent attachment claim: only one request_id wins the attachment.
    with Session() as db:
        repo = TutorRepository(db)
        db.add(TutorSession(id="s-2", user_id="u-1", subject="ریاضی"))
        db.commit()
        repo.add_attachment(
            user_id="u-1",
            meta={"id": "att-1", "mime": "image/jpeg", "bytes": 100,
                  "width": 10, "height": 10, "sha256": "a" * 64},
        )

    def _claim_att(_):
        with Session() as db:
            repo = TutorRepository(db)
            m = repo.add_message(session_id="s-2", author="user", text="img", commit=False)
            won = repo.claim_attachment("att-1", "u-1", m.id, commit=False)
            if won:
                db.commit()
                return True
            db.rollback()
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        wins = list(pool.map(_claim_att, range(2)))
    assert sorted(wins) == [False, True]
    with Session() as db:
        assert db.query(TutorMessage).filter_by(session_id="s-2").count() == 1
