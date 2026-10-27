#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The draft backfill fills only what is empty, and only on drafts."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import ai.index.vector_store as vector_store
import ai.ingest.final_exam_refs as refs
import backend.app.database as database
import backend.app.models.auth  # noqa: F401
from ai.ingest.final_exam_refs import Enrichment
from backend.app.database import Base
from backend.app.models.final_exam import FinalExam, FinalExamQuestion
from backend.scripts import enrich_final_exam

REF = [{"book": "زیست‌شناسی ۳", "grade": 12, "chapter": 1, "page": 7}]


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(database, "SessionLocal", Session)
    monkeypatch.setattr(database, "init_db", lambda: None)
    monkeypatch.setattr(vector_store, "get_store", lambda collection: object())
    monkeypatch.setattr(refs, "book_for", lambda subject, grade: {"book": "زیست‌شناسی ۳"})
    return Session


def _exam(Session, status="draft", subject="biology", **q):
    s = Session()
    exam = FinalExam(subject=subject, title_fa="زیست‌شناسی ۳", tracks=["tajrobi"],
                     session_label="شهریور ۱۴۰۴", year=1404, status=status)
    exam.questions = [FinalExamQuestion(position=1, label="1", body_md="سؤال", max_score=1.0,
                                        official_answer_md="پاسخ", **q)]
    s.add(exam)
    s.commit()
    return exam.id


def _question(Session, exam_id):
    return Session().query(FinalExamQuestion).filter_by(exam_id=exam_id).one()


def test_fills_empty_refs_and_explanation_on_a_draft(db, monkeypatch):
    seen = {}

    def fake_enrich(q, **kw):
        seen["pages"] = q.book_pages
        return Enrichment(1, REF, "توضیح", [])
    monkeypatch.setattr(refs, "enrich", fake_enrich)
    exam_id = _exam(db)
    assert enrich_final_exam.main(["--all-drafts"]) == 0
    q = _question(db, exam_id)
    assert (q.textbook_refs, q.explanation_md, q.chapter) == (REF, "توضیح", 1)
    assert seen["pages"] == []


def test_a_staff_edit_is_never_overwritten(db, monkeypatch):
    monkeypatch.setattr(refs, "enrich", lambda q, **kw: Enrichment(3, [dict(REF[0], page=99)], "جدید", []))
    exam_id = _exam(db, textbook_refs=REF, explanation_md=None, chapter=1)
    enrich_final_exam.main(["--exam-id", exam_id])
    q = _question(db, exam_id)
    assert q.textbook_refs == REF and q.chapter == 1
    assert q.explanation_md == "جدید"


def test_cited_pages_are_passed_back_to_enrich(db, monkeypatch):
    seen = {}

    def fake_enrich(q, **kw):
        seen["pages"] = q.book_pages
        return Enrichment(1, [], "توضیح", [])
    monkeypatch.setattr(refs, "enrich", fake_enrich)
    _exam(db, textbook_refs=REF)
    enrich_final_exam.main(["--all-drafts"])
    assert seen["pages"] == [7]


def test_published_exams_and_language_explanations_are_left_alone(db, monkeypatch):
    calls = []
    monkeypatch.setattr(refs, "enrich", lambda q, **kw: calls.append(q) or Enrichment(1, REF, "x", []))
    _exam(db, status="published")
    _exam(db, subject="farsi", textbook_refs=REF)
    enrich_final_exam.main(["--all-drafts"])
    assert calls == []


def test_dry_run_calls_nothing(db, monkeypatch):
    monkeypatch.setattr(refs, "enrich", lambda *a, **k: pytest.fail("enrich called on a dry run"))
    _exam(db)
    assert enrich_final_exam.main(["--all-drafts", "--dry-run"]) == 0


def test_published_flag_fills_published_exams_of_one_grade(db, monkeypatch):
    monkeypatch.setattr(refs, "enrich", lambda q, **kw: Enrichment(2, REF, "توضیح", []))
    pub = _exam(db, status="published")
    draft = _exam(db)
    assert enrich_final_exam.main(["--published", "--grade", "12"]) == 0
    assert _question(db, pub).chapter == 2
    assert _question(db, draft).chapter is None


def test_a_missing_chapter_comes_from_the_refs_without_a_call(db, monkeypatch):
    monkeypatch.setattr(refs, "enrich", lambda *a, **k: pytest.fail("enrich called"))
    exam_id = _exam(db, status="published", subject="farsi", textbook_refs=REF)
    enrich_final_exam.main(["--published"])
    assert _question(db, exam_id).chapter == 1


def test_a_page_falls_in_its_chapter_by_the_books_table():
    book = {"chapters": [{"chapter": "1", "page_start": 3, "page_end": 12},
                         {"chapter": "2", "page_start": 13, "page_end": 19},
                         {"chapter": "front_matter", "page_start": 1, "page_end": 2}]}
    assert refs.chapter_for_page(book, 13) == 2
    assert refs.chapter_for_page(book, 1) is None      # not a numbered chapter
    assert refs.chapter_for_page(book, 40) is None
    assert refs.chapter_for_page({"chapters": []}, 5) is None
    # some extracted tables carry a chapter with no page range (english_10)
    assert refs.chapter_for_page({"chapters": [{"chapter": "1", "title": "x"}]}, 5) is None


def test_refs_with_no_chapter_take_it_from_the_page(db, monkeypatch):
    monkeypatch.setattr(refs, "book_for", lambda subject, grade: {
        "book": "منطق", "chapters": [{"chapter": "4", "page_start": 29, "page_end": 40}]})
    monkeypatch.setattr(refs, "enrich", lambda *a, **k: pytest.fail("enrich called"))
    exam_id = _exam(db, status="published", subject="logic",
                    textbook_refs=[{"book": "منطق", "grade": 10, "chapter": None, "page": 31}],
                    explanation_md="توضیح")
    enrich_final_exam.main(["--published"])
    assert _question(db, exam_id).chapter == 4
