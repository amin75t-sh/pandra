#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DB access for the final exam bank. No rules here — FinalExamService owns them."""
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models.final_exam import (
    FinalExam, FinalExamAttempt, FinalExamFreePick, FinalExamQuestion,
    FinalExamQuestionReport)


class FinalExamRepository:
    def __init__(self, db: Session):
        self.db = db

    # ---- exams and questions ----------------------------------------------
    def published_exams(self) -> list[FinalExam]:
        return list(self.db.execute(
            select(FinalExam).where(FinalExam.status == "published")
            .order_by(FinalExam.year.desc(), FinalExam.session_label)).scalars())

    def get_exam(self, exam_id: str) -> Optional[FinalExam]:
        return self.db.get(FinalExam, exam_id)

    def questions_for_exam(self, exam_id: str) -> list[FinalExamQuestion]:
        return list(self.db.execute(
            select(FinalExamQuestion).where(FinalExamQuestion.exam_id == exam_id)
            .order_by(FinalExamQuestion.position)).scalars())

    def questions_by_ids(self, ids: Iterable[str]) -> dict[str, FinalExamQuestion]:
        ids = list(ids)
        if not ids:
            return {}
        rows = self.db.execute(
            select(FinalExamQuestion).where(FinalExamQuestion.id.in_(ids))).scalars()
        return {q.id: q for q in rows}

    def question_counts(self, exam_ids: list[str]) -> dict[str, int]:
        if not exam_ids:
            return {}
        rows = self.db.execute(
            select(FinalExamQuestion.exam_id, func.count())
            .where(FinalExamQuestion.exam_id.in_(exam_ids),
                   FinalExamQuestion.hidden_at.is_(None))
            .group_by(FinalExamQuestion.exam_id)).all()
        return {exam_id: n for exam_id, n in rows}

    def chapters_for_exams(self, exam_ids: list[str]) -> list[tuple[str, int]]:
        """(exam_id, chapter) per question that has a chapter."""
        if not exam_ids:
            return []
        return [tuple(r) for r in self.db.execute(
            select(FinalExamQuestion.exam_id, FinalExamQuestion.chapter)
            .where(FinalExamQuestion.exam_id.in_(exam_ids),
                   FinalExamQuestion.chapter.is_not(None),
                   FinalExamQuestion.hidden_at.is_(None))).all()]

    def chapter_questions(self, subject: str, chapter: int,
                          exam_ids: Optional[set[str]],
                          limit: Optional[int] = None,
                          grade: Optional[int] = None) -> list[FinalExamQuestion]:
        """Published questions of one chapter, newest exam first. `exam_ids`
        None means any published exam; an empty set means none.
        `limit` None means no limit. `grade` None means every grade — chapter 2
        of شیمی ۲ and of شیمی ۳ share a subject and a number."""
        if exam_ids is not None and not exam_ids:
            return []
        stmt = (select(FinalExamQuestion)
                .join(FinalExam, FinalExam.id == FinalExamQuestion.exam_id)
                .where(FinalExam.status == "published", FinalExam.subject == subject,
                       FinalExamQuestion.chapter == chapter,
                       FinalExamQuestion.hidden_at.is_(None))
                .order_by(FinalExam.year.desc(), FinalExam.session_label,
                          FinalExamQuestion.position))
        if exam_ids is not None:
            stmt = stmt.where(FinalExam.id.in_(exam_ids))
        if grade is not None:
            stmt = stmt.where(FinalExam.grade == grade)
        if limit is not None:
            stmt = stmt.limit(limit)
        return list(self.db.execute(stmt).scalars())

    # ---- attempts ----------------------------------------------------------
    def user_attempts(self, user_id: str) -> list[FinalExamAttempt]:
        return list(self.db.execute(
            select(FinalExamAttempt).where(FinalExamAttempt.user_id == user_id)
            .order_by(FinalExamAttempt.started_at.desc())).scalars())

    def has_exam_attempt(self, user_id: str, exam_id: str) -> bool:
        return self.db.execute(
            select(FinalExamAttempt.id).where(FinalExamAttempt.user_id == user_id,
                                              FinalExamAttempt.exam_id == exam_id)
            .limit(1)).first() is not None

    def user_saw_exam(self, user_id: str, exam_id: str) -> bool:
        """Whether any of the learner's attempts holds a question of this exam —
        the snapshot rule extended to figures."""
        if self.has_exam_attempt(user_id, exam_id):
            return True
        qids = {q.id for q in self.questions_for_exam(exam_id)}
        return any(qids & set(a.question_ids or [])
                   for a in self.user_attempts(user_id) if a.mode == "chapter")

    def get_attempt(self, attempt_id: str, user_id: str) -> Optional[FinalExamAttempt]:
        row = self.db.get(FinalExamAttempt, attempt_id)
        return row if row is not None and row.user_id == user_id else None

    def add(self, obj):
        self.db.add(obj)
        self.db.commit()
        self.db.refresh(obj)
        return obj

    # ---- reports ------------------------------------------------------------
    def add_report(self, question_id: str, user_id: str, reason: str, note: str) -> bool:
        """False when this user already has an open report on this question.
        A report staff already resolved is reopened, so the learner can flag a
        question that broke again."""
        self.db.add(FinalExamQuestionReport(question_id=question_id, user_id=user_id,
                                            reason=reason, note=note))
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            row = self.db.execute(
                select(FinalExamQuestionReport).where(
                    FinalExamQuestionReport.question_id == question_id,
                    FinalExamQuestionReport.user_id == user_id)).scalar_one_or_none()
            if row is None or row.resolved_at is None:
                return False
            row.resolved_at = None
            row.reason = reason
            row.note = note
            row.created_at = datetime.now(timezone.utc).replace(tzinfo=None)
            self.db.commit()
        return True

    def unresolved_report_count(self, question_id: str) -> int:
        return self.db.execute(
            select(func.count()).select_from(FinalExamQuestionReport)
            .where(FinalExamQuestionReport.question_id == question_id,
                   FinalExamQuestionReport.resolved_at.is_(None))).scalar_one()

    def save(self, obj):
        self.db.commit()
        self.db.refresh(obj)
        return obj

    def delete(self, obj) -> None:
        self.db.delete(obj)
        self.db.commit()

    # ---- free picks ----------------------------------------------------------
    def free_picks(self, user_id: str) -> dict[str, str]:
        rows = self.db.execute(
            select(FinalExamFreePick.subject, FinalExamFreePick.exam_id)
            .where(FinalExamFreePick.user_id == user_id)).all()
        return {subject: exam_id for subject, exam_id in rows}

    def add_free_pick(self, user_id: str, subject: str, exam_id: str) -> bool:
        """False when another request already took this subject's pick."""
        self.db.add(FinalExamFreePick(user_id=user_id, subject=subject, exam_id=exam_id))
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return False
        return True

    def move_free_pick(self, user_id: str, subject: str, exam_id: str) -> None:
        """Re-point an existing pick (its exam was archived) at another exam."""
        row = self.db.execute(
            select(FinalExamFreePick).where(FinalExamFreePick.user_id == user_id,
                                            FinalExamFreePick.subject == subject)).scalar_one_or_none()
        if row is not None:
            row.exam_id = exam_id
            self.db.commit()
