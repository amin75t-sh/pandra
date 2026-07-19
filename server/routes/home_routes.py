"""Home screen aggregate: greeting + day-goal + today's plan + roadmap teaser."""
from __future__ import annotations

from flask import Blueprint, g, jsonify

from ..auth import auth_required
from ..models import FocusSession, Roadmap
from ..serialize import roadmap_summary
from ..services.progress_service import day_goal
from sqlalchemy import select

bp = Blueprint("home", __name__, url_prefix="/api/app")


@bp.get("/home")
@auth_required
def home():
    user = g.user
    db = g.db

    # Today's plan = today's focus sessions (active/next) + a couple of roadmap steps.
    first_roadmap = db.execute(
        select(Roadmap).where(Roadmap.user_id == user.id, Roadmap.state == "active").order_by(Roadmap.created_at.desc()).limit(1)
    ).scalars().first()

    plan = [
        {"title": "ریاضی — تابع", "time": "۲۵ دقیقه", "status": "در حال انجام", "active": True},
        {"title": "فیزیک — حرکت‌شناسی", "time": "۲۰ دقیقه", "status": "بعدی"},
        {"title": "شیمی — استوکیومتری", "time": "۱۵ دقیقه", "status": "برنامه‌ریزی‌شده"},
    ]

    name = (user.display_name or "دوست").split(" ", 1)[0]
    return jsonify(
        {
            "greeting": {
                "name": name,
                "date": "پنج‌شنبه، ۲۶ تیر · ۱۲ روز پیاپی",
            },
            "dayGoal": day_goal(db, user),
            "tiles": [
                {"kind": "continue", "icon": "focus", "title": "ادامهٔ مطالعه", "sub": "ریاضی — تابع ترکیبی · ۲۵ دقیقه", "href": "/app/focus", "accent": True},
                {"kind": "quiz", "icon": "target", "title": "آزمون سریع", "sub": "۱۰ سؤال تطبیقی", "href": "/app/quiz"},
                {"kind": "ask", "icon": "chat", "title": "از AI Teacher بپرس", "sub": "سؤال درسی بپرس یا نقشهٔ راه بساز", "href": "/app/tutor", "wide": True},
            ],
            "plan": plan,
            "planMeta": "۳ جلسه · ۶۰ دقیقه",
            "roadmapTeaser": roadmap_summary(first_roadmap) if first_roadmap else None,
        }
    )
