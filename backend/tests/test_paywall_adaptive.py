#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reserve-at-enqueue, refund-on-failure, and the two ways a job can be
re-enqueued without being a second purchase."""
from datetime import date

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
