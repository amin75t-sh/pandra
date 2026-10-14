#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RAG-003: tutor retrieval is scoped to the learner's grade and below.

Before this the tutor filtered on subject only, so a grade-10 learner asking
about stoichiometry could be answered from شیمی ۳ — a book they do not own —
with a citation into it. The profile already stores the grade (the app forces
profile completion before chat), as a word: «دهم», «یازدهم», «دوازدهم».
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


def test_a_grade_11_learner_gets_11_and_10():
    clause, prefer = grade_scope("شیمی", "یازدهم")
    assert clause == {"grade": {"$in": ["10", "11"]}}
    assert prefer == "11"


def test_when_every_grade_is_allowed_no_filter_is_added():
    """Grade 12 ⊇ everything: the scope is a no-op, only the ordering applies."""
    clause, prefer = grade_scope("شیمی", "دوازدهم")
    assert clause is None
    assert prefer == "12"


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


def test_a_tajrobi_learner_gets_the_tajrobi_physics_only():
    clause, prefer = grade_scope("فیزیک", "دوازدهم", "علوم تجربی")
    assert clause == {"book_id": {"$in": ["physics_10", "physics_11", "physics_12"]}}
    assert prefer == "12"


def test_a_riazi_learner_gets_the_riazi_physics_up_to_their_grade():
    clause, _ = grade_scope("فیزیک", "یازدهم", "ریاضی و فیزیک")
    assert clause == {"book_id": {"$in": ["physics_riazi_10", "physics_riazi_11"]}}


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


def test_an_unknown_major_narrows_nothing():
    assert grade_scope("فیزیک", "دوازدهم", None) == (None, "12")
    assert grade_scope("فیزیک", "دوازدهم", "هنر") == (None, "12")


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
