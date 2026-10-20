#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the Level & XP system: /api/progress (spec §9).

Every endpoint is authenticated and scoped to the caller's own user id. There is
deliberately no client-facing award endpoint: XP is minted server-side only
(ProgressService.award, called by the services that evaluate the action).
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.api.routes.auth import get_current_user
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.services.progress_service import ProgressService
from backend.app.schemas.progress import (
    ProgressResponse, XpEventListResponse)

router = APIRouter(prefix="/api/progress", tags=["progress"])


def _service(db: Session) -> ProgressService:
    return ProgressService(ProgressRepository(db))


@router.get("", response_model=ProgressResponse)
def get_progress(user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Header + profile progress state for the current learner."""
    return _service(db).get_progress(user.id)


@router.get("/events", response_model=XpEventListResponse)
def list_events(limit: int = Query(default=20, ge=1, le=100),
                user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Recent XP ledger rows for the Progress profile (no anti-fraud internals)."""
    return {"events": _service(db).list_events(user.id, limit=limit)}
