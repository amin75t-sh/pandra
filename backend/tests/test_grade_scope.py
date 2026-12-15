#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RAG-003: tutor retrieval is scoped to the learner's own grade.

Before this the tutor filtered on subject only, so a grade-10 learner asking
about stoichiometry could be answered from شیمی ۳ — a book they do not own —
with a citation into it. The profile already stores the grade (the app forces
profile completion before chat), as a word: «دهم», «یازدهم», «دوازدهم».

2026-10: the scope was "own grade and below"; a grade-11 learner asking for
«۲۰ صفحهٔ اول کتاب» of شیمی got شیمی ۱. Now it is the own grade only, unless
the learner names another one.
"""
import pytest

from ai.config.grades import grade_scope, normalize_grade


@pytest.mark.parametrize("raw, expected", [
    ("دهم", "10"), ("یازدهم", "11"), ("دوازدهم", "12"),
    ("پایه دهم", "10"), ("  یازدهم ", "11"),
    ("10", "10"), ("۱۱", "11"), ("12", "12"),
    (None, None), ("", None), ("نهم", None), ("abc", None),
])
def test_normalize_grade(raw, expected):
    assert normalize_grade(raw) == expected


def test_a_grade_10_learner_never_sees_grade_11_or_12_chemistry():
    clause, prefer = grade_scope("شیمی", "دهم")
    assert clause == {"grade": "10"}
    assert prefer == "10"


def test_a_grade_11_learner_gets_grade_11_only():
    clause, prefer = grade_scope("شیمی", "یازدهم")
    assert clause == {"grade": "11"}
    assert prefer == "11"


def test_a_grade_12_learner_gets_grade_12_only():
    clause, prefer = grade_scope("شیمی", "دوازدهم")
    assert clause == {"grade": "12"}
    assert prefer == "12"


def test_a_subject_with_no_book_in_the_learners_grade_falls_back_below():
    """زمین‌شناسی exists only in grade 11; a grade-12 learner who reopens it
    keeps that book instead of an empty scope."""
    assert grade_scope("زمین‌شناسی", "دوازدهم") == (None, "12")


def test_a_subject_taught_only_above_the_learner_keeps_its_only_book():
    """زمین‌شناسی exists only in grade 11. A grade-10 learner who opened it chose
    that book; filtering it to nothing would make the subject unusable."""
    clause, prefer = grade_scope("زمین‌شناسی", "دهم")
    assert clause is None


def test_an_unknown_grade_falls_back_to_subject_only():
    assert grade_scope("شیمی", None) == (None, None)
    assert grade_scope("شیمی", "نهم") == (None, None)


# ---- wired into the tutor ---------------------------------------------------
def test_tutor_retrieval_carries_the_grade_scope(monkeypatch):
    import backend.app.services.tutor_rag_service as svc_mod
    from backend.app.services.tutor_rag_service import TutorRagService

    seen = {}

    def _capture(queries, store, rerank_query, **kw):
        seen.update(kw)
        return []
    monkeypatch.setattr(svc_mod, "retrieve_multi", _capture)
    svc = TutorRagService(store=object())
    svc._retrieve("شیمی", ["مول"], "مول", plan=None, text="مول چیه", grade="دهم")
    assert seen["where"] == {"$and": [{"subject": "شیمی"}, {"grade": "10"}]}
    assert seen["prefer_grade"] == "10"


def test_tutor_retrieval_without_a_grade_is_unchanged(monkeypatch):
    import backend.app.services.tutor_rag_service as svc_mod
    from backend.app.services.tutor_rag_service import TutorRagService

    seen = {}
    monkeypatch.setattr(svc_mod, "retrieve_multi",
                        lambda q, s, rerank_query=None, **kw: seen.update(kw) or [])
    # a question form, so the point-question path (retrieve_multi) is taken;
    # a bare «مول» is a topic ask and would go through retrieve_topic instead
    TutorRagService(store=object())._retrieve("شیمی", ["مول"], "مول", plan=None,
                                              text="مول چیه")
    assert seen["where"] == {"subject": "شیمی"}
    assert seen.get("prefer_grade") is None


# ---- the learner's رشته -----------------------------------------------------
from ai.config.grades import normalize_major


@pytest.mark.parametrize("raw, expected", [
    ("ریاضی و فیزیک", "riazi"), ("علوم تجربی", "tajrobi"), ("علوم انسانی", "ensani"),
    ("رشته علوم تجربی", "tajrobi"), ("  علوم  انسانی ", "ensani"), ("ensani", "ensani"),
    (None, None), ("", None), ("هنر", None),
])
def test_normalize_major(raw, expected):
    assert normalize_major(raw) == expected


def test_a_tajrobi_learner_gets_the_tajrobi_physics_of_their_grade():
    clause, prefer = grade_scope("فیزیک", "دوازدهم", "علوم تجربی")
    assert clause == {"book_id": "physics_12"}
    assert prefer == "12"


def test_a_riazi_learner_gets_the_riazi_physics_of_their_grade():
    clause, _ = grade_scope("فیزیک", "یازدهم", "ریاضی و فیزیک")
    assert clause == {"book_id": "physics_riazi_11"}


def test_an_ensani_learner_gets_their_own_arabic_edition():
    clause, _ = grade_scope("عربی", "دهم", "علوم انسانی")
    assert clause == {"book_id": "arabic_ensani_10"}


def test_a_subject_outside_the_learners_major_is_not_emptied():
    """An انسانی learner who opens فیزیک chose it; only the grade narrows."""
    clause, prefer = grade_scope("فیزیک", "دهم", "علوم انسانی")
    assert clause == {"grade": "10"}
    assert prefer == "10"


def test_a_subject_every_major_shares_keeps_the_grade_clause():
    assert grade_scope("فارسی", "دهم", "علوم تجربی") == grade_scope("فارسی", "دهم")


def test_an_unknown_major_narrows_only_the_grade():
    """Both grade-12 editions stay: without a رشته there is no telling which."""
    assert grade_scope("فیزیک", "دوازدهم", None) == ({"grade": "12"}, "12")
    assert grade_scope("فیزیک", "دوازدهم", "هنر") == ({"grade": "12"}, "12")


def test_a_major_alone_narrows_without_a_grade():
    clause, prefer = grade_scope("فیزیک", None, "ریاضی و فیزیک")
    assert clause == {"book_id": {"$in": ["physics_riazi_10", "physics_riazi_11",
                                          "physics_riazi_12"]}}
    assert prefer is None


def test_tutor_retrieval_carries_the_major_scope(monkeypatch):
    import backend.app.services.tutor_rag_service as svc_mod
    from backend.app.services.tutor_rag_service import TutorRagService

    seen = {}
    monkeypatch.setattr(svc_mod, "retrieve_multi",
                        lambda q, s, rerank_query=None, **kw: seen.update(kw) or [])
    TutorRagService(store=object())._retrieve("فیزیک", ["تکانه"], "تکانه", plan=None,
                                              text="تکانه چیه", grade="دهم",
                                              field="علوم تجربی")
    assert seen["where"] == {"$and": [{"subject": "فیزیک"}, {"book_id": "physics_10"}]}


# ---- a grade the learner names ----------------------------------------------
from ai.config.grades import is_learner_subject, mentioned_grade


@pytest.mark.parametrize("text, expected", [
    ("شیمی دهم فصل ۱ رو توضیح بده", "10"),
    ("پایه دهم", "10"), ("کلاس ۱۰", "10"),
    ("شیمی ۱ صفحه ۲", "10"), ("شیمی 3 چیه", "12"),
    # a decimal, not a grade
    ("دو دهم مول چند گرم است", None),
    ("۲۰ صفحه اول کتاب رو توضیح بده", None), ("", None), (None, None),
])
def test_mentioned_grade(text, expected):
    assert mentioned_grade(text, "شیمی") == expected


def test_a_book_name_resolves_through_the_registry():
    """حسابان ۱ is a grade-11 book: the number is not the grade minus nine."""
    assert mentioned_grade("حسابان ۱ مشتق", "حسابان") == "11"


def test_a_named_grade_overrides_the_profile_grade(monkeypatch):
    import backend.app.services.tutor_rag_service as svc_mod
    from backend.app.services.tutor_rag_service import TutorRagService

    seen = {}
    monkeypatch.setattr(svc_mod, "retrieve_multi",
                        lambda q, s, rerank_query=None, **kw: seen.update(kw) or [])
    TutorRagService(store=object())._search(
        "شیمی", ["مول"], "مول", plan=None, text="مول در شیمی دهم چیه",
        original_text="مول در شیمی دهم چیه", grade="یازدهم", field=None)
    assert seen["where"] == {"$and": [{"subject": "شیمی"}, {"grade": "10"}]}


@pytest.mark.parametrize("subject, grade, field, expected", [
    ("شیمی", "یازدهم", "علوم تجربی", True),
    ("زیست‌شناسی", "یازدهم", "ریاضی و فیزیک", False),   # not a riazi subject
    ("حسابان", "دهم", "ریاضی و فیزیک", False),          # grade 11 and 12 only
    ("حسابان", "یازدهم", "ریاضی و فیزیک", True),
    ("فارسی", "دهم", "علوم انسانی", True),               # every رشته studies it
    ("شیمی", None, "علوم تجربی", None),                  # grade unknown
])
def test_is_learner_subject(subject, grade, field, expected):
    assert is_learner_subject(subject, grade, field) is expected


@pytest.mark.parametrize("text, subject, expected", [
    ("شیمی (۱) فصل اول", "شیمی", "10"),
    ("شیمی (۲) فصل اول", "شیمی", "11"),
    ("شیمی (۳) فصل اول", "شیمی", "12"),
    ("ریاضی (۲) مشتق", "ریاضی", "11"),
    ("فیزیک (۳) فصل اول", "فیزیک", "12"),
])
def test_mentioned_grade_accepts_parenthesized_book_names(text, subject, expected):
    assert mentioned_grade(text, subject) == expected
