#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Durable job record behavior: idempotent enqueue and stale-lease recovery.
No live Redis needed — `rq_queue=None` exercises the DB-record contract on
its own; RQ's actual pickup is a deploy-time concern, not this module's."""
from datetime import datetime, timedelta, timezone

import pytest
from ai.rag.roadmap_planner import PlannerOutputError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth               # noqa: F401
import backend.app.models.adaptive_learning   # noqa: F401
from backend.app.models.auth import User
from backend.app.models.adaptive_learning import GenerationJob
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.schemas.adaptive_learning import CreateSessionRequest
from backend.app.services.generation_queue import GenerationQueue
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
from backend.app.workers import adaptive_jobs as jobs_mod
from backend.app.services import adaptive_roadmap_service as roadmap_mod

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture
def db():
    session = _TestSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db):
    u = User(phone="+989190000000")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def session(db, user):
    repo = AdaptiveLearningRepository(db)
    return repo.create_session(user.id, CreateSessionRequest(
        book_id="math-12", chapter_id="c5", topic_id="derivative",
        goal="learn", time_budget_minutes=60))


@pytest.fixture
def queue(db):
    return GenerationQueue(db, rq_queue=None)


def test_same_idempotency_key_returns_same_job(queue, user, session):
    first = queue.enqueue("roadmap", user.id, session.id, "key-1", {})
    second = queue.enqueue("roadmap", user.id, session.id, "key-1", {})
    assert first.id == second.id


def test_different_idempotency_keys_create_different_jobs(queue, user, session):
    first = queue.enqueue("roadmap", user.id, session.id, "key-1", {})
    second = queue.enqueue("roadmap", user.id, session.id, "key-2", {})
    assert first.id != second.id


def test_enqueued_job_starts_queued(queue, user, session):
    job = queue.enqueue("roadmap", user.id, session.id, "key-1", {"a": 1})
    assert job.status == "queued"
    assert job.payload == {"a": 1}


def test_get_owned_job_is_scoped_to_owner(queue, user, session):
    job = queue.enqueue("roadmap", user.id, session.id, "key-1", {})
    assert queue.get_owned_job(job.id, user.id) is not None
    assert queue.get_owned_job(job.id, "someone-else") is None


@pytest.fixture
def stale_job(db, user, session):
    """Simulate a job a worker picked up and leased, then crashed on —
    status is active but the lease already expired."""
    job = GenerationJob(owner_id=user.id, session_id=session.id, kind="roadmap",
                        status="generating", idempotency_key="stale-key",
                        lease_expires_at=datetime.now(timezone.utc) - timedelta(minutes=5))
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def test_stale_running_job_can_be_requeued(queue, stale_job):
    recovered = queue.recover_stale_jobs(now=stale_job.lease_expires_at + timedelta(seconds=1))
    assert recovered == [stale_job.id]
    queue.db.refresh(stale_job)
    assert stale_job.status == "queued"
    assert stale_job.lease_expires_at is None


def test_non_stale_job_is_not_recovered(queue, db, user, session):
    fresh = GenerationJob(owner_id=user.id, session_id=session.id, kind="roadmap",
                          status="generating", idempotency_key="fresh-key",
                          lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5))
    db.add(fresh)
    db.commit()
    assert queue.recover_stale_jobs(now=datetime.now(timezone.utc)) == []


def test_terminal_job_is_never_recovered_even_if_lease_expired(queue, db, user, session):
    done = GenerationJob(owner_id=user.id, session_id=session.id, kind="roadmap",
                         status="succeeded", idempotency_key="done-key",
                         lease_expires_at=datetime.now(timezone.utc) - timedelta(hours=1))
    db.add(done)
    db.commit()
    assert queue.recover_stale_jobs(now=datetime.now(timezone.utc)) == []


# ---- worker: run_generation_job (its own DB session, monkeypatched to the
# test engine so it never touches the real app database) -------------------
def _fake_retrieve(self, rag_task, content_types=None, top_k=None):
    return {"retrieval_status": "sufficient", "retrieval_method": "vector(bge-m3)",
            "queries_used": [], "filters_used": {},
            "chunks": [{"chunk_id": "c1", "score": 0.9, "text": "متن."}]}


def _fake_structure(user_request, role="student", selected_book=None, selected_grade=None):
    return {"type": "roadmap_structure", "nodes": [
        {"id": "n1", "order": 1, "header": "آموزش"},
        {"id": "n2", "order": 2, "header": "تمرین"},
        {"id": "n3", "order": 3, "header": "سنجش"},
    ]}


@pytest.fixture(autouse=True)
def _worker_session_local(monkeypatch):
    monkeypatch.setattr(jobs_mod, "SessionLocal", _TestSession)


def test_worker_runs_roadmap_job_end_to_end(monkeypatch, db, queue, user, session):
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", _fake_retrieve)
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", _fake_structure)
    job = queue.enqueue("roadmap", user.id, session.id, "job-1", {})

    jobs_mod.run_generation_job(job.id)

    db.expire_all()
    refreshed = db.get(GenerationJob, job.id)
    assert refreshed.status == "succeeded"
    assert refreshed.progress_percent == 100
    repo = AdaptiveLearningRepository(db)
    version = repo.get_latest_preview_version(session.id)
    assert version is not None
    refreshed_session = repo.get_owned_session(session.id, user.id)
    assert refreshed_session.status == "roadmap_review"


def test_worker_marks_unknown_kind_failed(db, queue, user, session):
    job = queue.enqueue("not_a_real_kind", user.id, session.id, "job-2", {})
    jobs_mod.run_generation_job(job.id)
    db.expire_all()
    refreshed = db.get(GenerationJob, job.id)
    assert refreshed.status == "failed"
    assert refreshed.error_code == "UNKNOWN_JOB_KIND"


def test_worker_sanitizes_failure_and_never_leaks_exception_text(monkeypatch, db, queue,
                                                                  user, session):
    def boom(*a, **k):
        raise RuntimeError("super secret internal detail")
    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", boom)
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", _fake_retrieve)
    job = queue.enqueue("roadmap", user.id, session.id, "job-3", {})

    jobs_mod.run_generation_job(job.id)

    db.expire_all()
    refreshed = db.get(GenerationJob, job.id)
    assert refreshed.status == "failed"
    assert refreshed.error_code == "GENERATION_FAILED"
    assert "secret" not in (refreshed.error_code or "")


@pytest.mark.parametrize("code", ["LLM_EMPTY_RESPONSE", "LLM_INVALID_JSON"])
def test_worker_preserves_safe_planner_error_code(monkeypatch, db, queue, user,
                                                   session, code):
    def fail(*args, **kwargs):
        raise PlannerOutputError(code)

    monkeypatch.setattr(roadmap_mod, "plan_roadmap_structure", fail)
    monkeypatch.setattr(RoadmapRagContextService, "retrieve", _fake_retrieve)
    job = queue.enqueue("roadmap", user.id, session.id, f"job-{code}", {})

    jobs_mod.run_generation_job(job.id)

    db.expire_all()
    refreshed = db.get(GenerationJob, job.id)
    assert refreshed.status == "failed"
    assert refreshed.error_code == code
