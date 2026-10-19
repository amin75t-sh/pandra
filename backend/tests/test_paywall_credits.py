#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Which source pays: free quota first, then bamboo — and never bamboo for a
subscriber. The refund goes back to whichever source the ledger says paid."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401  generation_jobs (Task 4)
import backend.app.models.billing  # noqa: F401
import backend.app.models.tutor  # noqa: F401  tutor_messages (Task 4)
import backend.app.models.tutor_attachment  # noqa: F401  TutorMessage relationship target
from backend.app.errors import APIError
from backend.app.models.auth import User
from backend.app.models.billing import FeatureCreditPrice, Plan, Subscription
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import windows
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.billing.features import FEATURE_LABELS_FA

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
               limits={"tutor.message": {"daily": 1, "monthly": 10}}))
    s.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    s.add(FeatureCreditPrice(feature_key="adaptive.generate", credits=3))
    s.commit()
    yield s
    s.close()


def _bamboo(db, n):
    CreditService(db).grant("u1", n, "test")


def _balance(db) -> int:
    return CreditService(db).balance("u1")


def _daily(db, key="tutor.message") -> int:
    return BillingRepository(db).used("u1", key, windows.tehran_today())[0]


def _subscribe(db, limits):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add(Subscription(user_id="u1", plan_id="pro", status="active",
                        starts_at=now, ends_at=now + timedelta(days=30),
                        plan_key_snapshot="pro", price_rials_snapshot=1,
                        limits_snapshot=limits))
    db.commit()


def test_free_quota_is_spent_before_bamboo(db):
    _bamboo(db, 5)
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    assert (_daily(db), _balance(db)) == (1, 5)
    svc.consume("u1", "tutor.message")
    assert (_daily(db), _balance(db)) == (1, 4)


def test_check_passes_on_bamboo_when_the_quota_is_spent(db):
    _bamboo(db, 1)
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    svc.check("u1", "tutor.message")  # does not raise


def test_a_feature_the_free_plan_locks_opens_with_bamboo_when_priced(db):
    _bamboo(db, 5)
    EntitlementService(db).consume("u1", "adaptive.generate")
    assert _balance(db) == 2


def test_a_locked_feature_without_a_price_stays_locked(db):
    _bamboo(db, 5)
    with pytest.raises(APIError) as err:
        EntitlementService(db).check("u1", "daily_challenge")
    assert err.value.code == "PLAN_REQUIRED"
    assert err.value.details["credit_price"] is None
    assert err.value.details["credit_balance"] == 5
    assert _balance(db) == 5


def test_not_enough_bamboo_is_a_402_that_offers_bamboo(db):
    _bamboo(db, 2)
    with pytest.raises(APIError) as err:
        EntitlementService(db).consume("u1", "adaptive.generate")
    e = err.value
    assert (e.status_code, e.code) == (402, "PLAN_REQUIRED")
    assert e.details["credit_price"] == 3
    assert e.details["credit_balance"] == 2
    assert e.message == "«یادگیری تطبیقی» در پلن رایگان نیست. با ۳ بامبو استفاده کن یا اشتراک بگیر."
    assert _balance(db) == 2


def test_a_spent_quota_with_no_bamboo_keeps_the_quota_details_and_names_bamboo(db):
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    with pytest.raises(APIError) as err:
        svc.consume("u1", "tutor.message")
    e = err.value
    assert e.code == "QUOTA_EXCEEDED"
    assert e.details["scope"] == "daily"
    assert e.details["resets_at"]
    assert e.details["credit_price"] == 1
    assert e.details["credit_balance"] == 0
    # The label comes from the registry, not a literal: the tutor's name is
    # being changed product-wide (همدرس -> پاندرابات) separately from this work.
    label = FEATURE_LABELS_FA["tutor.message"]
    assert e.message == f"سهمیهٔ «{label}» برای امروز تمام شد. با ۱ بامبو ادامه بده یا اشتراک بگیر."
    assert _daily(db) == 1


def test_a_subscriber_never_spends_bamboo_and_is_never_offered_it(db):
    _bamboo(db, 5)
    _subscribe(db, {"tutor.message": {"daily": 1, "monthly": 10}})
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message")
    with pytest.raises(APIError) as err:
        svc.consume("u1", "tutor.message")
    assert "credit_price" not in err.value.details
    assert "بامبو" not in err.value.message
    with pytest.raises(APIError):
        svc.check("u1", "adaptive.generate")
    assert _balance(db) == 5


def test_refund_by_ref_returns_bamboo_not_quota(db):
    _bamboo(db, 5)
    svc = EntitlementService(db)
    svc.consume("u1", "tutor.message", ref="q1")    # quota
    svc.consume("u1", "tutor.message", ref="b1")    # bamboo
    svc.refund("u1", "tutor.message", ref="b1")
    assert (_daily(db), _balance(db)) == (1, 5)
    svc.refund("u1", "tutor.message", ref="b1")     # again: nothing more
    assert (_daily(db), _balance(db)) == (1, 5)
    svc.refund("u1", "tutor.message", ref="q1")     # quota-paid ref -> counter
    assert (_daily(db), _balance(db)) == (0, 5)


def test_refund_follows_the_ledger_even_after_subscribing(db):
    """Review Focus #4: the source is read from the ledger, not from who the
    learner is at refund time."""
    _bamboo(db, 5)
    svc = EntitlementService(db)
    svc.consume("u1", "adaptive.generate", ref="job:1")
    _subscribe(db, {"adaptive.generate": {"daily": 5, "monthly": 50}})
    svc.refund("u1", "adaptive.generate", ref="job:1")
    assert _balance(db) == 5


def test_snapshot_reports_balance_and_prices(db):
    _bamboo(db, 4)
    snap = EntitlementService(db).snapshot("u1")
    # `credits` is CreditService.breakdown(): a superset of {"balance"}.
    assert snap["credits"] == {"balance": 4, "plan": None, "free": 0, "purchased": 4}
    assert snap["features"]["tutor.message"]["credit_price"] == 1
    assert snap["features"]["adaptive.generate"] == {
        "locked": True, "label_fa": "یادگیری تطبیقی", "credit_price": 3}
    assert snap["features"]["daily_challenge"]["credit_price"] is None


def test_snapshot_shows_a_subscriber_no_bamboo_prices(db):
    _subscribe(db, {"tutor.message": {"daily": 5, "monthly": 50}})
    snap = EntitlementService(db).snapshot("u1")
    assert all(f["credit_price"] is None for f in snap["features"].values())


def test_a_failed_adaptive_job_paid_with_bamboo_gets_its_bamboo_back(db, monkeypatch):
    """The worker's refund must find the bamboo charge by the job's ref."""
    from backend.app.services.generation_queue import GenerationQueue
    from backend.app.workers import adaptive_jobs as jobs_mod

    _bamboo(db, 5)
    job, created = GenerationQueue(db, rq_queue=None).enqueue(
        "roadmap", "u1", "s1", "bamboo-worker-key", {})
    assert created
    job_id = job.id  # the worker closes the shared session, detaching `job`
    EntitlementService(db).consume("u1", "adaptive.generate", ref=f"job:{job_id}")
    assert _balance(db) == 2

    def _boom(*a, **k):
        raise RuntimeError("planner exploded")

    monkeypatch.setattr(jobs_mod, "SessionLocal", lambda: db)
    monkeypatch.setattr(jobs_mod, "_HANDLERS", {"roadmap": _boom})
    jobs_mod.run_generation_job(job_id)
    jobs_mod.run_generation_job(job_id)  # a retried failure refunds nothing more

    assert _balance(db) == 5
    assert _daily(db, "adaptive.generate") == 0


def test_a_failed_roadmap_build_paid_with_bamboo_gets_its_bamboo_back(db, monkeypatch):
    from types import SimpleNamespace
    import backend.app.api.routes.tutor as tutor_mod

    db.add(FeatureCreditPrice(feature_key="roadmap.generate", credits=2))
    db.commit()
    _bamboo(db, 5)
    EntitlementService(db).consume("u1", "roadmap.generate", ref="accept-roadmap:r1")
    assert _balance(db) == 3

    monkeypatch.setattr(tutor_mod, "SessionLocal", lambda: db)
    monkeypatch.setattr(tutor_mod.TutorRepository, "get_message",
                        lambda self, mid: SimpleNamespace(roadmap_suggestion_status="failed"))
    build_svc = SimpleNamespace(_build_roadmap=lambda *a: None)
    tutor_mod._build_roadmap_and_refund_on_failure(
        build_svc, "m1", "u1", "عنوان", "شیمی", windows.tehran_today(), "accept-roadmap:r1")

    assert _balance(db) == 3 + 2


def test_a_check_only_feature_is_never_sold_for_bamboo_even_with_a_price_row(db):
    db.add(FeatureCreditPrice(feature_key="daily_challenge", credits=1))
    db.commit()
    _bamboo(db, 5)
    assert CreditService(db).price("daily_challenge") is None
    with pytest.raises(APIError) as err:
        EntitlementService(db).check("u1", "daily_challenge")
    assert err.value.code == "PLAN_REQUIRED"
    assert err.value.details["credit_price"] is None


def test_plan_message_keeps_the_pre_bamboo_text_only_when_bamboo_is_offered(db):
    _bamboo(db, 2)
    with pytest.raises(APIError) as err:
        EntitlementService(db).consume("u1", "adaptive.generate")
    e = err.value
    label = FEATURE_LABELS_FA["adaptive.generate"]
    assert e.details["plan_message"] == (
        f"«{label}» در پلن فعلی شما نیست. برای استفاده، پلن خود را ارتقا دهید.")
    assert "بامبو" not in e.details["plan_message"]
    with pytest.raises(APIError) as err2:
        EntitlementService(db).check("u1", "daily_challenge")
    assert "plan_message" not in err2.value.details
