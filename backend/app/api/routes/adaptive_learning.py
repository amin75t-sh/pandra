#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the AdaptiveLearning module: /api/adaptive-sessions.

Every route requires auth; every lookup is ownership-scoped (a stranger's
session/node/lesson id 404s exactly like a missing one — see
docs/plans/adaptive-topic-learning/04-backend-architecture.md)."""
import logging
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.api.routes.auth import get_current_user
from backend.app.errors import not_found
from backend.app.models.adaptive_learning import LearningSession
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.schemas.adaptive_learning import (
    CreateSessionRequest, DiagnosticResponse, DiagnosticResultResponse,
    DiagnosticSkipRequest, DiagnosticSubmitRequest, SessionResponse)
from backend.app.services.adaptive_learning_service import AdaptiveLearningService
from backend.app.services.diagnostic_service import DiagnosticService

log = logging.getLogger("adaptive_learning")
router = APIRouter(prefix="/api/adaptive-sessions", tags=["adaptive-learning"],
                   dependencies=[Depends(get_current_user)])


def _session_resp(s: LearningSession) -> SessionResponse:
    return SessionResponse(
        id=s.id, book_id=s.book_id, chapter_id=s.chapter_id, topic_id=s.topic_id,
        goal=s.goal, time_budget_minutes=s.time_budget_minutes, target_date=s.target_date,
        declared_level=s.declared_level, status=s.status,
        current_roadmap_version_id=s.current_roadmap_version_id,
        roadmap_version=s.roadmap_version, created_at=s.created_at)


def _owned_session_or_404(repo: AdaptiveLearningRepository, session_id: str,
                          user_id: str) -> LearningSession:
    session = repo.get_owned_session(session_id, user_id)
    if session is None:
        raise not_found("SESSION_NOT_FOUND", "Learning session not found.")
    return session


@router.post("", response_model=SessionResponse, status_code=201)
def create_session(req: CreateSessionRequest, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    svc = AdaptiveLearningService(AdaptiveLearningRepository(db))
    session = svc.create_session(user.id, req)
    log.info("adaptive_session_created id=%s user=%s topic=%s", session.id, user.id,
             session.topic_id)
    return _session_resp(session)


@router.get("/{session_id}", response_model=SessionResponse)
def get_session(session_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    return _session_resp(session)


@router.post("/{session_id}/diagnostic/start", response_model=DiagnosticResponse)
def start_diagnostic(session_id: str, db: Session = Depends(get_db),
                     user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    return DiagnosticService(repo).start(session)


@router.post("/{session_id}/diagnostic/submit", response_model=DiagnosticResultResponse)
def submit_diagnostic(session_id: str, req: DiagnosticSubmitRequest,
                      db: Session = Depends(get_db), user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    return DiagnosticService(repo).submit(session, req.answers)


@router.post("/{session_id}/diagnostic/skip", response_model=SessionResponse)
def skip_diagnostic(session_id: str, req: DiagnosticSkipRequest,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    svc = AdaptiveLearningService(repo)
    updated = svc.skip_diagnostic(session, req.declared_level)
    return _session_resp(updated)
