#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Schema-level checks for the final exam bank tables."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401  users table for the attempt FK
from backend.app.models.final_exam import FinalExam, FinalExamAttempt, FinalExamQuestion
from backend.app.services.billing.features import (
    FEATURE_KEYS, FEATURE_LABELS_FA, FINAL_EXAM_OPEN)


def _session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_exam_defaults_and_questions_cascade_with_the_exam():
    db = _session()
    exam = FinalExam(subject="chemistry", title_fa="شیمی ۳", tracks=["riazi", "tajrobi"],
                     session_label="خرداد ۱۴۰۳", year=1403)
    exam.questions.append(FinalExamQuestion(position=1, label="1", body_md="x", max_score=1.75))
    db.add(exam)
    db.commit()

    assert exam.status == "draft"
    assert exam.is_free is False
    assert exam.grade == 12
    assert exam.total_score == 20.0
    assert exam.duration_minutes == 120
    assert exam.ingest_warnings == []
    q = exam.questions[0]
    assert q.review_status == "draft"
    assert q.figures == [] and q.textbook_refs == []
    assert q.official_answer_md == "" and q.explanation_md is None

    db.delete(exam)
    db.commit()
    assert db.query(FinalExamQuestion).count() == 0


def test_attempt_defaults():
    db = _session()
    attempt = FinalExamAttempt(user_id="u1", mode="exam", question_ids=["q1"])
    db.add(attempt)
    db.commit()
    assert attempt.revealed == [] and attempt.self_scores == {}
    assert attempt.total_score == 0.0
    assert attempt.started_at is not None
    assert attempt.finished_at is None and attempt.graded_at is None


def test_final_exam_feature_key_is_registered():
    assert FINAL_EXAM_OPEN == "final_exam.open"
    assert FINAL_EXAM_OPEN in FEATURE_KEYS
    assert FEATURE_LABELS_FA[FINAL_EXAM_OPEN] == "امتحان‌های نهایی"
