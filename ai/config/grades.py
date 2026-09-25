#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The learner's grade, as retrieval needs it (RAG-003).

The profile stores the grade the way the completion form offers it — «دهم»,
«یازدهم», «دوازدهم» — while every chunk carries "10"/"11"/"12". Other clients
may send digits, Persian digits, or «پایه دهم». `normalize_grade` folds all of
those onto the index form and returns None for anything else, so an unexpected
value degrades to today's subject-only scope instead of an empty one.

`grade_scope` turns a subject + learner grade into a Chroma filter clause. The
rule chosen with the product owner: the learner's grade and every grade BELOW it
(review is legitimate — a grade-12 learner asking «مول چیه» needs the grade-10
definition — while content from a grade not reached yet is not). Until the
prerequisite graph (I-11) exists, this is the boundary.
"""
from typing import Dict, List, Optional, Tuple

_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
_WORDS = {"دهم": "10", "یازدهم": "11", "دوازدهم": "12"}
_KNOWN = ("10", "11", "12")


def normalize_grade(raw) -> Optional[str]:
    """«دهم» / "10" / "۱۰" / «پایه دهم» -> "10"; anything unrecognised -> None."""
    if raw is None:
        return None
    text = " ".join(str(raw).translate(_FA_DIGITS).split())
    if text.startswith("پایه"):
        text = text[len("پایه"):].strip()
    if text in _KNOWN:
        return text
    return _WORDS.get(text)


def subject_grades(subject: str) -> List[str]:
    """Grades that have at least one book for `subject`, ascending."""
    from ai.config.books import get_books_meta
    from ai.config.subjects import get_subject_record

    rec = get_subject_record(subject)
    name = rec["subject"] if rec else subject
    grades = {normalize_grade(b.get("grade")) for b in get_books_meta()
              if b.get("subject") == name}
    return sorted(g for g in grades if g)


def grade_scope(subject: str, learner_grade) -> Tuple[Optional[Dict], Optional[str]]:
    """(filter clause or None, grade to rank first or None).

    The clause is None — no narrowing — when the grade is unknown, when every
    grade the subject has is already allowed (a grade-12 learner), or when the
    subject exists only ABOVE the learner's grade: they opened that book
    deliberately, and filtering it to nothing would make the subject unusable.
    """
    grade = normalize_grade(learner_grade)
    if grade is None:
        return None, None
    available = subject_grades(subject)
    allowed = [g for g in available if int(g) <= int(grade)]
    if not allowed or allowed == available:
        return None, grade
    if len(allowed) == 1:
        return {"grade": allowed[0]}, grade
    return {"grade": {"$in": allowed}}, grade
