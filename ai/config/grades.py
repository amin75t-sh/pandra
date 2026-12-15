#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The learner's grade, as retrieval needs it (RAG-003).

The profile stores the grade the way the completion form offers it — «دهم»,
«یازدهم», «دوازدهم» — while every chunk carries "10"/"11"/"12". Other clients
may send digits, Persian digits, or «پایه دهم». `normalize_grade` folds all of
those onto the index form and returns None for anything else, so an unexpected
value degrades to today's subject-only scope instead of an empty one.

`grade_scope` turns a subject + learner grade into a Chroma filter clause. The
rule chosen with the product owner (2026-10, replacing "own grade and below"):
the learner's OWN grade only. Mixing in the lower grades let a grade-11 learner
who asked for «۲۰ صفحهٔ اول کتاب» of شیمی get شیمی ۱ — the grade-10 book won
the ranking because most شیمی ۲ chunks carry no chapter. Another grade is
searched only when the learner names it («شیمی دهم», «پایه دهم», «شیمی ۱»), see
`mentioned_grade`.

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


def _book_grade(book: Dict) -> int:
    return int(normalize_grade(book.get("grade")) or 0)


def _in_major(books: List[Dict], major: Optional[str]) -> List[Dict]:
    """The editions `major` studies, or every book when that would be none."""
    mine = [b for b in books if major in b.get("majors", ())] if major else []
    return mine or books


def scoped_books(subject: str, learner_grade, learner_major=None) -> List[Dict]:
    """The books of `subject` this learner's retrieval may read.

    Their رشته's editions, then their own grade. Each narrowing step is skipped
    when it would leave the subject empty: a subject the learner's رشته does not
    study was opened deliberately, and one with no book in their grade (a
    grade-12 learner reopening زمین‌شناسی, a grade-11 book) falls back to the
    grades below, then to every grade — filtering it to nothing would make it
    unusable.
    """
    grade = normalize_grade(learner_grade)
    in_major = _in_major(_subject_books(subject), normalize_major(learner_major))
    if grade is None:
        return in_major
    return ([b for b in in_major if _book_grade(b) == int(grade)]
            or [b for b in in_major if _book_grade(b) <= int(grade)]
            or in_major)


def grade_scope(subject: str, learner_grade, learner_major=None
                ) -> Tuple[Optional[Dict], Optional[str]]:
    """(filter clause or None, grade to rank first or None).

    The clause selects `scoped_books`. It is None when nothing is narrowed
    (unknown grade and رشته, or a subject with a single book). When only the
    grade narrows the clause is on `grade`; once the رشته does, on `book_id`.
    """
    books = _subject_books(subject)
    in_scope = scoped_books(subject, learner_grade, learner_major)
    if len(in_scope) == len(books):
        return None, normalize_grade(learner_grade)
    if len(_in_major(books, normalize_major(learner_major))) == len(books):
        grades = sorted({normalize_grade(b.get("grade")) for b in in_scope})
        return _one_or_in("grade", grades), normalize_grade(learner_grade)
    return (_one_or_in("book_id", [b["book_id"] for b in in_scope]),
            normalize_grade(learner_grade))


# «پایه دهم», «کلاس یازدهم», «شیمی دهم». The grade word alone is not enough:
# «دو دهم» is a decimal, so it has to follow پایه/کلاس or the subject's name.
_GRADE_WORD = r"(دوازدهم|یازدهم|دهم|1[012])"


def _fold_mention(text: str) -> str:
    text = str(text or "").translate(_FA_DIGITS).replace("\u200c", " ")
    text = text.replace("ي", "ی").replace("ك", "ک").replace("ٔ", "")
    # «شیمی (۱)» / «ریاضی (۲)» are the same book names as «شیمی ۱» / «ریاضی ۲».
    text = (text.replace("(", " ").replace(")", " ")
                .replace("（", " ").replace("）", " "))
    return " ".join(text.split())


def mentioned_grade(text: str, subject: str) -> Optional[str]:
    """The grade the learner names for this subject in `text`, else None.

    «پایه دهم» / «کلاس ۱۰» / «شیمی دهم» name a grade; so does a book's own
    name («شیمی ۱», «فیزیک ۲»), resolved through the book registry so حسابان ۱
    (grade 11) is not read as grade 10."""
    import re

    folded = _fold_mention(text)
    if not folded:
        return None
    names = {_fold_mention(subject)}
    for b in _subject_books(subject):
        names.add(_fold_mention(b.get("subject")))
    prefixes = ["پایه", "پایه ی", "کلاس"] + sorted(n for n in names if n)
    for prefix in prefixes:
        m = re.search(rf"(?:^|\s){re.escape(prefix)}\s+{_GRADE_WORD}(?![\w])", folded)
        if m:
            return normalize_grade(m.group(1))
    for b in _subject_books(subject):
        name = _fold_mention(b.get("book"))
        if name and re.search(rf"(?:^|\s){re.escape(name)}(?![\w])", folded):
            return normalize_grade(b.get("grade"))
    return None


def is_learner_subject(subject: str, learner_grade, learner_major=None) -> Optional[bool]:
    """Whether `subject` has a book in the learner's own grade and رشته.

    None when the profile does not say (unknown grade): the picker then shows
    every subject. A subject every رشته shares (فارسی، دین و زندگی) counts for
    everyone in that grade."""
    grade = normalize_grade(learner_grade)
    if grade is None:
        return None
    major = normalize_major(learner_major)
    return any(_book_grade(b) == int(grade)
               and (major is None or major in b.get("majors", ()))
               for b in _subject_books(subject))
