#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reserve-at-enqueue, refund-on-failure, and the two ways a job can be
re-enqueued without being a second purchase."""
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
import backend.app.models.billing  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import Plan
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import windows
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
               limits={"adaptive.generate": {"daily": 5, "monthly": 50}}))
    s.commit()
    yield s
    s.close()


def _daily(db, key="adaptive.generate") -> int:
    return BillingRepository(db).used("u1", key, windows.tehran_today())[0]


def _daily_for(db, day, key="adaptive.generate") -> int:
    return BillingRepository(db).used("u1", key, day)[0]


def test_enqueue_reports_whether_it_created_the_job(db):
    q = GenerationQueue(db)
    job_a, created_a = q.enqueue("roadmap", "u1", "s1", "same-key", {})
    job_b, created_b = q.enqueue("roadmap", "u1", "s1", "same-key", {})
    assert created_a is True
    assert created_b is False
    assert job_a.id == job_b.id


def test_a_retry_with_the_same_idempotency_key_charges_once(db):
    q = GenerationQueue(db)
    svc = EntitlementService(db)
    for _ in range(2):
        _job, created = q.enqueue("roadmap", "u1", "s1", "same-key", {})
        if created:
            svc.consume("u1", "adaptive.generate")
    assert _daily(db) == 1


def test_recovering_a_stale_job_does_not_charge_again(db):
    """recover_stale_jobs puts a job back to `queued` without going through
    enqueue at all — the reservation belongs to the job id, not to the call."""
    q = GenerationQueue(db)
    svc = EntitlementService(db)
    job, created = q.enqueue("roadmap", "u1", "s1", "k1", {})
    assert created
    svc.consume("u1", "adaptive.generate")
    before = _daily(db)
    q.recover_stale_jobs()
    assert _daily(db) == before


def test_refund_returns_the_reserved_unit(db):
    svc = EntitlementService(db)
    svc.consume("u1", "adaptive.generate")
    svc.consume("u1", "adaptive.generate")
    svc.refund("u1", "adaptive.generate")
    assert _daily(db) == 1


def test_a_double_refund_cannot_mint_quota(db):
    svc = EntitlementService(db)
    svc.consume("u1", "adaptive.generate")
    svc.refund("u1", "adaptive.generate")
    svc.refund("u1", "adaptive.generate")
    assert _daily(db) == 0


# ---- worker refund: a job that fails after being reserved gives the unit
# back -----------------------------------------------------------------------
def test_worker_refunds_a_failed_adaptive_job(db, monkeypatch):
    """End-to-end through the real worker entry point: enqueue reserves a
    unit, the handler raises, and run_generation_job must give it back."""
    from backend.app.workers import adaptive_jobs as jobs_mod

    q = GenerationQueue(db, rq_queue=None)
    svc = EntitlementService(db)
    job, created = q.enqueue("roadmap", "u1", "s1", "worker-refund-key", {})
    assert created
    svc.consume("u1", "adaptive.generate")
    assert _daily(db) == 1

    def _boom(*a, **k):
        raise RuntimeError("planner exploded")

    monkeypatch.setattr(jobs_mod, "SessionLocal", lambda: db)
    monkeypatch.setattr(jobs_mod, "_HANDLERS", {"roadmap": _boom})

    jobs_mod.run_generation_job(job.id)

    assert _daily(db) == 0


def test_worker_refund_credits_the_day_the_job_was_charged_not_today(db, monkeypatch):
    """Regression: `refund` used to re-derive `tehran_today()` at refund
    time instead of using the job's own charge day. A job created (and
    charged) on day D that fails after crossing into day D+1 must return the
    unit to D's counter and leave D+1's counter — including any legitimate
    usage already on it — untouched. The date difference is driven by
    backdating `job.created_at`, not by waiting."""
    from backend.app.workers import adaptive_jobs as jobs_mod

    q = GenerationQueue(db, rq_queue=None)
    job, created = q.enqueue("roadmap", "u1", "s1", "midnight-worker-key", {})
    assert created
    # Backdate the job to a day that is NOT "today" (whatever today happens
    # to be when this test runs) — this is the day the reservation actually
    # belongs to.
    charge_day = date(2026, 1, 15)
    job.created_at = datetime(2026, 1, 15, 20, 0, 0)  # well inside that Tehran day
    db.commit()
    # `consume()` always charges "today" (it has no day parameter — only
    # `refund` needs one, to reverse a specific day's charge), so simulate
    # "this job's reservation was actually charged on charge_day" with a
    # direct bump rather than a call that would land on the real test-run day.
    BillingRepository(db).bump("u1", "adaptive.generate", charge_day, 1)
    assert _daily_for(db, charge_day) == 1

    # Legitimate usage already sitting on "today" — the day the worker
    # actually runs, simulating the process crossing midnight mid-job. A
    # correct refund must not touch this.
    today = windows.tehran_today()
    BillingRepository(db).bump("u1", "adaptive.generate", today, 1)
    assert _daily_for(db, today) == 1

    def _boom(*a, **k):
        raise RuntimeError("planner exploded")

    monkeypatch.setattr(jobs_mod, "SessionLocal", lambda: db)
    monkeypatch.setattr(jobs_mod, "_HANDLERS", {"roadmap": _boom})

    jobs_mod.run_generation_job(job.id)

    assert _daily_for(db, charge_day) == 0, "the charged day's unit must be returned"
    assert _daily_for(db, today) == 1, "a different day's legitimate usage must be untouched"


def test_worker_refunds_the_charge_day_on_unknown_job_kind(db, monkeypatch):
    """The UNKNOWN_JOB_KIND branch refunds through the same helper as the
    generic-exception branch — prove the counter actually goes back to 0,
    not just that status/error_code are set (test_worker_marks_unknown_kind_failed
    in test_generation_queue.py only checks those)."""
    from backend.app.workers import adaptive_jobs as jobs_mod

    q = GenerationQueue(db, rq_queue=None)
    job, created = q.enqueue("not_a_real_kind", "u1", "s1", "unknown-kind-key", {})
    assert created
    job_id = job.id  # captured before run — see the note below
    svc = EntitlementService(db)
    svc.consume("u1", "adaptive.generate")
    assert _daily(db) == 1

    monkeypatch.setattr(jobs_mod, "SessionLocal", lambda: db)

    jobs_mod.run_generation_job(job_id)

    # run_generation_job closes its (here, shared) session in `finally`,
    # which expires every object it touched — including the pre-existing
    # `job` reference above. Query fresh by the captured plain-string id
    # rather than touching `job` or refreshing it.
    from sqlalchemy import select
    from backend.app.models.adaptive_learning import GenerationJob
    refreshed = db.execute(
        select(GenerationJob).where(GenerationJob.id == job_id)).scalar_one()
    assert refreshed.status == "failed"
    assert refreshed.error_code == "UNKNOWN_JOB_KIND"
    assert _daily(db) == 0, "the reserved unit must be returned on an unknown job kind too"


def test_worker_refund_never_crashes_when_billing_tables_are_absent(monkeypatch):
    """The refund must be defensive: a refund failure (e.g. no billing tables
    in a stripped-down test engine) must never turn a failed job into a
    crashed worker."""
    from backend.app.workers import adaptive_jobs as jobs_mod
    from backend.app.models.adaptive_learning import GenerationJob

    bare_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                                poolclass=StaticPool)
    # Only the generation_jobs table exists here — no billing tables — so a
    # refund attempt must fail loudly enough to be logged but not raise.
    Base.metadata.create_all(bare_engine, tables=[GenerationJob.__table__])
    BareSession = sessionmaker(bind=bare_engine, autoflush=False, autocommit=False)
    bare_db = BareSession()
    job = GenerationJob(owner_id="u1", session_id="s1", kind="not_a_real_kind",
                        status="queued", idempotency_key="bare-key", payload={})
    bare_db.add(job)
    bare_db.commit()
    bare_db.refresh(job)

    monkeypatch.setattr(jobs_mod, "SessionLocal", lambda: bare_db)

    jobs_mod.run_generation_job(job.id)  # must not raise

    bare_db.close()


# ---- accept-roadmap: a background build that raises must refund
# roadmap.generate (carried over from Task 6's review, brief point 5) --------
def test_accept_roadmap_background_failure_refunds_the_unit(monkeypatch):
    """`accept_roadmap` charges roadmap.generate the moment the background
    build is queued (Task 6). If that build later raises, the learner would
    have paid for a roadmap that never existed unless the failure path gives
    the unit back — this proves the refund wired into that background path."""
    from fastapi.testclient import TestClient
    from backend.app.database import get_db as _get_db
    from backend.app.main import app as _app
    import backend.app.api.routes.tutor as tutor_mod
    import backend.app.models.tutor          # noqa: F401
    import backend.app.models.roadmaps       # noqa: F401
    import backend.app.models.notification   # noqa: F401
    from backend.app.services import roadmap_suggestion_service as rss_mod
    from backend.app.services.evidence_first_roadmap_service import EvidenceFirstRoadmapService
    from backend.app.services.auth_service import AuthService
    from backend.app.repositories.auth_repository import AuthRepository
    from backend.app.repositories.billing_repository import BillingRepository
    from backend.app.repositories.tutor_repository import TutorRepository

    engine2 = create_engine("sqlite://", connect_args={"check_same_thread": False},
                            poolclass=StaticPool)
    Session2 = sessionmaker(bind=engine2, autoflush=False, autocommit=False)
    Base.metadata.drop_all(engine2)
    Base.metadata.create_all(engine2)
    seed = Session2()
    seed.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
                  limits={"tutor.message": {"daily": 5, "monthly": 50},
                          "roadmap.generate": {"daily": 5, "monthly": 50}}))
    seed.commit()
    seed.close()

    # The background build (and its refund) open their OWN session via the
    # module-level SessionLocal, not the request's — same reason the request
    # db override alone isn't enough for `_send_worthy`'s background tasks.
    monkeypatch.setattr(rss_mod, "SessionLocal", Session2)
    monkeypatch.setattr(tutor_mod, "SessionLocal", Session2)

    def _override_db():
        s = Session2()
        try:
            yield s
        finally:
            s.close()

    # app.dependency_overrides is global, last-writer-wins state shared across
    # every test module in the process — several modules (test_catalog.py
    # among them) install their own get_db override at IMPORT time and never
    # reinstall it per test, relying on it staying put. Popping the key here
    # in `finally` would leave those modules with no override at all once
    # this test runs before them, routing their requests at the real
    # configured database instead of their in-memory engine. Save whatever
    # was there and restore exactly that, so this test's override never
    # outlives itself but also never erases a sibling module's override.
    previous_override = _app.dependency_overrides.get(_get_db)
    _app.dependency_overrides[_get_db] = _override_db
    client = TestClient(_app)
    try:
        phone = "09121230099"
        code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
        token = client.post("/api/auth/verify-otp",
                            json={"phone": phone, "code": code}).json()["token"]
        auth = {"Authorization": f"Bearer {token}"}

        sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                          headers=auth).json()["id"]

        # Seed a pending roadmap suggestion directly rather than going through
        # the full chat/intent-router pipeline — that pipeline calls a real
        # LLM endpoint for classification even when the answer RAG call is
        # mocked (see test_tutor_roadmap_suggestion.py, which is already
        # broken in the baseline for exactly that reason). This test is about
        # the refund on a failed background build, not about how a
        # suggestion gets created.
        seed_db = Session2()
        try:
            ai_msg = TutorRepository(seed_db).add_message(
                session_id=sid, author="ai", text="جواب نمونه",
                roadmap_suggestion={"title": "موازنهٔ معادله‌ها", "subject": "شیمی",
                                    "closing_line": "", "reason_code": "", "reason": ""},
                roadmap_suggestion_status="pending")
            mid = ai_msg.id
        finally:
            seed_db.close()

        def _boom(self, req, mode="structure"):
            raise RuntimeError("evidence build exploded")
        monkeypatch.setattr(EvidenceFirstRoadmapService, "create", _boom)

        r = client.post(f"/api/app/tutor/sessions/{sid}/messages/{mid}/accept-roadmap",
                        headers=auth)
        assert r.status_code == 200, r.text

        check_db = Session2()
        try:
            user = AuthService(AuthRepository(check_db)).resolve_token(token)
            used = BillingRepository(check_db).used(
                user.id, "roadmap.generate", windows.tehran_today())[0]
        finally:
            check_db.close()
        assert used == 0, "a background build that raised must refund the reserved unit"
    finally:
        if previous_override is None:
            _app.dependency_overrides.pop(_get_db, None)
        else:
            _app.dependency_overrides[_get_db] = previous_override


def test_accept_roadmap_refund_credits_the_charge_day_not_today(monkeypatch):
    """Regression: the background wrapper used to recompute `tehran_today()`
    when IT ran (after `_build_roadmap`, which makes an unbounded LLM call),
    not when the unit was actually charged in the request handler. A build
    that straddles Tehran midnight must refund the day it was charged on,
    and must not touch a different day's already-legitimate usage.

    The midnight crossing is simulated deterministically: `billing_windows.
    tehran_today()` (the no-arg, "what day is it right now" call) returns
    `charge_day` for everything that happens during the request handler
    (the gate check, the explicit capture, `consume`'s own check+bump), then
    flips to `charge_day + 1 day` the instant the mocked build raises —
    modeling "the build ran long enough to cross local midnight" without
    waiting on a clock."""
    from datetime import timedelta
    from fastapi.testclient import TestClient
    from backend.app.database import get_db as _get_db
    from backend.app.main import app as _app
    import backend.app.api.routes.tutor as tutor_mod
    import backend.app.models.tutor          # noqa: F401
    import backend.app.models.roadmaps       # noqa: F401
    import backend.app.models.notification   # noqa: F401
    from backend.app.services import roadmap_suggestion_service as rss_mod
    from backend.app.services.evidence_first_roadmap_service import EvidenceFirstRoadmapService
    from backend.app.services.auth_service import AuthService
    from backend.app.repositories.auth_repository import AuthRepository
    from backend.app.repositories.billing_repository import BillingRepository
    from backend.app.repositories.tutor_repository import TutorRepository

    engine3 = create_engine("sqlite://", connect_args={"check_same_thread": False},
                            poolclass=StaticPool)
    Session3 = sessionmaker(bind=engine3, autoflush=False, autocommit=False)
    Base.metadata.drop_all(engine3)
    Base.metadata.create_all(engine3)
    seed = Session3()
    seed.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
                  limits={"tutor.message": {"daily": 5, "monthly": 50},
                          "roadmap.generate": {"daily": 5, "monthly": 50}}))
    seed.commit()
    seed.close()

    monkeypatch.setattr(rss_mod, "SessionLocal", Session3)
    monkeypatch.setattr(tutor_mod, "SessionLocal", Session3)

    charge_day = date(2026, 1, 15)
    next_day = charge_day + timedelta(days=1)
    real_tehran_today = windows.tehran_today
    clock = {"crossed": False}

    def _fake_tehran_today(now=None):
        if now is not None:
            return real_tehran_today(now)
        return next_day if clock["crossed"] else charge_day

    monkeypatch.setattr(windows, "tehran_today", _fake_tehran_today)

    def _override_db():
        s = Session3()
        try:
            yield s
        finally:
            s.close()

    previous_override = _app.dependency_overrides.get(_get_db)
    _app.dependency_overrides[_get_db] = _override_db
    client = TestClient(_app)
    try:
        phone = "09121230077"
        code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
        token = client.post("/api/auth/verify-otp",
                            json={"phone": phone, "code": code}).json()["token"]
        auth = {"Authorization": f"Bearer {token}"}

        sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                          headers=auth).json()["id"]

        seed_db = Session3()
        try:
            user = AuthService(AuthRepository(seed_db)).resolve_token(token)
            user_id = user.id
            ai_msg = TutorRepository(seed_db).add_message(
                session_id=sid, author="ai", text="جواب نمونه",
                roadmap_suggestion={"title": "موازنهٔ معادله‌ها", "subject": "شیمی",
                                    "closing_line": "", "reason_code": "", "reason": ""},
                roadmap_suggestion_status="pending")
            mid = ai_msg.id
            # Legitimate usage already sitting on the day the build finishes
            # on (next_day) — a correct refund must not touch this.
            BillingRepository(seed_db).bump(user_id, "roadmap.generate", next_day, 1)
        finally:
            seed_db.close()

        def _boom(self, req, mode="structure"):
            clock["crossed"] = True   # the build "ran past" local midnight
            raise RuntimeError("evidence build exploded")
        monkeypatch.setattr(EvidenceFirstRoadmapService, "create", _boom)

        r = client.post(f"/api/app/tutor/sessions/{sid}/messages/{mid}/accept-roadmap",
                        headers=auth)
        assert r.status_code == 200, r.text

        check_db = Session3()
        try:
            charged_day_used = BillingRepository(check_db).used(
                user_id, "roadmap.generate", charge_day)[0]
            next_day_used = BillingRepository(check_db).used(
                user_id, "roadmap.generate", next_day)[0]
        finally:
            check_db.close()
        assert charged_day_used == 0, "the day actually charged must be refunded"
        assert next_day_used == 1, "the day the build finished on must be untouched"
    finally:
        if previous_override is None:
            _app.dependency_overrides.pop(_get_db, None)
        else:
            _app.dependency_overrides[_get_db] = previous_override
