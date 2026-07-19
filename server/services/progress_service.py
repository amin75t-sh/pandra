"""Derives the player-progression numbers the Home/Profile screens show.

Everything here is computed from the real ledger tables (``focus_sessions``,
``quiz_questions``, ``xp_log``), so the displayed streak/level/day-goal are
internally consistent and update as the user acts — never hardcoded.

XP→level uses a rising threshold curve: level N requires ``50 * N * (N-1) / 2``
cumulative XP (so L2=50, L3=150, L4=300, L5=500, …).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import FocusSession, QuizQuestion, User, XpLog


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _xp_for_level(level: int) -> int:
    """Cumulative XP required to *reach* a given level (level >= 1)."""
    if level <= 1:
        return 0
    return 50 * level * (level - 1) // 2


def level_from_xp(total_xp: int) -> tuple[int, int, int, float]:
    """Return (level, currentLevelXp, nextLevelXpTarget, progressPct).

    ``currentLevelXp`` is XP earned *within* the current level; ``progressPct``
    is the 0–100 fraction toward the next level.
    """
    level = 1
    while _xp_for_level(level + 1) <= total_xp:
        level += 1
    base = _xp_for_level(level)
    next_target = _xp_for_level(level + 1)
    span = next_target - base
    within = total_xp - base
    pct = round(100 * within / span) if span > 0 else 100
    return level, within, span, pct


def total_xp(db: Session, user_id: str) -> int:
    total = db.execute(select(func.coalesce(func.sum(XpLog.amount), 0)).where(XpLog.user_id == user_id)).scalar_one()
    return int(total)


def _days_with_activity(db: Session, user_id: str) -> set[date]:
    """Set of UTC dates on which the user earned XP (study days). Both focus
    and quiz activity flow through the XP ledger, so xp_log is the single source."""
    days: set[date] = set()
    for (created,) in db.execute(select(XpLog.created_at).where(XpLog.user_id == user_id)).all():
        if created:
            days.add(created.date())
    return days


def current_streak(db: Session, user_id: str) -> int:
    """Consecutive-day streak ending today (or yesterday). Count includes today
    if any XP was earned today."""
    days = _days_with_activity(db, user_id)
    if not days:
        return 0
    today = _utcnow().date()
    # If nothing today, count from yesterday so the streak doesn't show 0 mid-day.
    cursor = today if today in days else today - timedelta(days=1)
    streak = 0
    while cursor in days:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def minutes_today(db: Session, user_id: str) -> int:
    """Total focused minutes completed today (UTC)."""
    start = datetime.combine(_utcnow().date(), datetime.min.time())
    total = db.execute(
        select(func.coalesce(func.sum(FocusSession.actual_minutes), 0)).where(
            FocusSession.user_id == user_id,
            FocusSession.completed_at.is_not(None),
            FocusSession.completed_at >= start,
        )
    ).scalar_one()
    return int(total)


def day_goal(db: Session, user: User) -> dict:
    """Home daily-goal block: minutes done vs target + XP/streak/level chips."""
    done = minutes_today(db, user.id)
    target = user.daily_goal_minutes or 60
    total = total_xp(db, user.id)
    level, _within, _span, _pct = level_from_xp(total)
    remaining = max(0, target - done)
    return {
        "minutesDone": done,
        "minutesTarget": target,
        "title": "هدف امروز",
        "subtitle": f"{remaining} دقیقه دیگر تا حفظ روند پیوسته" if remaining else "هدف امروز را کامل کردی!",
        "xp": total,
        "streak": current_streak(db, user.id),
        "level": level,
    }


def profile_stats(db: Session, user: User) -> list[dict]:
    """The three profile stat cells: streak, focused hours, quiz accuracy."""
    # Quiz accuracy over answered questions.
    answered = db.execute(
        select(QuizQuestion).where(QuizQuestion.user_id == user.id, QuizQuestion.answered_at.is_not(None))
    ).scalars().all()
    correct = sum(1 for q in answered if q.answered_correctly)
    acc = round(100 * correct / len(answered)) if answered else 0
    total_minutes = db.execute(
        select(func.coalesce(func.sum(FocusSession.actual_minutes), 0)).where(FocusSession.user_id == user.id)
    ).scalar_one()
    return [
        {"icon": "flame", "value": str(current_streak(db, user.id)), "label": "روز پیاپی"},
        {"icon": "focus", "value": str(round(int(total_minutes) / 60)), "label": "ساعت تمرکز"},
        {"icon": "target", "value": f"{acc}٪", "label": "دقت آزمون"},
    ]


def award_xp(db: Session, user_id: str, amount: int, reason: str) -> None:
    """Append to the XP ledger. Caller commits."""
    db.add(XpLog(user_id=user_id, amount=amount, reason=reason))
