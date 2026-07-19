"""Focus (study-timer) sessions.

  POST /api/app/focus/sessions                 {topic?, minutes?} -> {id, plannedMinutes}
  POST /api/app/focus/sessions/<id>/complete   {minutes}          -> {actualMinutes, xpAwarded}
"""
from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request
from sqlalchemy import select

from ..auth import auth_required
from ..errors import bad_request, not_found
from ..models import FocusSession
from ..services import progress_service

bp = Blueprint("focus", __name__, url_prefix="/api/app/focus")


@bp.post("/sessions")
@auth_required
def start_session():
    body = request.get_json(silent=True) or {}
    minutes = int(body.get("minutes", 25) or 25)
    topic = (body.get("topic") or "مطالعه").strip()
    sess = FocusSession(user_id=g.user.id, topic=topic, planned_minutes=minutes, actual_minutes=0)
    g.db.add(sess)
    g.db.commit()
    g.db.refresh(sess)
    return jsonify({"id": sess.id, "topic": sess.topic, "plannedMinutes": sess.planned_minutes, "startSeconds": minutes * 60})


@bp.post("/sessions/<session_id>/complete")
@auth_required
def complete_session(session_id: str):
    body = request.get_json(silent=True) or {}
    try:
        minutes = int(body.get("minutes", 25))
    except (TypeError, ValueError):
        raise bad_request("مدت زمان نامعتبر است.")
    if minutes <= 0:
        raise bad_request("مدت زمان باید مثبت باشد.")
    db = g.db
    sess = db.execute(
        select(FocusSession).where(FocusSession.id == session_id, FocusSession.user_id == g.user.id)
    ).scalars().first()
    if sess is None:
        raise not_found("جلسه پیدا نشد.")
    if sess.completed_at is not None:
        raise bad_request("این جلسه قبلاً تکمیل شده است.")

    sess.actual_minutes = minutes
    sess.completed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    # 1 XP per focused minute (rounded) — ties study time to progression.
    xp = max(1, round(minutes))
    progress_service.award_xp(db, g.user.id, xp, "focus")
    db.commit()
    return jsonify({"actualMinutes": sess.actual_minutes, "xpAwarded": xp})
