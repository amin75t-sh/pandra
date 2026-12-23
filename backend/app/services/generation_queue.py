#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Durable job records around RQ. The GenerationJob row is the source of
truth for status; RQ only decides *when* a worker picks the job up. A worker
restart never loses progress because the API and the worker both read/write
the same row, keyed by job id — RQ itself is handed nothing but that id.

`rq_queue` is an injected seam: pass a real `rq.Queue` in production wiring,
leave it `None` in tests/dev without a running Redis, and enqueue() still
behaves correctly for identity/idempotency — it just doesn't hand the job to
a worker.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models.adaptive_learning import GenerationJob

# Jobs in these statuses are actively "leased" by a worker; anything else
# (succeeded/failed) is terminal and never eligible for recovery.
_ACTIVE_STATUSES = ("queued", "retrieving_sources", "generating", "validating", "retrying")
_TERMINAL_STATUSES = ("succeeded", "failed")

log = logging.getLogger("generation_queue")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def build_rq_queue(name: Optional[str] = None) -> Optional[Any]:
    """Construct a real RQ queue for production wiring. Called from main.py's
    lifespan (never from a request handler; handlers go through
    app.state.rq_queue / app.state.notification_queue). Building is lazy —
    Redis is only contacted when a job is enqueued — so a local run without
    Redis still boots; the enqueue is what fails (and is caught upstream)."""
    from redis import Redis
    from rq import Queue
    connection = Redis.from_url(settings.REDIS_URL)
    return Queue(name or settings.ADAPTIVE_QUEUE_NAME, connection=connection)


class GenerationQueue:
    def __init__(self, db: Session, rq_queue: Optional[Any] = None):
        self.db = db
        self.rq_queue = rq_queue

    def enqueue(self, kind: str, owner_id: str, session_id: str, idempotency_key: str,
               payload: dict) -> tuple[GenerationJob, bool]:
        """Return `(job, created)`.

        The flag exists for the paywall: a reservation belongs to a job id,
        not to a call. A retry carrying the same idempotency key hands back
        the original job (`created=False`) and must not charge a second
        unit — see the two adaptive routes that call this and then consume a
        unit only `if created`."""
        existing = self._find(owner_id, idempotency_key)
        if existing is not None:
            # An earlier request may have persisted this row and then failed to
            # hand it to RQ (Redis down mid-request). Returning it unchecked is
            # what strands a session on "queued" forever, so re-dispatch it.
            return self.ensure_dispatched(existing), False

        primary_scope = payload.get("primary_scope") if isinstance(payload, dict) else None
        job = GenerationJob(owner_id=owner_id, session_id=session_id, kind=kind,
                            status="queued", idempotency_key=idempotency_key,
                            payload=payload, primary_scope=primary_scope)
        self.db.add(job)
        try:
            self.db.commit()
        except IntegrityError:
            # a concurrent request with the same key won the race; use its row
            self.db.rollback()
            found = self._find(owner_id, idempotency_key)
            if found is None:
                raise
            return self.ensure_dispatched(found), False
        self.db.refresh(job)
        return self.ensure_dispatched(job), True

    def ensure_dispatched(self, job: GenerationJob) -> GenerationJob:
        """Guarantee that a non-terminal job is actually known to RQ.

        The job row is committed before the RQ hand-off (the worker needs an id
        to read), so a broker outage in between leaves a durable `queued` row no
        worker will ever see — and `idempotency_key` reuse would otherwise keep
        handing that dead row back to the client. A missing lease is exactly
        that state, so re-dispatching here makes the orphan self-healing; if the
        broker is still unreachable the job is marked `failed` rather than left
        pending, so the UI can offer a retry instead of spinning forever.

        No-ops when `rq_queue` is None (tests/dev without Redis), where jobs are
        expected to stay `queued`."""
        if self.rq_queue is None or job.status in _TERMINAL_STATUSES:
            return job
        if job.lease_expires_at is not None:
            return job
        try:
            self._dispatch(job)
        except Exception:
            log.exception("generation_job_dispatch_failed id=%s kind=%s", job.id, job.kind)
            self.db.rollback()
            job.status = "failed"
            job.error_code = "QUEUE_UNAVAILABLE"
            job.lease_expires_at = None
            self.db.commit()
            self.db.refresh(job)
        return job

    def _dispatch(self, job: GenerationJob) -> None:
        """Hand the job to RQ and stamp the lease that marks it as dispatched."""
        self.rq_queue.enqueue("backend.app.workers.adaptive_jobs.run_generation_job",
                              job.id, job_timeout=settings.GENERATION_JOB_TIMEOUT_SECONDS)
        job.lease_expires_at = _now() + timedelta(
            seconds=settings.GENERATION_JOB_TIMEOUT_SECONDS)
        self.db.commit()
        self.db.refresh(job)

    def get_owned_job(self, job_id: str, owner_id: str) -> Optional[GenerationJob]:
        stmt = select(GenerationJob).where(GenerationJob.id == job_id,
                                           GenerationJob.owner_id == owner_id)
        return self.db.scalars(stmt).first()

    def recover_stale_jobs(self, now: Optional[datetime] = None) -> list[str]:
        """Reset any job whose lease expired back to `queued` so it gets
        picked up again — covers a worker that crashed mid-job.

        Safe to re-dispatch because the worker renews the lease when it picks a
        job up (see `workers/adaptive_jobs.run_generation_job`), so an expired
        lease means no worker is on this job rather than merely that it is slow."""
        now = now or _now()
        stmt = select(GenerationJob).where(
            GenerationJob.status.in_(_ACTIVE_STATUSES),
            GenerationJob.lease_expires_at.isnot(None),
            GenerationJob.lease_expires_at < now)
        stale = list(self.db.scalars(stmt).all())
        for job in stale:
            job.status = "queued"
            job.lease_expires_at = None
        if stale:
            self.db.commit()
        # Clearing the lease is only half the recovery: without a fresh RQ
        # hand-off the row would sit at "queued" forever, which is the very
        # state this is meant to rescue.
        for job in stale:
            self.ensure_dispatched(job)
        return [job.id for job in stale]

    def find(self, owner_id: str, idempotency_key: str) -> Optional[GenerationJob]:
        """The owner's job for this key, if one was already created."""
        return self._find(owner_id, idempotency_key)

    def _find(self, owner_id: str, idempotency_key: str) -> Optional[GenerationJob]:
        stmt = select(GenerationJob).where(GenerationJob.owner_id == owner_id,
                                           GenerationJob.idempotency_key == idempotency_key)
        return self.db.scalars(stmt).first()
