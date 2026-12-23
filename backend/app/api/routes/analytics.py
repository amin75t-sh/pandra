#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Activation analytics & feedback routes (A1/A2).

The public event endpoint accepts ONLY the client-side vocabulary (page entry,
send attempt/error, answer display witness, «جوابم رو گرفتم»), validates that
the learner owns the referenced session/message, and stores no text. Display
witnesses dedupe per (learner, answer, started|completed), so streamed chunks
and history reloads count one sighting, not many.

The internal report endpoint is read-only and protected by a shared secret,
fail-closed when the token is unset (same rule as the win-back tick).
"""
import hmac
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app.api.routes.auth import get_current_user
from backend.app.config import settings
from backend.app.database import get_db
from backend.app.errors import forbidden, not_found
from backend.app.models.analytics import FEEDBACK_REASONS
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.services.analytics import events as ev
from backend.app.services.analytics.activation_report import build_activation_report
from backend.app.services.analytics.cause_report import (
    build_cause_report, feedback_summary, record_feedback)

log = logging.getLogger("analytics")

router = APIRouter(prefix="/api/app", tags=["analytics"])


class EventRequest(BaseModel):
    event_type: str
    session_id: Optional[str] = None
    message_id: Optional[str] = None
    meta: Optional[dict] = None
    client_event_id: Optional[str] = None
    occurred_at: Optional[datetime] = None
    version: Optional[str] = None


class FeedbackRequest(BaseModel):
    reason: str
    free_text: Optional[str] = None
    session_id: Optional[str] = None
    message_id: Optional[str] = None


def _owned_message(db: Session, user_id: str, message_id: str) -> TutorMessage:
    message = db.get(TutorMessage, message_id)
    if message is None:
        raise not_found("MESSAGE_NOT_FOUND", "پیام پیدا نشد.")
    session = db.get(TutorSession, message.session_id)
    if session is None or session.user_id != user_id:
        raise not_found("MESSAGE_NOT_FOUND", "پیام پیدا نشد.")
    return message


def _check_session(db: Session, user_id: str, session_id: str) -> None:
    session = db.get(TutorSession, session_id)
    if session is None or session.user_id != user_id:
        raise not_found("SESSION_NOT_FOUND", "گفتگو پیدا نشد.")


@router.post("/analytics/events", status_code=204)
def post_events(req: EventRequest, user=Depends(get_current_user),
                db: Session = Depends(get_db)):
    """Record one client-side analytics event (idempotent, PII-free)."""
    if req.event_type not in ev.CLIENT_EVENT_TYPES:
        raise forbidden("EVENT_NOT_ALLOWED", "این رویداد از کلاینت پذیرفته نیست.")
    if req.event_type in ("answer_display_started", "answer_display_completed",
                          "got_answer"):
        if not req.message_id:
            raise forbidden("EVENT_NOT_ALLOWED", "شناسهٔ پاسخ لازم است.")
    if req.session_id:
        _check_session(db, user.id, req.session_id)
    message = None
    if req.message_id:
        message = _owned_message(db, user.id, req.message_id)
        if req.session_id is None:
            req.session_id = message.session_id
    dedupe_key = None
    meta = dict(req.meta or {})
    if req.event_type == "answer_display_started":
        dedupe_key = ev.display_dedupe_key(user.id, req.message_id, "started")
    elif req.event_type == "answer_display_completed":
        dedupe_key = ev.display_dedupe_key(user.id, req.message_id, "completed")
    elif req.event_type == "got_answer":
        dedupe_key = f"got_answer:{ev.pseudonym(user.id)}:{req.message_id}"
        if message is not None and message.author != "ai":
            raise forbidden("EVENT_NOT_ALLOWED", "این پیام پاسخ همدرس نیست.")
    elif req.event_type == "welcome_gift_seen":
        dedupe_key = f"gift_seen:{ev.pseudonym(user.id)}"
    elif req.client_event_id:
        dedupe_key = f"client:{ev.pseudonym(user.id)}:{req.client_event_id}"

    ev.record_event(
        db, user.id, req.event_type,
        session_id=req.session_id, message_id=req.message_id,
        occurred_at=req.occurred_at, meta=meta, version=req.version,
        dedupe_key=dedupe_key, commit=True)
    return None


@router.post("/feedback/after-first-answer")
def post_feedback(req: FeedbackRequest, user=Depends(get_current_user),
                  db: Session = Depends(get_db)) -> dict:
    """Optional answer to «بعد از جواب اول چی شد؟» (one per learner)."""
    if req.reason not in FEEDBACK_REASONS:
        raise forbidden("FEEDBACK_REASON_INVALID", "گزینهٔ نامعتبر است.")
    if req.session_id:
        _check_session(db, user.id, req.session_id)
    if req.message_id:
        _owned_message(db, user.id, req.message_id)
    row = record_feedback(
        db, user.id, req.reason, free_text=req.free_text,
        session_id=req.session_id, message_id=req.message_id)
    if row is not None:
        ev.record_event(
            db, user.id, "feedback_submitted", session_id=req.session_id,
            message_id=req.message_id,
            dedupe_key=f"feedback:{ev.pseudonym(user.id)}", commit=True)
    return {"status": "recorded" if row is not None else "already_recorded"}


def require_analytics_token(
        x_internal_token: Optional[str] = Header(default=None,
                                                  alias="X-Internal-Token")) -> None:
    if (not settings.ANALYTICS_INTERNAL_TOKEN or x_internal_token is None
            or not hmac.compare_digest(x_internal_token.encode("utf-8"),
                                       settings.ANALYTICS_INTERNAL_TOKEN.encode("utf-8"))):
        raise forbidden("INVALID_INTERNAL_TOKEN", "Invalid or missing internal token.")


internal_router = APIRouter(
    prefix="/internal/analytics", tags=["analytics-internal"],
    include_in_schema=False, dependencies=[Depends(require_analytics_token)])


@internal_router.get("/activation-report")
def activation_report_endpoint(
        start: str, end: str, data_cutoff: Optional[str] = None,
        include_causes: bool = False,
        db: Session = Depends(get_db)) -> JSONResponse:
    try:
        report = build_activation_report(db, start, end, data_cutoff=data_cutoff)
    except ValueError as exc:
        raise forbidden("INVALID_RANGE", str(exc))
    payload: dict = dict(report)
    if include_causes:
        payload["causes"] = build_cause_report(report, feedback=feedback_summary(db))
    return JSONResponse(payload)


@internal_router.get("/feedback-summary")
def feedback_summary_endpoint(db: Session = Depends(get_db)) -> dict:
    return feedback_summary(db)


@internal_router.get("/gift-funnel")
def gift_funnel_endpoint(since: Optional[str] = None,
                         db: Session = Depends(get_db)) -> dict:
    since_dt = None
    if since:
        since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
        if since_dt.tzinfo is not None:
            since_dt = since_dt.astimezone(timezone.utc).replace(tzinfo=None)
    return ev.welcome_gift_funnel(db, since=since_dt)
