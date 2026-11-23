#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the profile surfaces: /api/app.

Settings, focus sessions, notifications, achievements and quiz results — the
endpoints that replace the frontend's `mockData.ts`. Every route is
bearer-authenticated and scoped to the caller: the user id always comes from the
token, never from the path or body.
"""
import logging
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.api.routes.auth import get_current_user
from backend.app.repositories.account_repository import AccountRepository
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.services.account_service import AccountService
from backend.app.services.progress_service import ProgressService
from backend.app.services import notification_dispatch
from backend.app.schemas.account import (
    SettingsResponse, SettingsUpdateRequest,
    FocusSessionCreateRequest, FocusSessionUpdateRequest, FocusSessionResponse,
    FocusSessionListResponse, FocusSummaryResponse,
    NotificationListResponse, NotificationItem,
    GenerationSeenRequest, GenerationSeenResponse,
    AchievementListResponse,
    QuizResultCreateRequest, QuizResultResponse, QuizResultListResponse,
    ProfileResponse)

log = logging.getLogger("account")
router = APIRouter(prefix="/api/app", tags=["account"])


def _service(db: Session) -> AccountService:
    return AccountService(AccountRepository(db), ProgressService(ProgressRepository(db)))


# ---- settings ---------------------------------------------------------------
@router.get("/settings", response_model=SettingsResponse)
def get_settings(user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Current learner's settings, defaulted on first read."""
    return _service(db).get_settings(user.id)


@router.patch("/settings", response_model=SettingsResponse)
def update_settings(req: SettingsUpdateRequest, user=Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Partial update — only the fields present in the body change."""
    return _service(db).update_settings(user.id, req.model_dump(exclude_unset=True))


# ---- focus sessions ---------------------------------------------------------
@router.post("/focus/sessions", response_model=FocusSessionResponse)
def start_focus_session(req: FocusSessionCreateRequest, user=Depends(get_current_user),
                        db: Session = Depends(get_db)):
    """Open a focus session; the returned id drives every later update."""
    return _service(db).start_focus_session(
        user.id, topic=req.topic, goal=req.goal, planned_seconds=req.plannedSeconds)


@router.patch("/focus/sessions/{session_id}", response_model=FocusSessionResponse)
def update_focus_session(session_id: str, req: FocusSessionUpdateRequest,
                         user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Advance the timer's state machine. Completing a session awards XP once."""
    out = _service(db).update_focus_session(
        user.id, session_id, status=req.status, elapsed_seconds=req.elapsedSeconds)
    if out["awards"]:
        log.info("focus_completed user=%s session=%s awarded=%s",
                 user.id, session_id, out["awards"][0]["awardedXp"])
    return out


@router.get("/focus/sessions", response_model=FocusSessionListResponse)
def list_focus_sessions(limit: int = Query(default=20, ge=1, le=100),
                        user=Depends(get_current_user), db: Session = Depends(get_db)):
    return {"sessions": _service(db).list_focus_sessions(user.id, limit=limit)}


@router.get("/focus/summary", response_model=FocusSummaryResponse)
def focus_summary(user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Totals behind the profile's focus-hours stat."""
    return _service(db).focus_summary(user.id)


# ---- notifications ----------------------------------------------------------
@router.get("/notifications", response_model=NotificationListResponse)
def list_notifications(limit: int = Query(default=30, ge=1, le=100),
                       user=Depends(get_current_user), db: Session = Depends(get_db)):
    return _service(db).list_notifications(user.id, limit=limit)


@router.post("/notifications/read-all", response_model=NotificationListResponse)
def mark_all_notifications_read(user=Depends(get_current_user),
                                db: Session = Depends(get_db)):
    return _service(db).mark_all_notifications_read(user.id)


@router.post("/notifications/{notification_id}/read", response_model=NotificationItem)
def mark_notification_read(notification_id: str, user=Depends(get_current_user),
                           db: Session = Depends(get_db)):
    return _service(db).mark_notification_read(user.id, notification_id)


@router.post("/notifications/seen", response_model=GenerationSeenResponse)
def mark_generation_seen(req: GenerationSeenRequest, user=Depends(get_current_user),
                         db: Session = Depends(get_db)):
    """Mark the notification for a roadmap/lesson the app has just rendered as
    read. A `node_id` means a lesson; without one it is the roadmap itself."""
    kind = "lesson_ready" if req.node_id else "roadmap_ready"
    read = notification_dispatch.mark_opened(
        db, user.id, kind=kind, roadmap_id=req.roadmap_id, node_id=req.node_id)
    return GenerationSeenResponse(read=read)


@router.delete("/notifications/{notification_id}", status_code=204)
def delete_notification(notification_id: str, user=Depends(get_current_user),
                        db: Session = Depends(get_db)):
    _service(db).delete_notification(user.id, notification_id)
    return Response(status_code=204)


# ---- achievements -----------------------------------------------------------
@router.get("/achievements", response_model=AchievementListResponse)
def list_achievements(user=Depends(get_current_user), db: Session = Depends(get_db)):
    """The full badge catalogue with this learner's earned flags."""
    return _service(db).list_achievements(user.id)


# ---- quiz results -----------------------------------------------------------
@router.post("/quiz-results", response_model=QuizResultResponse)
def record_quiz_result(req: QuizResultCreateRequest, user=Depends(get_current_user),
                       db: Session = Depends(get_db)):
    """Store a finished quiz run. `score` is derived server-side."""
    return _service(db).record_quiz_result(user.id, req.model_dump())


@router.get("/quiz-results", response_model=QuizResultListResponse)
def list_quiz_results(limit: int = Query(default=20, ge=1, le=100),
                      user=Depends(get_current_user), db: Session = Depends(get_db)):
    return {"results": _service(db).list_quiz_results(user.id, limit=limit)}


# ---- profile aggregate ------------------------------------------------------
@router.get("/profile", response_model=ProfileResponse)
def get_profile(user=Depends(get_current_user), db: Session = Depends(get_db)):
    """One call for the whole profile screen."""
    return _service(db).get_profile(user)
