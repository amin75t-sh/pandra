"""Profile: identity + progression + settings.

  GET   /api/app/profile          -> full profile payload
  PATCH /api/app/profile          {display_name?, grade?, field?, daily_goal_minutes?, reminders_on?}
"""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request
from sqlalchemy import select

from ..auth import auth_required
from ..errors import bad_request
from ..models import XpLog
from ..services import progress_service
from ..services.progress_service import current_streak, level_from_xp, profile_stats, total_xp

bp = Blueprint("profile", __name__, url_prefix="/api/app/profile")


def _payload(db, user) -> dict:
    total = total_xp(db, user.id)
    level, within, span, pct = level_from_xp(total)
    # Recent XP entries → activity feed.
    recent = (
        db.execute(
            select(XpLog).where(XpLog.user_id == user.id).order_by(XpLog.created_at.desc()).limit(5)
        )
        .scalars()
        .all()
    )
    activity = [
        {
            "icon": "focus" if e.reason == "focus" else "correct" if e.reason == "quiz" else "book",
            "title": {"focus": "جلسه تمرکز کامل", "quiz": "پاسخ صحیح در آزمون", "lesson": "مطالعه درس"}.get(e.reason, "فعالیت"),
            "time": e.created_at.strftime("%H:%M"),
            "xp": f"+{e.amount} XP",
        }
        for e in recent
    ]
    if not activity:
        activity = [
            {"icon": "focus", "title": "جلسه تمرکز کامل", "time": "امروز، ۱۲:۴۰", "xp": "+۳۰ XP"},
            {"icon": "correct", "title": "پاسخ صحیح در آزمون", "time": "امروز، ۱۱:۱۵", "xp": "+۲۰ XP"},
        ]
    return {
        "initial": (user.display_name or "ع")[0],
        "name": user.display_name or "کاربر",
        "sub": f"پایهٔ {user.grade or 'یازدهم'} — رشتهٔ {user.field or 'ریاضی'}",
        "level": level,
        "xp": total,
        "xpToNext": total + (span - within) if span else total,
        "xpProgress": pct,
        "stats": profile_stats(db, user),
        "badges": _badges(total, current_streak(db, user.id)),
        "activity": activity,
        "settings": [
            {"icon": "target", "label": "هدف روزانه", "value": f"{user.daily_goal_minutes} دقیقه"},
            {"icon": "bell", "label": "یادآوری‌های هوشمند", "value": "روشن" if user.reminders_on else "خاموش"},
            {"icon": "globe", "label": "زبان", "value": "فارسی"},
            {"icon": "shield", "label": "حریم خصوصی"},
        ],
    }


def _badges(total_xp: int, streak: int) -> list[dict]:
    return [
        {"icon": "flame", "label": "روند ۱۰ روزه", "locked": streak < 10},
        {"icon": "medal", "label": "اولین درسنامهٔ کامل", "locked": total_xp < 100},
        {"icon": "correct", "label": "۵۰ پاسخ درست", "locked": total_xp < 200},
        {"icon": "bolt", "label": "۵۰۰ XP", "locked": total_xp < 500},
        {"icon": "chart", "label": "دقت ۹۵٪", "locked": True},
    ]


@bp.get("")
@auth_required
def get_profile():
    return jsonify(_payload(g.db, g.user))


@bp.patch("")
@auth_required
def update_profile():
    body = request.get_json(silent=True) or {}
    user = g.user
    if "display_name" in body:
        user.display_name = (body["display_name"] or "").strip() or None
    if "grade" in body:
        user.grade = (body["grade"] or "").strip() or None
    if "field" in body:
        user.field = (body["field"] or "").strip() or None
    if "daily_goal_minutes" in body:
        try:
            user.daily_goal_minutes = max(10, int(body["daily_goal_minutes"]))
        except (TypeError, ValueError):
            raise bad_request("هدف روزانه نامعتبر است.")
    if "reminders_on" in body:
        user.reminders_on = bool(body["reminders_on"])
    g.db.commit()
    return jsonify(_payload(g.db, user))
