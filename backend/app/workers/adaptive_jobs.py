#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Serializable RQ job functions. RQ imports this module by dotted path in a
separate worker process, so `run_generation_job` must not close over
anything from the enqueuing request — it opens its own DB session, exactly
like RoadmapSuggestionService._build_roadmap does today for BackgroundTasks.
"""
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from ai.rag.roadmap_planner import PlannerOutputError
from backend.app.config import settings
from backend.app.database import SessionLocal
# GenerationJob.owner_id carries a ForeignKey to users.id, so the auth models
# must be registered in the same SQLAlchemy metadata before any mapper is
# configured. The API process gets that for free via init_db(); this worker is
# a separate entry point that never calls it, and without this import every job
# dies on NoReferencedTableError the moment it is picked up.
import backend.app.models.auth  # noqa: F401
from backend.app.models.adaptive_learning import GenerationJob
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.services.adaptive_lesson_service import AdaptiveLessonService
from backend.app.services.adaptive_metrics import metrics
from backend.app.services.adaptive_roadmap_service import AdaptiveRoadmapService
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.billing import features as billing_features
from backend.app.services.billing import windows as billing_windows

log = logging.getLogger("adaptive_jobs")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _refund_reserved_unit(job: GenerationJob, db) -> None:
    """Give back the unit reserved at enqueue time. Lives here, not in the
    route: by the time a job fails the request that reserved the unit has
    long returned. Called only after the job's `failed` status is already
    committed, so a refund failure here must never turn a failed job into a
    crashed worker — it only gets logged.

    Refunds `job.created_at`'s Tehran day, not "today": the unit was reserved
    (and the daily counter bumped) when the job was created, so a job that
    straddles local midnight before failing must credit back the day it was
    actually charged on. Re-deriving "today" at refund time would silently
    under-refund the charged day and, worse, decrement a new day's counter
    the learner may have already earned legitimate usage on.

    The ref and day are the ones the enqueuing route charged with, carried
    in the job's payload, so a unit paid with bamboo returns as bamboo. A job
    queued before the payload carried them was charged as `job:{id}` on
    `job.created_at`'s day."""
    try:
        payload = job.payload or {}
        charge_ref = payload.get("charge_ref") or f"job:{job.id}"
        charge_day = (date.fromisoformat(payload["charge_day"]) if payload.get("charge_day")
                      else billing_windows.tehran_today(job.created_at))
        EntitlementService(db).refund(job.owner_id, billing_features.ADAPTIVE_GENERATE,
                                      day=charge_day, ref=charge_ref)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("billing: refund failed for job %s", job.id)


def _check_primary_job_session(job: GenerationJob, session) -> None:
    session_scope = getattr(session, "primary_scope", None)
    if session_scope and job.primary_scope != session_scope:
        from backend.app.services.primary.access import PrimaryDomainError
        raise PrimaryDomainError("PRIMARY_SCOPE_MISMATCH", 409,
                                 "دامنه کار با نشست هم‌خوانی ندارد.")
    if job.primary_scope and not session_scope:
        from backend.app.services.primary.access import PrimaryDomainError
        raise PrimaryDomainError("PRIMARY_SCOPE_MISMATCH", 409,
                                 "کار دبستان بدون نشست دبستان پذیرفته نیست.")


def _run_roadmap_job(db, repo: AdaptiveLearningRepository, job: GenerationJob) -> None:
    session = repo.get_owned_session(job.session_id, job.owner_id)
    if session is None:
        raise ValueError("session not found for job")
    _check_primary_job_session(job, session)
    job.status = "retrieving_sources"
    db.commit()
    job.status = "generating"
    db.commit()
    AdaptiveRoadmapService(repo).generate_version(session)
    repo.set_status(session, "roadmap_review")


def _run_lesson_stage_job(db, repo: AdaptiveLearningRepository, job: GenerationJob) -> None:
    session = repo.get_owned_session(job.session_id, job.owner_id)
    if session is None:
        raise ValueError("session not found for job")
    _check_primary_job_session(job, session)
    node_id = job.payload.get("node_id")
    node = repo.get_owned_node(node_id, job.owner_id) if node_id else None
    if node is None:
        raise ValueError("node not found for lesson job")
    job.status = "retrieving_sources"
    db.commit()
    job.status = "generating"
    db.commit()
    AdaptiveLessonService(repo).prepare_lesson(session, node)


# Extended in Task 8 with an "adaptation" handler.
_HANDLERS: dict[str, Callable] = {
    "roadmap": _run_roadmap_job,
    "lesson_stage": _run_lesson_stage_job,
}


def run_generation_job(job_id: str) -> None:
    """Entry point RQ invokes with just the job id. Never raises — every
    outcome, including an unknown job kind or a mid-generation exception, is
    recorded on the GenerationJob row rather than surfaced as a worker crash,
    so the API always has somewhere durable to read status from."""
    db = SessionLocal()
    try:
        repo = AdaptiveLearningRepository(db)
        job = db.get(GenerationJob, job_id)
        if job is None:
            return
        if job.primary_scope:
            from backend.app.models.auth import User
            from backend.app.services.primary.learning import PrimaryLearning
            owner = db.get(User, job.owner_id)
            try:
                PrimaryLearning().validate_job(job, owner)
            except Exception as exc:  # noqa: BLE001 -- stale/disabled scope
                error_code = getattr(exc, "code", "PRIMARY_SCOPE_CHANGED")
                job.status = "failed"
                job.error_code = error_code
                db.commit()
                payload = dict(job.payload or {})
                if not payload.get("primary_refunded"):
                    payload["primary_refunded"] = True
                    job.payload = payload
                    db.commit()
                    _refund_reserved_unit(job, db)
                metrics.emit("generation_failed", job_id=job.id,
                             session_id=job.session_id, kind=job.kind,
                             error_code=error_code)
                return
        # The lease was stamped when the job was *enqueued*, so a job that
        # waited in the queue can look expired while it is perfectly healthy.
        # Restamp it from pickup — that matches RQ's own job_timeout clock, and
        # it is what lets recovery treat an expired lease as proof that no
        # worker is on this job rather than a guess.
        job.lease_expires_at = _now() + timedelta(
            seconds=settings.GENERATION_JOB_TIMEOUT_SECONDS)
        db.commit()
        handler = _HANDLERS.get(job.kind)
        if handler is None:
            job.status = "failed"
            job.error_code = "UNKNOWN_JOB_KIND"
            db.commit()
            metrics.emit("generation_failed", job_id=job.id, session_id=job.session_id,
                         kind=job.kind, error_code=job.error_code)
            _refund_reserved_unit(job, db)
            return
        try:
            handler(db, repo, job)
            job.status = "succeeded"
            job.progress_percent = 100
            db.commit()
        except Exception as exc:
            if isinstance(exc, PlannerOutputError):
                error_code = exc.error_code
                log.warning("generation_job_failed id=%s kind=%s code=%s",
                            job.id, job.kind, error_code)
            elif getattr(exc, "code", None):
                error_code = str(exc.code)
                log.warning("generation_job_failed id=%s kind=%s code=%s",
                            job.id, job.kind, error_code)
            else:
                error_code = "GENERATION_FAILED"
                log.exception("generation_job_failed id=%s kind=%s", job.id, job.kind)
            db.rollback()
            job = db.get(GenerationJob, job_id)
            job.status = "failed"
            job.error_code = error_code
            db.commit()
            if job.kind == "roadmap":
                # A failed lesson_stage job doesn't touch the session's own
                # status — it already has an active roadmap by then. A failed
                # roadmap job is the one case documented on LearningSession.status
                # ("... action_required on error") but never actually set, which
                # left the session stuck showing "roadmap_generating" forever.
                failed_session = repo.get_owned_session(job.session_id, job.owner_id)
                if failed_session is not None:
                    repo.set_status(failed_session, "action_required")
            metrics.emit("generation_failed", job_id=job.id, session_id=job.session_id,
                         kind=job.kind, error_code=job.error_code)
            _refund_reserved_unit(job, db)
    finally:
        db.close()
