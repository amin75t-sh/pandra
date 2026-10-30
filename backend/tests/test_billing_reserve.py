#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Charge before the work, refund on failure (EntitlementService.reserve), and
the two places that used to charge after it: a queued adaptive job and an
accepted roadmap suggestion (audit 2026-10-27, A1/A2/A4)."""
from datetime import date

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.notification  # noqa: F401
from backend.app.api.routes.adaptive_learning import _enqueue_charged
from backend.app.errors import APIError
from backend.app.models.adaptive_learning import GenerationJob
from backend.app.models.auth import User
from backend.app.models.billing import FeatureCreditPrice, Plan
from backend.app.models.tutor import TutorSession
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services.billing import windows
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.generation_queue import GenerationQueue

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    s.add(User(id="u1", phone="+989120000001"))
    s.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               limits={"tutor.message": {"daily": 1, "monthly": 10},
                       "adaptive.generate": {"daily": 1, "monthly": 10}}))
    s.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    s.commit()
    yield s
    s.close()


def _daily(db, key="tutor.message") -> int:
    return BillingRepository(db).used("u1", key, windows.tehran_today())[0]


def _balance(db) -> int:
    return CreditService(db).balance("u1")


def _jobs(db) -> list:
    return list(db.scalars(select(GenerationJob)))


# ---- reserve / release ---------------------------------------------------
def test_reserve_charges_before_the_body_runs(db):
    svc = EntitlementService(db)
    with svc.reserve("u1", "tutor.message"):
        assert _daily(db) == 1
    assert _daily(db) == 1


def test_a_refused_reserve_never_runs_the_body(db):
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")              # the one free unit
    ran = []
    with pytest.raises(APIError) as exc:
        with svc.reserve("u1", "tutor.message"):
            ran.append(True)
    assert exc.value.status_code == 402
    assert ran == []


def test_a_body_that_raises_gets_its_unit_back_and_the_error_unchanged(db):
    svc = EntitlementService(db)
    with pytest.raises(RuntimeError, match="provider exploded"):
        with svc.reserve("u1", "tutor.message"):
            raise RuntimeError("provider exploded")
    assert _daily(db) == 0


def test_a_bamboo_paid_reserve_refunds_bamboo_not_the_counter(db):
    """Always charged under a ref, so the refund finds the bamboo it spent
    instead of decrementing a counter that was never bumped for it."""
    CreditService(db).grant("u1", 5, "test")
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")              # quota spent
    with pytest.raises(RuntimeError):
        with svc.reserve("u1", "tutor.message"):    # paid with 1 bamboo
            assert _balance(db) == 4
            raise RuntimeError("boom")
    assert (_daily(db), _balance(db)) == (1, 5)


def test_release_gives_a_unit_back_once(db):
    svc = EntitlementService(db)
    svc.consume("u1", "adaptive.generate")          # the counter's other unit
    db.query(Plan).filter_by(id="free1").update(
        {"limits": {"adaptive.generate": {"daily": 5, "monthly": 50}}})
    db.commit()
    with svc.reserve("u1", "adaptive.generate") as charge:
        svc.release("u1", charge)
        svc.release("u1", charge)
    assert _daily(db, "adaptive.generate") == 1


# ---- adaptive jobs: a job exists only behind a charge (A2) ---------------
def test_a_refused_charge_queues_no_job(db):
    svc = EntitlementService(db)
    svc.consume("u1", "adaptive.generate")          # the one free unit
    with pytest.raises(APIError):
        _enqueue_charged(GenerationQueue(db), svc, "roadmap", "u1", "s1", "k1", {})
    assert _jobs(db) == []


def test_a_queued_job_carries_the_charge_it_was_paid_with(db):
    job = _enqueue_charged(GenerationQueue(db), EntitlementService(db),
                           "lesson_stage", "u1", "s1", "k1", {"node_id": "n1"})
    assert job.payload["node_id"] == "n1"
    assert job.payload["charge_ref"].startswith("adaptive.generate:")
    assert date.fromisoformat(job.payload["charge_day"]) == windows.tehran_today()
    assert _daily(db, "adaptive.generate") == 1


def test_a_retry_with_the_same_key_gets_its_job_back_even_with_no_quota_left(db):
    svc, q = EntitlementService(db), GenerationQueue(db)
    first = _enqueue_charged(q, svc, "roadmap", "u1", "s1", "same-key", {})
    again = _enqueue_charged(q, svc, "roadmap", "u1", "s1", "same-key", {})
    assert again.id == first.id
    assert _daily(db, "adaptive.generate") == 1


def test_the_worker_refunds_the_charge_in_the_payload(db):
    from backend.app.workers.adaptive_jobs import _refund_reserved_unit
    job = _enqueue_charged(GenerationQueue(db), EntitlementService(db),
                           "roadmap", "u1", "s1", "k1", {})
    _refund_reserved_unit(job, db)
    assert _daily(db, "adaptive.generate") == 0


# ---- roadmap suggestion: one accept wins (A4) ----------------------------
def _pending_suggestion(db) -> str:
    db.add(TutorSession(id="ts1", user_id="u1", subject="شیمی"))
    db.commit()
    msg = TutorRepository(db).add_message(
        session_id="ts1", author="ai", text="جواب",
        roadmap_suggestion={"title": "t", "subject": "شیمی"},
        roadmap_suggestion_status="pending")
    return msg.id


def test_only_one_of_two_accepts_moves_the_suggestion(db):
    repo = TutorRepository(db)
    mid = _pending_suggestion(db)
    allowed = {"pending", "failed"}
    assert repo.transition_roadmap_suggestion(mid, allowed, "accepted") is True
    assert repo.transition_roadmap_suggestion(mid, allowed, "accepted") is False
    assert repo.get_message(mid).roadmap_suggestion_status == "accepted"
