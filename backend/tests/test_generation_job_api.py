#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""API tests for the generation-job status and SSE endpoints. No live RQ/Redis
— jobs are created directly against the DB in whatever status is needed."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth               # noqa: F401
import backend.app.models.adaptive_learning   # noqa: F401
import backend.app.models.billing             # noqa: F401
from backend.app.models.adaptive_learning import GenerationJob
from backend.app.models.billing import Plan
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.schemas.adaptive_learning import CreateSessionRequest

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


def _override_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)

_PHONE_SEQ = iter(range(9150000000, 9160000000))


def _auth():
    phone = f"0{next(_PHONE_SEQ)}"
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _reset_db():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    # POST /api/adaptive-sessions is check-only gated (adaptive.generate) as
    # of Task 7 — a generous free plan keeps session creation in _make_job
    # unmetered for this file's job-polling tests.
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               limits={"adaptive.generate": {"daily": 1000, "monthly": 10000}}))
    db.commit()
    db.close()
    yield


def _make_job(headers, status="succeeded", **overrides):
    from backend.app.api.routes.auth import get_current_user as _gcu  # noqa
    session_id = client.post("/api/adaptive-sessions", headers=headers, json={
        "book_id": "math-12", "chapter_id": "c5", "topic_id": "derivative",
        "goal": "learn", "time_budget_minutes": 60}).json()["id"]
    token = headers["Authorization"].split(" ", 1)[1]
    db = _TestSession()
    try:
        from backend.app.services.auth_service import AuthService
        from backend.app.repositories.auth_repository import AuthRepository
        user = AuthService(AuthRepository(db)).resolve_token(token)
        job = GenerationJob(owner_id=user.id, session_id=session_id, kind="roadmap",
                            status=status, idempotency_key="job-key", **overrides)
        db.add(job)
        db.commit()
        db.refresh(job)
        return job.id
    finally:
        db.close()


def test_get_job_status():
    headers = _auth()
    job_id = _make_job(headers, status="generating", progress_percent=40)
    r = client.get(f"/api/generation-jobs/{job_id}", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "generating"
    assert body["progress_percent"] == 40


@pytest.mark.parametrize("code", ["LLM_EMPTY_RESPONSE", "LLM_INVALID_JSON"])
def test_get_job_status_exposes_safe_planner_error_code(code):
    headers = _auth()
    job_id = _make_job(headers, status="failed", error_code=code)

    response = client.get(f"/api/generation-jobs/{job_id}", headers=headers)

    assert response.status_code == 200
    assert response.json()["error_code"] == code


def test_get_job_status_requires_auth():
    headers = _auth()
    job_id = _make_job(headers)
    r = client.get(f"/api/generation-jobs/{job_id}")
    assert r.status_code == 401


def test_job_status_ownership_enforced():
    owner, stranger = _auth(), _auth()
    job_id = _make_job(owner)
    r = client.get(f"/api/generation-jobs/{job_id}", headers=stranger)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "GENERATION_JOB_NOT_FOUND"


def test_job_events_stream_emits_terminal_status_and_closes():
    headers = _auth()
    job_id = _make_job(headers, status="succeeded")
    with client.stream("GET", f"/api/generation-jobs/{job_id}/events", headers=headers) as r:
        assert r.status_code == 200
        lines = list(r.iter_lines())
    text = "\n".join(lines)
    assert "event: status" in text
    assert '"succeeded"' in text
