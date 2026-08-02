#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Serializable RQ job functions. RQ imports this module by dotted path in a
separate worker process, so `run_generation_job` must not close over
anything from the enqueuing request — it opens its own DB session, exactly
like RoadmapSuggestionService._build_roadmap does today for BackgroundTasks.
"""
import logging
from typing import Callable

from ai.rag.roadmap_planner import PlannerOutputError
from backend.app.database import SessionLocal
from backend.app.models.adaptive_learning import GenerationJob
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.services.adaptive_lesson_service import AdaptiveLessonService
from backend.app.services.adaptive_metrics import metrics
from backend.app.services.adaptive_roadmap_service import AdaptiveRoadmapService

log = logging.getLogger("adaptive_jobs")


def _run_roadmap_job(db, repo: AdaptiveLearningRepository, job: GenerationJob) -> None:
    session = repo.get_owned_session(job.session_id, job.owner_id)
    if session is None:
        raise ValueError("session not found for job")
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
        handler = _HANDLERS.get(job.kind)
        if handler is None:
            job.status = "failed"
            job.error_code = "UNKNOWN_JOB_KIND"
            db.commit()
            metrics.emit("generation_failed", job_id=job.id, session_id=job.session_id,
                         kind=job.kind, error_code=job.error_code)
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
            else:
                error_code = "GENERATION_FAILED"
                log.exception("generation_job_failed id=%s kind=%s", job.id, job.kind)
            db.rollback()
            job = db.get(GenerationJob, job_id)
            job.status = "failed"
            job.error_code = error_code
            db.commit()
            metrics.emit("generation_failed", job_id=job.id, session_id=job.session_id,
                         kind=job.kind, error_code=job.error_code)
    finally:
        db.close()
