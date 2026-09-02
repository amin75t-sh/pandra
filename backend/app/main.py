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
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from backend.app.config import settings
from backend.app.database import init_db
from backend.app.errors import APIError, api_error_handler, api_error_response
from backend.app.api.routes import roadmaps, auth, tutor, progress, account, adaptive_learning, catalog
from backend.app.services.generation_queue import build_rq_queue
from ai.config.paths import OUTPUT_DIR

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    # Real RQ/Redis wiring only when the feature is explicitly enabled — a
    # default local/test run never attempts a live Redis connection.
    app.state.rq_queue = build_rq_queue() if settings.ADAPTIVE_LEARNING_ENABLED else None
    yield

app = FastAPI(title="Persian Educational RAG — Roadmap Module", version="1.0.0",
              lifespan=lifespan)

# dev CORS: allow the basic test frontend (file:// or any localhost port) to call us
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

app.add_exception_handler(APIError, api_error_handler)

@app.exception_handler(RequestValidationError)
async def _req_validation(_, exc: RequestValidationError):
    return api_error_response(400, "BAD_REQUEST", "Invalid request body.",
                              {"errors": exc.errors()})

@app.exception_handler(ValidationError)
async def _resp_validation(_, exc: ValidationError):
    return api_error_response(422, "SCHEMA_VALIDATION_ERROR", "Output failed validation.",
                              {"errors": exc.errors()})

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

# Textbook figures cropped by ai/cli/extract_figures.py, referenced from answer
# markdown as ![...](/media/figures/<book_id>/<name>.png). Read-only, served
# directly from disk -- no upload endpoint, nothing writes here at request time.
_FIGURES_DIR = os.path.join(OUTPUT_DIR, "figures")
os.makedirs(_FIGURES_DIR, exist_ok=True)
app.mount("/media/figures", StaticFiles(directory=_FIGURES_DIR), name="figures")
