#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Business rules for the profile surfaces.

Everything the frontend used to hardcode in `mockData.ts` is derived here from
real rows: the three profile stat cells, the achievement catalogue, the focus
timer's state machine, and the quiz-accuracy roll-up. XP for a completed focus
session is granted through ProgressService so the daily cap, streak and
idempotency rules stay in exactly one place.
"""
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List
from zoneinfo import ZoneInfo

from backend.app.config import settings
from backend.app.errors import not_found, bad_request
from backend.app.models.account import (
    FocusSession, QuizResult, FOCUS_TERMINAL_STATUSES)
from backend.app.repositories.account_repository import AccountRepository
from backend.app.services.progress_service import ProgressService
from backend.app import xp_config

log = logging.getLogger("account")

# Matches the frontend catalogue's `DEFAULT_AVATAR_ID` — the free first entry.
DEFAULT_AVATAR_ID = "pansa-default"


# Focus XP is only paid for a real session: at least 10 planned minutes, and
# the server's own clock must show (almost) that much time has passed.
FOCUS_XP_MIN_PLANNED_SECONDS = 600
FOCUS_XP_GRACE_SECONDS = 30


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_naive(dt: datetime) -> datetime:
    # started_at round-trips naive-UTC through SQLite.
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


class AccountService:
    def __init__(self, repo: AccountRepository, progress: ProgressService):
        self.repo = repo
        self.progress = progress
        self.tz = ZoneInfo(settings.XP_TIMEZONE)

    # ---- settings -----------------------------------------------------------
    def get_settings(self, user_id: str) -> Dict[str, Any]:
        row = self.repo.get_or_create_settings(user_id)
        self.repo.commit()
        return self._settings_payload(row)

    def update_settings(self, user_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        row = self.repo.get_or_create_settings(user_id)
        mapping = {
            "dailyGoalMinutes": "daily_goal_minutes",
            "smartReminders": "smart_reminders",
            "language": "language",
            "shareProgress": "share_progress",
            "avatarId": "avatar_id",
        }
        for key, column in mapping.items():
            value = patch.get(key)
            if value is not None:
                setattr(row, column, value)
        self.repo.commit()
        return self._settings_payload(row)

    def _settings_payload(self, row) -> Dict[str, Any]:
        return {
            "dailyGoalMinutes": row.daily_goal_minutes,
            "smartReminders": row.smart_reminders,
            "language": row.language,
            "shareProgress": row.share_progress,
            "avatarId": row.avatar_id or DEFAULT_AVATAR_ID,
        }

    # ---- focus sessions -----------------------------------------------------
    def start_focus_session(self, user_id: str, *, topic: str, goal: Optional[str],
                            planned_seconds: int) -> Dict[str, Any]:
        # One open (running or paused) session per user: a new start (e.g.
        # after the app was killed) retires the old ones, with no XP.
        now = _now()
        for old in self.repo.open_focus_sessions(user_id):
            old.status = "abandoned"
            old.ended_at = now
        row = self.repo.add_focus_session(FocusSession(
            user_id=user_id, topic=topic, goal=goal,
            planned_seconds=planned_seconds, status="running"))
        self.repo.commit()
        return self._focus_payload(row)

    def update_focus_session(self, user_id: str, session_id: str, *,
                             status: Optional[str],
                             elapsed_seconds: Optional[int]) -> Dict[str, Any]:
        row = self.repo.get_focus_session(user_id, session_id)
        if row is None:
            raise not_found("FOCUS_SESSION_NOT_FOUND", "جلسهٔ تمرکز پیدا نشد.")
        # A finished session is immutable: without this, replaying "completed"
        # would keep re-ending an already-ended run and re-reporting its award.
        if row.status in FOCUS_TERMINAL_STATUSES:
            raise bad_request("این جلسهٔ تمرکز قبلاً پایان یافته است.",
                              {"code": "FOCUS_SESSION_FINISHED", "status": row.status})

        if elapsed_seconds is not None:
            # Clamp: the elapsed time is client-reported and feeds a visible stat.
            row.elapsed_seconds = min(elapsed_seconds, row.planned_seconds)

        awards: List[Dict[str, Any]] = []
        if status is not None and status != row.status:
            row.status = status
            if status in FOCUS_TERMINAL_STATUSES:
                row.ended_at = _now()
            if status == "completed":
                reason = None
                if row.planned_seconds < FOCUS_XP_MIN_PLANNED_SECONDS:
                    reason = "short"
                elif (_as_naive(_now()) - _as_naive(row.started_at)).total_seconds() \
                        < row.planned_seconds - FOCUS_XP_GRACE_SECONDS:
                    reason = "early"
                if reason:
                    log.info("focus_completed_no_xp user=%s session=%s reason=%s",
                             user_id, row.id, reason)
                else:
                    # Keyed on the session id, so a retried request never pays twice.
                    awards.append(self.progress.award(
                        user_id, event_type="focus_session_completed",
                        idempotency_key=f"focus:{row.id}:completed",
                        source_entity_type="focus_session", source_entity_id=row.id,
                        metadata={"plannedSeconds": row.planned_seconds,
                                  "elapsedSeconds": row.elapsed_seconds}))

        self.repo.commit()
        return self._focus_payload(row, awards=awards)

    def list_focus_sessions(self, user_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        return [self._focus_payload(r) for r in self.repo.list_focus_sessions(user_id, limit)]

    def focus_summary(self, user_id: str) -> Dict[str, Any]:
        start, end = self._local_day_bounds_utc(_now())
        return {
            "totalSeconds": self.repo.sum_focus_seconds(user_id),
            "todaySeconds": self.repo.sum_focus_seconds(user_id, start, end),
            "completedSessions": self.repo.count_completed_focus_sessions(user_id),
        }

    def _local_day_bounds_utc(self, now_utc: datetime):
        """[start, end) of the learner's local day as naive UTC — same convention
        the XP daily cap uses, so "today" means the same thing on both screens."""
        local_midnight = datetime.combine(
            now_utc.astimezone(self.tz).date(), datetime.min.time(), tzinfo=self.tz)
        start = local_midnight.astimezone(timezone.utc).replace(tzinfo=None)
        end = (local_midnight + timedelta(days=1)).astimezone(timezone.utc).replace(tzinfo=None)
        return start, end

    def _focus_payload(self, row, awards: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        return {
            "id": row.id,
            "topic": row.topic,
            "goal": row.goal,
            "plannedSeconds": row.planned_seconds,
            "elapsedSeconds": row.elapsed_seconds,
            "status": row.status,
            "startedAt": row.started_at,
            "endedAt": row.ended_at,
            "awards": awards or [],
        }

    # ---- quiz results -------------------------------------------------------
    def record_quiz_result(self, user_id: str, req: Dict[str, Any]) -> Dict[str, Any]:
        total = req["totalQuestions"]
        correct = req["correctCount"]
        if correct > total:
            raise bad_request("تعداد پاسخ‌های درست از تعداد سؤال‌ها بیشتر است.",
                              {"code": "INVALID_QUIZ_RESULT"})
        row = self.repo.add_quiz_result(QuizResult(
            user_id=user_id,
            roadmap_id=req.get("roadmapId"), node_id=req.get("nodeId"),
            subject=req.get("subject"),
            total_questions=total, correct_count=correct,
            score=round(correct * 100 / total),   # derived, never client-supplied
            duration_seconds=req.get("durationSeconds"),
            strengths=req.get("strengths") or [],
            weaknesses=req.get("weaknesses") or [],
            recommendation=req.get("recommendation")))
        self.repo.commit()
        return self._quiz_payload(row)

    def list_quiz_results(self, user_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        return [self._quiz_payload(r) for r in self.repo.list_quiz_results(user_id, limit)]

    def _quiz_payload(self, row) -> Dict[str, Any]:
        return {
            "id": row.id,
            "roadmapId": row.roadmap_id,
            "nodeId": row.node_id,
            "subject": row.subject,
            "totalQuestions": row.total_questions,
            "correctCount": row.correct_count,
            "score": row.score,
            "durationSeconds": row.duration_seconds,
            "strengths": row.strengths or [],
            "weaknesses": row.weaknesses or [],
            "recommendation": row.recommendation,
            "createdAt": row.created_at,
        }

    # ---- notifications ------------------------------------------------------
    def list_notifications(self, user_id: str, limit: int = 30) -> Dict[str, Any]:
        rows = self.repo.list_notifications(user_id, limit)
        return {
            "notifications": [self._notification_payload(r) for r in rows],
            "unreadCount": self.repo.count_unread_notifications(user_id),
        }

    def mark_notification_read(self, user_id: str, notification_id: str) -> Dict[str, Any]:
        row = self.repo.get_notification(user_id, notification_id)
        if row is None:
            raise not_found("NOTIFICATION_NOT_FOUND", "این اعلان پیدا نشد.")
        row.read = True
        self.repo.commit()
        return self._notification_payload(row)

    def mark_all_notifications_read(self, user_id: str) -> Dict[str, Any]:
        self.repo.mark_all_notifications_read(user_id)
        self.repo.commit()
        return self.list_notifications(user_id)

    def delete_notification(self, user_id: str, notification_id: str) -> None:
        if not self.repo.delete_notification(user_id, notification_id):
            raise not_found("NOTIFICATION_NOT_FOUND", "این اعلان پیدا نشد.")
        self.repo.commit()

    def _notification_payload(self, row) -> Dict[str, Any]:
        payload = row.payload or {}
        return {
            "id": row.id,
            "type": row.type,
            "title": row.title,
            # The model stores only a title; the human-readable body rides in the
            # JSON payload, so surface it as a first-class field for the client.
            "body": payload.get("body"),
            "payload": payload or None,
            "read": row.read,
            "createdAt": row.created_at,
        }

    # ---- achievements + profile --------------------------------------------
    def _achievement_stats(self, user_id: str) -> Dict[str, Any]:
        prog = self.progress.repo.get_or_create_progress(user_id)
        correct, total = self.repo.quiz_totals(user_id)
        return {
            "total_xp": prog.total_xp,
            "longest_streak_days": prog.longest_streak_days,
            "lessons_completed": self.repo.count_events_of_type(user_id, "lesson_completed"),
            "correct_answers": self.repo.count_correct_answers(user_id),
            "quiz_accuracy": round(correct * 100 / total) if total else 0,
            "quiz_questions": total,
            "focus_sessions": self.repo.count_completed_focus_sessions(user_id),
        }

    def list_achievements(self, user_id: str) -> Dict[str, Any]:
        stats = self._achievement_stats(user_id)
        # Derived unlocks, unioned with any explicitly granted rows — so a badge
        # awarded out-of-band stays earned even if the live stat later dips.
        earned = xp_config.evaluate_badges(stats)
        granted = {b.badge_code: b.earned_at for b in self.repo.list_badges(user_id)}
        earned |= set(granted)

        items = [{
            "code": b["code"],
            "label": b["label"],
            "icon": b["icon"],
            "earned": b["code"] in earned,
            "earnedAt": granted.get(b["code"]),
        } for b in xp_config.BADGE_CATALOGUE]
        return {
            "achievements": items,
            "earnedCount": sum(1 for i in items if i["earned"]),
            "totalCount": len(items),
        }

    def get_profile(self, user) -> Dict[str, Any]:
        prog = self.progress.get_progress(user.id)
        stats = self._achievement_stats(user.id)
        focus = self.focus_summary(user.id)
        achievements = self.list_achievements(user.id)
        avatar_row = self.repo.get_or_create_settings(user.id)
        self.repo.commit()

        focus_hours = focus["totalSeconds"] // 3600
        stat_cells = [
            {"icon": "flame", "value": str(prog["currentStreakDays"]), "label": "روز پیاپی"},
            {"icon": "focus", "value": str(focus_hours), "label": "ساعت تمرکز"},
            {"icon": "target", "value": f"{stats['quiz_accuracy']}٪", "label": "دقت آزمون"},
        ]

        return {
            "userId": user.id,
            "displayName": user.display_name,
            "grade": user.grade,
            "field": user.field,
            "avatarId": avatar_row.avatar_id or DEFAULT_AVATAR_ID,
            "totalXp": prog["totalXp"],
            "currentLevel": prog["currentLevel"],
            "levelTitle": prog["levelTitle"],
            "levelMinXp": prog["levelMinXp"],
            "nextLevelMinXp": prog["nextLevelMinXp"],
            "xpToNextLevel": prog["xpToNextLevel"],
            "currentStreakDays": prog["currentStreakDays"],
            "longestStreakDays": prog["longestStreakDays"],
            "stats": stat_cells,
            "achievements": achievements["achievements"],
            "earnedAchievementCount": achievements["earnedCount"],
            "totalAchievementCount": achievements["totalCount"],
            "activities": self._recent_activities(user.id),
        }

    # Maps an XP event type onto the icon + Persian label the activity feed shows.
    _ACTIVITY_LABELS = {
        "focus_session_completed": ("focus", "جلسه تمرکز کامل"),
        "lesson_completed": ("book", "مطالعه درس"),
        "exercise_correct_easy": ("correct", "پاسخ صحیح در آزمون"),
        "exercise_correct_medium": ("correct", "پاسخ صحیح در آزمون"),
        "exercise_correct_hard": ("correct", "پاسخ صحیح در آزمون"),
        "mistake_corrected": ("correct", "اصلاح پاسخ اشتباه"),
        "daily_challenge_completed": ("target", "چالش روزانه"),
        "daily_streak_bonus": ("flame", "پاداش روند پیوسته"),
    }

    def _recent_activities(self, user_id: str, limit: int = 6) -> List[Dict[str, Any]]:
        events = self.progress.repo.list_events(user_id, limit=limit)
        out = []
        for e in events:
            icon, title = self._ACTIVITY_LABELS.get(e.event_type, ("correct", e.event_type))
            out.append({"icon": icon, "title": title,
                        "createdAt": e.created_at, "xp": e.awarded_xp})
        return out
