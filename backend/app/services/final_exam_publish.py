# backend/app/services/final_exam_publish.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What it takes for an exam to reach learners, and what can never be undone.

Publishing is the one gate between AI-extracted text and a student, so it
requires every full-review question and every sampled question to be
approved. Deleting is allowed only for drafts: a
published or archived exam has attempts pointing at it, and those are a
learner's record. Archiving is the reversible form of "take it down":
`restore_exam` moves an archived exam back to published, under the same
one-published-copy-per-paper rule as `publish_exam`.
"""
import json
import math
import random
import re
from datetime import datetime, timezone

from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.app.models.final_exam import TRACKS, FinalExam, FinalExamQuestionReport
from backend.app.schemas.final_exam import TextbookRef
from backend.app.services.final_exam_service import is_valid_score


class PublishError(ValueError):
    """A Persian, staff-facing reason the action was refused."""


def exam_key(exam: FinalExam) -> tuple:
    return (exam.subject, exam.grade, exam.session_label, tuple(sorted(exam.tracks or [])))


def _json_value(value):
    """A JSON string from an admin form, parsed; anything else passes through.
    Raises ValueError when the string is not JSON."""
    if isinstance(value, str):
        return json.loads(value or "[]")
    return value


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _refs_error(refs) -> str | None:
    try:
        refs = _json_value(refs)
    except ValueError:
        return "ارجاع‌ها JSON معتبر نیستند."
    if refs is None:
        refs = []
    bad = 'ارجاع‌ها باید فهرستی از {"book", "grade", "chapter", "page"} با شمارهٔ صفحهٔ عددی باشند.'
    if not isinstance(refs, list):
        return bad
    for ref in refs:
        if not isinstance(ref, dict) or any(isinstance(v, bool) for v in ref.values()):
            return bad
        try:
            TextbookRef.model_validate(ref)
        except ValidationError:
            return bad
    return None


def _tracks_error(tracks) -> str | None:
    try:
        tracks = _json_value(tracks)
    except ValueError:
        return "رشته‌ها JSON معتبر نیستند."
    allowed = "، ".join(TRACKS)
    if not isinstance(tracks, list) or not tracks or any(
            not isinstance(t, str) or t not in TRACKS for t in tracks):
        return f"رشته‌ها باید فهرستی ناتهی از این مقدارها باشند: {allowed}"
    return None


def _duration_error(value) -> str | None:
    if not _is_int(value) or value <= 0:
        return "مدت امتحان باید عدد صحیح و بزرگ‌تر از صفر باشد."
    return None


def _total_error(value) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value <= 0:
        return "نمرهٔ کل باید عددی متناهی و بزرگ‌تر از صفر باشد."
    return None


def exam_field_errors(data) -> dict[str, str]:
    """Staff-editable exam fields that would 500 a learner (or make no sense).
    Only fields present in `data` are checked."""
    errors = {}
    for field, check in (("tracks", _tracks_error), ("duration_minutes", _duration_error),
                         ("total_score", _total_error)):
        if field in data:
            message = check(data[field])
            if message:
                errors[field] = message
    return errors


def question_field_errors(data) -> dict[str, str]:
    errors = {}
    score = data.get("max_score")
    if score is not None:
        try:
            ok = is_valid_score(float(score), float(score))
        except (TypeError, ValueError):
            ok = False
        if not ok:
            errors["max_score"] = "بارم باید عددی نامنفی و مضربی از ۰٫۲۵ باشد."
    if "textbook_refs" in data:
        message = _refs_error(data["textbook_refs"])
        if message:
            errors["textbook_refs"] = message
    return errors


def _check_no_published_twin(db: Session, exam: FinalExam) -> None:
    clash = db.query(FinalExam).filter(
        FinalExam.id != exam.id, FinalExam.status == "published",
        FinalExam.subject == exam.subject, FinalExam.session_label == exam.session_label).all()
    if any(exam_key(other) == exam_key(exam) for other in clash):
        raise PublishError("نسخهٔ منتشرشدهٔ دیگری از همین امتحان هست؛ اول آن را بایگانی کن.")


# Light review (spec «تصمیم‌های محصول»): language subjects and anything the
# ingest warned about get a full read; everything else rides on a random sample.
FULL_REVIEW_SUBJECTS = frozenset({"farsi", "arabic", "english"})
_LABELED_WARNING = re.compile(r"^(?:سؤال|پاسخ)\s+(\S+?)\s*:")
# the extractor's own form: «فایل سؤال صفحهٔ 4:», «فایل راهنما صفحهٔ 2:», «فایل صفحهٔ 1:»
_PAGE_WARNING = re.compile(r"^فایل(?:\s+\S+)?\s+صفحهٔ\s+\d+\s*:")


def full_review_ids(exam: FinalExam) -> set[str]:
    questions = list(exam.questions)
    if exam.subject in FULL_REVIEW_SUBJECTS:
        return {q.id for q in questions}
    labels = set()
    for warning in exam.ingest_warnings or []:
        warning = warning.strip()
        m = _LABELED_WARNING.match(warning)
        if m:
            labels.add(m.group(1))
        elif _PAGE_WARNING.match(warning):         # a lost page: any question may be broken
            return {q.id for q in questions}
    return {q.id for q in questions if q.label in labels}


def draw_review_sample(exam: FinalExam, rng=random) -> list[str]:
    full = full_review_ids(exam)
    rest = [q for q in exam.questions if q.id not in full]
    k = min(len(rest), max(3, math.ceil(0.2 * len(rest))))
    return [q.id for q in rng.sample(rest, k)]


def resolve_question_reports(db: Session, question) -> int:
    reports = db.query(FinalExamQuestionReport).filter(
        FinalExamQuestionReport.question_id == question.id,
        FinalExamQuestionReport.resolved_at.is_(None)).all()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for r in reports:
        r.resolved_at = now
    question.hidden_at = None
    db.commit()
    return len(reports)


def publish_exam(db: Session, exam: FinalExam) -> None:
    if exam.status != "draft":
        raise PublishError("فقط امتحانِ پیش‌نویس منتشر می‌شود.")
    questions = list(exam.questions)
    if not questions:
        raise PublishError("این امتحان هیچ سؤالی ندارد.")
    full = full_review_ids(exam)
    sample = set(exam.review_sample or [])
    unread_rest = [q for q in questions if q.id not in full and q.review_status != "approved"]
    if unread_rest and not sample:
        raise PublishError("نمونهٔ تصادفی بازبینی هنوز انتخاب نشده است؛ "
                           "اول «انتخاب نمونهٔ بازبینی» را بزن.")
    pending = [q.label for q in questions
               if (q.id in full or q.id in sample) and q.review_status != "approved"]
    if pending:
        raise PublishError("این سؤال‌ها هنوز تأیید نشده‌اند: " + "، ".join(pending))
    unanswered = [q.label for q in questions if not (q.official_answer_md or "").strip()]
    if unanswered:
        raise PublishError("این سؤال‌ها پاسخ رسمی ندارند: " + "، ".join(unanswered))
    bad_refs = [q.label for q in questions if _refs_error(q.textbook_refs)]
    if bad_refs:
        raise PublishError("ارجاع به کتاب درسی این سؤال‌ها نامعتبر است: " + "، ".join(bad_refs))
    field_errors = exam_field_errors({
        "tracks": exam.tracks, "duration_minutes": exam.duration_minutes,
        "total_score": exam.total_score})
    if field_errors:
        raise PublishError("مشخصات امتحان نامعتبر است: " + " ".join(field_errors.values()))
    total = sum(q.max_score for q in questions)
    if abs(total - exam.total_score) > 1e-6:
        raise PublishError(f"جمع بارم سؤال‌ها ({total:g}) با نمرهٔ کل امتحان "
                           f"({exam.total_score:g}) برابر نیست.")
    _check_no_published_twin(db, exam)
    exam.status = "published"
    db.commit()


def restore_exam(db: Session, exam: FinalExam) -> None:
    if exam.status != "archived":
        raise PublishError("فقط امتحانِ بایگانی‌شده بازگردانی می‌شود.")
    _check_no_published_twin(db, exam)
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
