# backend/app/services/final_exam_publish.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What it takes for an exam to reach learners, and what can never be undone.

Publishing is the one gate between AI-extracted text and a student, so it
refuses anything not fully reviewed. Deleting is allowed only for drafts: a
published or archived exam has attempts pointing at it, and those are a
learner's record. Archiving is the reversible form of "take it down".
"""
import json

from sqlalchemy.orm import Session

from backend.app.models.final_exam import FinalExam


class PublishError(ValueError):
    """A Persian, staff-facing reason the action was refused."""


def exam_key(exam: FinalExam) -> tuple:
    return (exam.subject, exam.grade, exam.session_label, tuple(sorted(exam.tracks or [])))


def publish_exam(db: Session, exam: FinalExam) -> None:
    if exam.status != "draft":
        raise PublishError("فقط امتحانِ پیش‌نویس منتشر می‌شود.")
    questions = list(exam.questions)
    if not questions:
        raise PublishError("این امتحان هیچ سؤالی ندارد.")
    pending = [q.label for q in questions if q.review_status != "approved"]
    if pending:
        raise PublishError("این سؤال‌ها هنوز تأیید نشده‌اند: " + "، ".join(pending))
    unanswered = [q.label for q in questions if not (q.official_answer_md or "").strip()]
    if unanswered:
        raise PublishError("این سؤال‌ها پاسخ رسمی ندارند: " + "، ".join(unanswered))
    total = sum(q.max_score for q in questions)
    if abs(total - exam.total_score) > 1e-6:
        raise PublishError(f"جمع بارم سؤال‌ها ({total:g}) با نمرهٔ کل امتحان "
                           f"({exam.total_score:g}) برابر نیست.")
    clash = db.query(FinalExam).filter(
        FinalExam.id != exam.id, FinalExam.status == "published",
        FinalExam.subject == exam.subject, FinalExam.session_label == exam.session_label).all()
    if any(exam_key(other) == exam_key(exam) for other in clash):
        raise PublishError("نسخهٔ منتشرشدهٔ دیگری از همین امتحان هست؛ اول آن را بایگانی کن.")
    exam.status = "published"
    db.commit()


def archive_exam(db: Session, exam: FinalExam) -> None:
    if exam.status != "published":
        raise PublishError("فقط امتحانِ منتشرشده بایگانی می‌شود.")
    exam.status = "archived"
    db.commit()


def ensure_deletable(exams) -> None:
    if any(e.status != "draft" for e in exams):
        raise PublishError("امتحانِ منتشرشده یا بایگانی‌شده حذف نمی‌شود؛ "
                           "کارنامهٔ دانش‌آموزها به آن وصل است. بایگانی‌اش کن.")


_FROZEN_MSG = "پس از انتشار قابل تغییر نیست؛ بایگانی کن و دوباره وارد کن."
_FROZEN_EXAM_FIELDS = ("subject", "grade", "tracks", "session_label", "total_score")


def _norm(field: str, value):
    if field == "tracks":
        if isinstance(value, str):
            try:
                value = json.loads(value or "[]")
            except ValueError:
                return value
        return sorted(value or [])
    if field in ("total_score", "max_score"):
        try:
            return float(value)
        except (TypeError, ValueError):
            return value
    return value


def published_exam_edit_errors(exam, data) -> dict:
    if exam.status == "draft":
        return {}
    return {f: _FROZEN_MSG for f in _FROZEN_EXAM_FIELDS
            if f in data and _norm(f, data[f]) != _norm(f, getattr(exam, f))}


def published_question_edit_errors(question, exam, data) -> dict:
    if exam.status == "draft":
        return {}
    return {f: _FROZEN_MSG for f in ("max_score", "review_status")
            if f in data and _norm(f, data[f]) != _norm(f, getattr(question, f))}
