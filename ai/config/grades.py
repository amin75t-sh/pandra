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

The learner's رشته narrows the same scope: a book carries the رشته that study
it (`majors` in ai.config.books), so a تجربی learner never gets فیزیک ۳ of the
ریاضی edition and an انسانی learner gets عربی of their own edition. The profile
stores the رشته as the completion form offers it («ریاضی و فیزیک», «علوم
تجربی», «علوم انسانی»); `normalize_major` folds it onto "riazi"/"tajrobi"/
"ensani" and returns None for anything else, which narrows nothing.
"""
from typing import Dict, List, Optional, Tuple

_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
_WORDS = {"دهم": "10", "یازدهم": "11", "دوازدهم": "12"}
_KNOWN = ("10", "11", "12")
_MAJOR_WORDS = {
    "ریاضی و فیزیک": "riazi", "ریاضی فیزیک": "riazi", "ریاضی": "riazi",
    "علوم تجربی": "tajrobi", "تجربی": "tajrobi",
    "علوم انسانی": "ensani", "انسانی": "ensani", "ادبیات و علوم انسانی": "ensani",
    "riazi": "riazi", "tajrobi": "tajrobi", "ensani": "ensani",
}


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


def normalize_major(raw) -> Optional[str]:
    """«علوم تجربی» / «ریاضی و فیزیک» / "ensani" -> the رشته id; else None."""
    if raw is None:
        return None
    text = " ".join(str(raw).replace("\u200c", " ").split())
    if text.startswith("رشته"):
        text = text[len("رشته"):].strip()
    return _MAJOR_WORDS.get(text)


def _subject_books(subject: str) -> List[Dict]:
    from ai.config.books import get_books_meta
    from ai.config.subjects import get_subject_record

    rec = get_subject_record(subject)
    name = rec["subject"] if rec else subject
    return [b for b in get_books_meta() if b.get("subject") == name]


def subject_grades(subject: str) -> List[str]:
    """Grades that have at least one book for `subject`, ascending."""
    grades = {normalize_grade(b.get("grade")) for b in _subject_books(subject)}
    return sorted(g for g in grades if g)


def _one_or_in(key: str, values: List[str]) -> Dict:
    return {key: values[0]} if len(values) == 1 else {key: {"$in": values}}


def grade_scope(subject: str, learner_grade, learner_major=None
                ) -> Tuple[Optional[Dict], Optional[str]]:
    """(filter clause or None, grade to rank first or None).

    Each narrowing step is skipped when it would leave the subject empty: a
    subject the learner's رشته does not study, or one that exists only ABOVE
    their grade, was opened deliberately, and filtering it to nothing would make
    it unusable. The clause is None when nothing is narrowed (unknown grade and
    رشته, or a grade-12 learner of a subject every رشته shares). When only the
    grade narrows the clause is on `grade`; once the رشته does, on `book_id`.
    """
    grade = normalize_grade(learner_grade)
    major = normalize_major(learner_major)
    books = _subject_books(subject)
    in_major = [b for b in books if major in b.get("majors", ())] if major else []
    in_major = in_major or books
    in_scope = in_major
    if grade is not None:
        in_scope = [b for b in in_major
                    if int(normalize_grade(b.get("grade")) or 0) <= int(grade)] or in_major
    if len(in_scope) == len(books):
        return None, grade
    if len(in_major) == len(books):
        grades = sorted({normalize_grade(b.get("grade")) for b in in_scope})
        return _one_or_in("grade", grades), grade
    return _one_or_in("book_id", [b["book_id"] for b in in_scope]), grade
