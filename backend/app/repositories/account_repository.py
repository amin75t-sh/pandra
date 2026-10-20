#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage layer for settings, focus sessions, quiz results and notifications.

Pure persistence — every query is scoped by `user_id` so one learner can never
read or mutate another's rows. The service owns all the rules.
"""
from datetime import datetime
from typing import Optional, List

from sqlalchemy import select, func, delete
from sqlalchemy.orm import Session

from backend.app.models.account import UserSettings, FocusSession, QuizResult, FOCUS_TERMINAL_STATUSES
from backend.app.models.notification import Notification
from backend.app.models.progress import UserBadge, XpEvent, QuizAnswerAttempt


class AccountRepository:
    def __init__(self, db: Session):
        self.db = db

    def commit(self) -> None:
        self.db.commit()

    # ---- settings -----------------------------------------------------------
    def get_or_create_settings(self, user_id: str) -> UserSettings:
        row = self.db.execute(
            select(UserSettings).where(UserSettings.user_id == user_id)
        ).scalar_one_or_none()
        if row is None:
            row = UserSettings(user_id=user_id)
            self.db.add(row)
            self.db.flush()
        return row

    # ---- focus sessions -----------------------------------------------------
    def add_focus_session(self, session: FocusSession) -> FocusSession:
        self.db.add(session)
        self.db.flush()
        return session

    def get_focus_session(self, user_id: str, session_id: str) -> Optional[FocusSession]:
        return self.db.execute(
            select(FocusSession).where(
                FocusSession.id == session_id,
                FocusSession.user_id == user_id)
        ).scalar_one_or_none()

    def open_focus_sessions(self, user_id: str) -> List[FocusSession]:
        """Every non-terminal session (running or paused) of the user."""
        return list(self.db.execute(
            select(FocusSession).where(
                FocusSession.user_id == user_id,
                FocusSession.status.not_in(FOCUS_TERMINAL_STATUSES))
        ).scalars().all())

    def list_focus_sessions(self, user_id: str, limit: int = 20) -> List[FocusSession]:
        return list(self.db.execute(
            select(FocusSession).where(FocusSession.user_id == user_id)
            .order_by(FocusSession.started_at.desc()).limit(limit)
        ).scalars().all())

    def sum_focus_seconds(self, user_id: str, start: Optional[datetime] = None,
                          end: Optional[datetime] = None) -> int:
        """Elapsed seconds across COMPLETED sessions, optionally within a window.

        Only completed runs count: an abandoned session shouldn't inflate the
        learner's focus-hours stat.
        """
        stmt = select(func.coalesce(func.sum(FocusSession.elapsed_seconds), 0)).where(
            FocusSession.user_id == user_id, FocusSession.status == "completed")
        if start is not None:
            stmt = stmt.where(FocusSession.started_at >= start)
        if end is not None:
            stmt = stmt.where(FocusSession.started_at < end)
        return int(self.db.execute(stmt).scalar_one() or 0)

    def count_completed_focus_sessions(self, user_id: str) -> int:
        return int(self.db.execute(
            select(func.count(FocusSession.id)).where(
                FocusSession.user_id == user_id,
                FocusSession.status == "completed")
        ).scalar_one() or 0)

    # ---- quiz results -------------------------------------------------------
    def add_quiz_result(self, result: QuizResult) -> QuizResult:
        self.db.add(result)
        self.db.flush()
        return result

    def list_quiz_results(self, user_id: str, limit: int = 20) -> List[QuizResult]:
        return list(self.db.execute(
            select(QuizResult).where(QuizResult.user_id == user_id)
            .order_by(QuizResult.created_at.desc()).limit(limit)
        ).scalars().all())

    def quiz_totals(self, user_id: str) -> tuple[int, int]:
        """(correct, total) summed across every recorded run — the accuracy stat."""
        row = self.db.execute(
            select(func.coalesce(func.sum(QuizResult.correct_count), 0),
                   func.coalesce(func.sum(QuizResult.total_questions), 0))
            .where(QuizResult.user_id == user_id)
        ).one()
        return int(row[0] or 0), int(row[1] or 0)

    # ---- notifications ------------------------------------------------------
    def list_notifications(self, user_id: str, limit: int = 30) -> List[Notification]:
        return list(self.db.execute(
            select(Notification).where(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc()).limit(limit)
        ).scalars().all())

    def get_notification(self, user_id: str, notification_id: str) -> Optional[Notification]:
        return self.db.execute(
            select(Notification).where(
                Notification.id == notification_id,
                Notification.user_id == user_id)
        ).scalar_one_or_none()

    def count_unread_notifications(self, user_id: str) -> int:
        return int(self.db.execute(
            select(func.count(Notification.id)).where(
                Notification.user_id == user_id,
                Notification.read.is_(False))
        ).scalar_one() or 0)

    def mark_all_notifications_read(self, user_id: str) -> int:
        rows = self.db.execute(
            select(Notification).where(
                Notification.user_id == user_id,
                Notification.read.is_(False))
        ).scalars().all()
        for row in rows:
            row.read = True
        return len(rows)

    def delete_notification(self, user_id: str, notification_id: str) -> bool:
        result = self.db.execute(
            delete(Notification).where(
                Notification.id == notification_id,
                Notification.user_id == user_id))
        return bool(result.rowcount)

    # ---- achievement inputs -------------------------------------------------
    def count_events_of_type(self, user_id: str, event_type: str) -> int:
        return int(self.db.execute(
            select(func.count(XpEvent.id)).where(
                XpEvent.user_id == user_id,
                XpEvent.event_type == event_type)
        ).scalar_one() or 0)

    def count_correct_answers(self, user_id: str) -> int:
        return int(self.db.execute(
            select(func.count(QuizAnswerAttempt.id)).where(
                QuizAnswerAttempt.user_id == user_id,
                QuizAnswerAttempt.is_correct.is_(True))
        ).scalar_one() or 0)

    # ---- badges -------------------------------------------------------------
    def list_badges(self, user_id: str) -> List[UserBadge]:
        return list(self.db.execute(
            select(UserBadge).where(UserBadge.user_id == user_id)
        ).scalars().all())
