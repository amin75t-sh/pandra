#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the Level & XP system: /api/progress (spec §9).

Every endpoint is authenticated and scoped to the caller's own user id — the
awarding endpoint takes the user from the bearer token, never from the request
body, so a client can never award XP to someone else or spoof the amount.
"""
import logging
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.api.routes.auth import get_current_user
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.services.progress_service import ProgressService
from backend.app.schemas.progress import (
    XpEventRequest, XpEventResponse, ProgressResponse, XpEventListResponse)

log = logging.getLogger("progress")
router = APIRouter(prefix="/api/progress", tags=["progress"])


def _service(db: Session) -> ProgressService:
    return ProgressService(ProgressRepository(db))


@router.post("/xp-events", response_model=XpEventResponse)
def create_xp_event(req: XpEventRequest, user=Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Award XP for an already-evaluated learning action. Server-authoritative:
    idempotency + daily cap + XP amount are all enforced here."""
    out = _service(db).award(
        user.id, event_type=req.eventType, idempotency_key=req.idempotencyKey,
        lesson_id=req.lessonId, attempt_id=req.attemptId,
        source_entity_type=req.sourceEntityType, source_entity_id=req.sourceEntityId,
        metadata=req.metadata)
    log.info("xp_award user=%s type=%s awarded=%s cap=%s leveledUp=%s",
             user.id, req.eventType, out["awardedXp"], out["capApplied"], out["leveledUp"])
    return out


@router.get("", response_model=ProgressResponse)
def get_progress(user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Header + profile progress state for the current learner."""
    return _service(db).get_progress(user.id)


@router.get("/events", response_model=XpEventListResponse)
def list_events(limit: int = Query(default=20, ge=1, le=100),
                user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Recent XP ledger rows for the Progress profile (no anti-fraud internals)."""
    return {"events": _service(db).list_events(user.id, limit=limit)}
