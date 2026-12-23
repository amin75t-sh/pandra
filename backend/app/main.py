#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI application entry point for the Persian educational RAG backend.

Run from the PROJECT ROOT (so shared modules + .env + output/ resolve):
    uvicorn backend.app.main:app --reload
"""
import logging
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from backend.app.admin import mount_admin
from backend.app.config import settings
from backend.app.database import SessionLocal, init_db
from backend.app.errors import APIError, api_error_handler, api_error_response
from backend.app.api.routes import (
    roadmaps, auth, tutor, progress, account, adaptive_learning, catalog, daily_challenge,
    billing, devices, app_release, final_exam, referral, winback, analytics, campaigns,
    billing_jobs)
from backend.app.services.generation_queue import GenerationQueue, build_rq_queue
from ai.config.paths import OUTPUT_DIR

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    _warn_if_payment_gateway_is_mock()
    _sweep_uploads_at_startup()
    # Real RQ/Redis wiring only when the feature is explicitly enabled — a
    # default local/test run never attempts a live Redis connection.
    app.state.rq_queue = build_rq_queue() if settings.ADAPTIVE_LEARNING_ENABLED else None
    # Its own queue, always wired: the delayed "your lesson is ready" push is
    # not part of adaptive learning and must work with that flag off. Building
    # a Queue does not contact Redis — only enqueueing does, and that call is
    # best-effort (services/notification_dispatch.py).
    app.state.notification_queue = build_rq_queue(settings.NOTIFICATION_QUEUE_NAME)
    _recover_generation_jobs(app.state.rq_queue)
    yield


def _warn_if_payment_gateway_is_mock() -> None:
    """`PAYMENT_GATEWAY` defaults to "mock" -- the only fail-OPEN decision on
    the paywall: `ZarinpalGateway` refuses to even construct without a
    merchant id (see gateways.py), but `MockGateway` has no such guard --
    it happily activates a subscription for free, no bank behind it, and
    says nothing. A deployment that simply forgets to set
    PAYMENT_GATEWAY=zarinpal gives every plan away silently. Not changing
    the default -- the spec chose "mock" deliberately, for dev/test -- but a
    production boot on it must not go unnoticed.
    """
    if settings.PAYMENT_GATEWAY == "mock":
        logging.getLogger("billing").warning(
            "billing: PAYMENT_GATEWAY=mock -- NO REAL PAYMENT IS BEING TAKEN. "
            "Every checkout will activate a subscription for free. If this is "
            "not a dev/test environment, set PAYMENT_GATEWAY=zarinpal (and "
            "ZARINPAL_MERCHANT_ID) before learners can reach /billing/checkout.")


def _sweep_uploads_at_startup() -> None:
    """Best-effort, same shape as `_recover_generation_jobs` below: skipping a
    sweep costs at most a few extra days of stale files — harmless, since the
    plan already tolerates that (the backend restarts on every deploy) — but
    a DB hiccup or an `output/uploads/` volume that hasn't mounted yet raising
    here must not take the whole app down on every route just for housekeeping.
    Do not remove this guard.
    """
    try:
        sweep_orphan_uploads()
    except Exception:
        logging.getLogger("main").exception("orphan attachment sweep failed at startup")
    try:
        sweep_expired_uploads()
    except Exception:
        logging.getLogger("main").exception("expired attachment sweep failed at startup")


def sweep_orphan_uploads(db=None) -> int:
    """Delete uploads that were never attached to a message.

    A student can pick an image and never send it; without this the directory
    grows forever with files no conversation references.
    """
    from backend.app.repositories.tutor_repository import TutorRepository
    from backend.app.services import attachment_store

    own = db is None
    db = db or SessionLocal()
    try:
        ids = TutorRepository(db).sweep_orphan_attachments(older_than_hours=24)
        for attachment_id in ids:
            attachment_store.delete_file(attachment_id)
        return len(ids)
    finally:
        if own:
            db.close()


def sweep_expired_uploads(db=None) -> int:
    """Delete image files past the 30-day retention window.

    Only the file and its row go. The message, the reading extracted from it and
    the answer all stay, so the conversation remains readable — `attachment_url`
    simply serialises as null and the client shows a placeholder. These are
    photos minors took at home; keeping them forever is not something the
    feature needs.
    """
    from backend.app.repositories.tutor_repository import TutorRepository
    from backend.app.services import attachment_store

    own = db is None
    db = db or SessionLocal()
    try:
        ids = TutorRepository(db).sweep_expired_attachments(
            older_than_days=settings.ATTACHMENT_RETENTION_DAYS)
        for attachment_id in ids:
            attachment_store.delete_file(attachment_id)
        return len(ids)
    finally:
        if own:
            db.close()


def _recover_generation_jobs(rq_queue) -> None:
    """Re-dispatch jobs a previous process left mid-flight. Without this the
    only recovery path in GenerationQueue never runs in production, and a
    worker/broker restart strands every in-flight job at its last status.
    Best-effort: a broker that is still down must not block startup."""
    if rq_queue is None:
        return
    db = SessionLocal()
    try:
        recovered = GenerationQueue(db, rq_queue).recover_stale_jobs()
        if recovered:
            logging.getLogger("main").info("recovered %d stale generation job(s): %s",
                                           len(recovered), ", ".join(recovered))
    except Exception:
        logging.getLogger("main").exception("generation job recovery failed at startup")
    finally:
        db.close()

app = FastAPI(title="Persian Educational RAG — Roadmap Module", version="1.0.0",
              lifespan=lifespan)

# dev CORS: allow the basic test frontend (file:// or any localhost port) to call us
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

app.add_exception_handler(APIError, api_error_handler)

@app.exception_handler(RequestValidationError)
async def _req_validation(_, exc: RequestValidationError):
    # jsonable_encoder, not raw exc.errors(): a model_validator that raises a
    # bare ValueError (e.g. PostMessageRequest) puts that exception object
    # itself in errors()[i]['ctx']['error'], which plain json.dumps can't
    # serialize — that would 500 instead of reporting the 400 it should be.
    return api_error_response(400, "BAD_REQUEST", "Invalid request body.",
                              {"errors": jsonable_encoder(exc.errors())})

@app.exception_handler(ValidationError)
async def _resp_validation(_, exc: ValidationError):
    return api_error_response(422, "SCHEMA_VALIDATION_ERROR", "Output failed validation.",
                              {"errors": jsonable_encoder(exc.errors())})

@app.get("/health")
def health():
    return {"status": "ok"}

# Staff admin panel — a no-op unless ADMIN_PANEL_ENABLED and a password are set.
mount_admin(app)

app.include_router(roadmaps.router)
app.include_router(auth.router)
app.include_router(tutor.router)
app.include_router(progress.router)
app.include_router(account.router)
app.include_router(adaptive_learning.router)
app.include_router(adaptive_learning.jobs_router)
app.include_router(catalog.router)
app.include_router(daily_challenge.router)
app.include_router(daily_challenge.internal_router)
app.include_router(billing.router)
app.include_router(devices.router)
app.include_router(app_release.router)
app.include_router(app_release.internal_router)
app.include_router(final_exam.router)
app.include_router(referral.router)
app.include_router(winback.router)
app.include_router(winback.internal_router)
app.include_router(analytics.router)
app.include_router(analytics.internal_router)
app.include_router(campaigns.router)
app.include_router(campaigns.internal_router)
app.include_router(billing_jobs.internal_router)

# Textbook figures cropped by ai/cli/extract_figures.py, referenced from answer
# markdown as ![...](/media/figures/<book_id>/<name>.png). Read-only, served
# directly from disk -- no upload endpoint, nothing writes here at request time.
_FIGURES_DIR = os.path.join(OUTPUT_DIR, "figures")
os.makedirs(_FIGURES_DIR, exist_ok=True)
app.mount("/media/figures", StaticFiles(directory=_FIGURES_DIR), name="figures")
