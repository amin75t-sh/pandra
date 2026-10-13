#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage layer for the Level & XP system. Pure persistence; the service owns the
awarding algorithm. Constructed per-request with a Session, like the other repos."""
from datetime import datetime
from typing import Optional, List, Tuple
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from backend.app.models.progress import (
    UserProgress, XpEvent, UserBadge, QuizAnswerAttempt)


class ProgressRepository:
    def __init__(self, db: Session):
        self.db = db

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()

    # ---- progress row -------------------------------------------------------
    def get_progress(self, user_id: str, *, for_update: bool = False) -> Optional[UserProgress]:
        stmt = select(UserProgress).where(UserProgress.user_id == user_id)
        if for_update:
            # Serialises concurrent awards on Postgres so two requests can't both
            # read the same daily total and each grant up to the cap. No-op on
            # SQLite, which already serialises writers at the database level.
            stmt = stmt.with_for_update()
        return self.db.execute(stmt).scalar_one_or_none()

    def get_or_create_progress(self, user_id: str, *, for_update: bool = False) -> UserProgress:
        prog = self.get_progress(user_id, for_update=for_update)
        if prog is None:
            prog = UserProgress(user_id=user_id)
            self.db.add(prog)
            self.db.flush()
            if for_update:
                prog = self.get_progress(user_id, for_update=True)
        return prog

    # ---- idempotency + ledger ----------------------------------------------
    def get_event_by_idempotency(self, user_id: str, idempotency_key: str) -> Optional[XpEvent]:
        return self.db.execute(
            select(XpEvent).where(
                XpEvent.user_id == user_id,
                XpEvent.idempotency_key == idempotency_key)
        ).scalar_one_or_none()

    def completed_node_ids(self, user_id: str, node_ids: List[str]) -> set:
        """Which of these roadmap nodes the user has marked complete. Read off
        the `lesson_completed` ledger rows, which are written even when the
        daily XP cap leaves the award at zero."""
        if not node_ids:
            return set()
        rows = self.db.execute(
            select(XpEvent.source_entity_id).where(
                XpEvent.user_id == user_id,
                XpEvent.event_type == "lesson_completed",
                XpEvent.source_entity_type == "roadmap_node",
                XpEvent.source_entity_id.in_(node_ids))).scalars()
        return set(rows)

    def add_event(self, event: XpEvent) -> XpEvent:
        self.db.add(event)
        self.db.flush()   # assign id
        return event

    def sum_awarded_between(self, user_id: str, start: datetime, end: datetime) -> int:
        """Total XP awarded to a learner in [start, end) — the local calendar day
        window the service computes for the daily cap."""
        total = self.db.execute(
            select(func.coalesce(func.sum(XpEvent.awarded_xp), 0)).where(
                XpEvent.user_id == user_id,
                XpEvent.created_at >= start,
                XpEvent.created_at < end)
        ).scalar_one()
        return int(total or 0)

    def list_events(self, user_id: str, limit: int = 20) -> List[XpEvent]:
        return list(self.db.execute(
            select(XpEvent).where(XpEvent.user_id == user_id)
            .order_by(XpEvent.created_at.desc()).limit(limit)
        ).scalars().all())

    # ---- quiz answer attempts ----------------------------------------------
    def has_prior_incorrect_attempt(self, user_id: str, node_id: str,
                                    question_index: int) -> bool:
        row = self.db.execute(
            select(QuizAnswerAttempt.id).where(
                QuizAnswerAttempt.user_id == user_id,
                QuizAnswerAttempt.roadmap_node_id == node_id,
                QuizAnswerAttempt.question_index == question_index,
                QuizAnswerAttempt.is_correct.is_(False)).limit(1)
        ).first()
        return row is not None

    def add_quiz_attempt(self, *, user_id: str, node_id: str, question_index: int,
                         selected_index: int, is_correct: bool) -> QuizAnswerAttempt:
        att = QuizAnswerAttempt(
            user_id=user_id, roadmap_node_id=node_id, question_index=question_index,
            selected_index=selected_index, is_correct=is_correct)
        self.db.add(att)
        self.db.flush()
        return att

    # ---- daily challenge selection helpers -----------------------------------
    def recent_completed_lesson_node_ids(self, user_id: str, limit: int) -> List[str]:
        """Distinct roadmap node ids from this learner's most recent
        `lesson_completed` events, most recent first. Scans a generous window of
        raw events (not just `limit`) so dedup doesn't starve the result."""
        stmt = (select(XpEvent.source_entity_id)
                .where(XpEvent.user_id == user_id,
                       XpEvent.event_type == "lesson_completed")
                .order_by(XpEvent.created_at.desc())
                .limit(200))
        seen: List[str] = []
        for (node_id,) in self.db.execute(stmt):
            if node_id and node_id not in seen:
                seen.append(node_id)
            if len(seen) >= limit:
                break
        return seen

    def find_uncorrected_mistake(self, user_id: str) -> Optional[Tuple[str, int]]:
        """The most recent (node_id, question_index) whose LATEST attempt is
        still wrong — i.e. a mistake the learner hasn't corrected since. Returns
        None once every attempted question's latest attempt is correct."""
        stmt = (select(QuizAnswerAttempt)
                .where(QuizAnswerAttempt.user_id == user_id)
                .order_by(QuizAnswerAttempt.created_at.desc())
                .limit(200))
        seen = set()
        for att in self.db.execute(stmt).scalars():
            key = (att.roadmap_node_id, att.question_index)
            if key in seen:
                continue
            seen.add(key)
            if not att.is_correct:
                return key
        return None

    # ---- badges (optional) --------------------------------------------------
    def list_badges(self, user_id: str) -> List[UserBadge]:
        return list(self.db.execute(
            select(UserBadge).where(UserBadge.user_id == user_id)
        ).scalars().all())
