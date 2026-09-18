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

from backend.app.config import settings
from backend.app.database import SessionLocal, init_db
from backend.app.errors import APIError, api_error_handler, api_error_response
from backend.app.api.routes import (
    roadmaps, auth, tutor, progress, account, adaptive_learning, catalog, daily_challenge)
from backend.app.services.generation_queue import GenerationQueue, build_rq_queue
from ai.config.paths import OUTPUT_DIR

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    # Real RQ/Redis wiring only when the feature is explicitly enabled — a
    # default local/test run never attempts a live Redis connection.
    app.state.rq_queue = build_rq_queue() if settings.ADAPTIVE_LEARNING_ENABLED else None
    _recover_generation_jobs(app.state.rq_queue)
    yield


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

# Textbook figures cropped by ai/cli/extract_figures.py, referenced from answer
# markdown as ![...](/media/figures/<book_id>/<name>.png). Read-only, served
# directly from disk -- no upload endpoint, nothing writes here at request time.
_FIGURES_DIR = os.path.join(OUTPUT_DIR, "figures")
os.makedirs(_FIGURES_DIR, exist_ok=True)
app.mount("/media/figures", StaticFiles(directory=_FIGURES_DIR), name="figures")
