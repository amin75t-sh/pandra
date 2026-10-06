#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""From matched questions to a reviewed-later draft: textbook refs, grounded
explanations, figure crops and the replace/refuse rules on re-ingest."""
import pytest
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from ai.ingest.final_exam_extract import Extraction, Figure, MatchedQuestion
from ai.ingest.final_exam_pages import RenderedPage
from ai.ingest.final_exam_refs import Enrichment, enrich
from backend.app.config import settings
from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
from backend.app.models.final_exam import FinalExam
from backend.app.services.final_exam_ingest import ExamMeta, IngestRefused, save_draft

BOOK = {"book_id": "shimi_12", "book": "شیمی ۳", "grade": "12", "printed_offset": 9}


class FakeStore:
    def __init__(self, by_page):
        self.by_page = by_page
        self.wheres = []

    def get_payloads(self, ids=None, where=None):
        self.wheres.append(where)
        page = where["$and"][1]["page_start"]
        return self.by_page.get(page, [])


def _q(pages=(40,), answer="پاسخ"):
    return MatchedQuestion(1, "1", "سؤال", 20.0, [], answer, list(pages))


# ---- enrich ---------------------------------------------------------------
def test_refs_come_from_the_guides_own_page_citations():
    store = FakeStore({49: [{"chapter": "2", "normalized_text": "متن ص ۴۰", "page_start": 49}]})
    seen = {}
    def explain(q, chunks):
        seen["chunks"] = chunks
        return "حل"
    en = enrich(_q(), subject="chemistry", grade=12, store=store, explain=explain, book=BOOK)
    assert store.wheres == [{"$and": [{"book_id": "shimi_12"}, {"page_start": 49}]}]
    assert en.chapter == 2
    assert en.textbook_refs == [{"book": "شیمی ۳", "grade": 12, "chapter": 2, "page": 40}]
    assert en.explanation_md == "حل" and seen["chunks"][0]["normalized_text"] == "متن ص ۴۰"
    assert en.warnings == []


def test_no_book_text_means_no_explanation_and_a_warning():
    en = enrich(_q(), subject="chemistry", grade=12, store=FakeStore({}),
                explain=lambda q, c: pytest.fail("must not explain without text"), book=BOOK)
    assert en.explanation_md is None
    assert any("توضیح ساخته نشد" in w for w in en.warnings)


def test_unknown_book_is_a_warning():
    en = enrich(_q(), subject="hesaban", grade=12, store=None, explain=lambda q, c: "x")
    assert en.textbook_refs == [] and en.explanation_md is None
    assert any("کتاب این درس" in w for w in en.warnings)


def test_an_llm_failure_is_a_warning_not_a_crash():
    store = FakeStore({49: [{"chapter": "2", "normalized_text": "متن", "page_start": 49}]})
    def boom(q, chunks):
        raise OSError("gateway down")
    en = enrich(_q(), subject="chemistry", grade=12, store=store, explain=boom, book=BOOK)
    assert en.explanation_md is None
    assert any("gateway down" in w for w in en.warnings)


def test_a_store_failure_keeps_cited_pages_and_warns():
    class Broken:
        def get_payloads(self, ids=None, where=None):
            raise OSError("chroma down")
    en = enrich(_q(), subject="chemistry", grade=12, store=Broken(),
                explain=lambda q, c: pytest.fail("no chunks, no explanation"), book=BOOK)
    assert en.explanation_md is None and en.chapter is None
    assert en.textbook_refs == [{"book": "شیمی ۳", "grade": 12, "chapter": None, "page": 40}]
    assert any("chroma down" in w for w in en.warnings)


_HIT = {"chapter": "3", "page_start": 50, "normalized_text": "متن"}


def test_search_fallback_without_printed_offset_makes_no_page_refs(monkeypatch):
    import ai.ingest.final_exam_refs as refs
    monkeypatch.setattr(refs, "_search", lambda *a, **k: [_HIT])
    en = enrich(_q(pages=()), subject="chemistry", grade=12, store=None,
                explain=lambda q, c: "حل", book={**BOOK, "printed_offset": None})
    assert en.textbook_refs == [] and en.chapter == 3 and en.explanation_md == "حل"
    assert any("شمارهٔ صفحهٔ چاپی" in w for w in en.warnings)


def test_search_fallback_converts_pdf_page_to_printed_page(monkeypatch):
    import ai.ingest.final_exam_refs as refs
    monkeypatch.setattr(refs, "_search", lambda *a, **k: [_HIT])
    en = enrich(_q(pages=()), subject="chemistry", grade=12, store=None,
                explain=lambda q, c: "حل", book=BOOK)
    assert [r["page"] for r in en.textbook_refs] == [41]


def test_an_explain_failure_adds_only_the_failure_warning():
    store = FakeStore({49: [{"chapter": "2", "normalized_text": "متن", "page_start": 49}]})
    def boom(q, chunks):
        raise OSError("gateway down")
    en = enrich(_q(), subject="chemistry", grade=12, store=store, explain=boom, book=BOOK)
    assert len(en.warnings) == 1 and "gateway down" in en.warnings[0]
    assert not any("متن کتاب یا پاسخ رسمی نبود" in w for w in en.warnings)


# ---- save_draft ---------------------------------------------------------------
@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "FINAL_EXAM_FIGURES_DIR", str(tmp_path))
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


META = ExamMeta(subject="chemistry", title_fa="شیمی ۳", grade=12, tracks=["tajrobi", "riazi"],
                session_label="خرداد ۱۴۰۳", year=1403, duration_minutes=120, total_score=20.0)


def _extraction():
    q = MatchedQuestion(1, "1", "سؤال", 20.0, [Figure(0, "questions", [0.1, 0.1, 0.4, 0.4])], "پاسخ", [40])
    return Extraction([q], ["هشدار استخراج"])


def _pages():
    return [RenderedPage(0, "questions", Image.new("RGB", (100, 100), "white"))]


def _enrichments():
    return {1: Enrichment(2, [{"book": "شیمی ۳", "grade": 12, "chapter": 2, "page": 40}], "حل", ["هشدار توضیح"])}


def test_save_draft_writes_exam_questions_figures_and_warnings(db, tmp_path):
    exam = save_draft(db, META, _extraction(), _enrichments(), _pages())
    assert exam.status == "draft" and exam.tracks == ["tajrobi", "riazi"]
    (q,) = exam.questions
    assert (q.chapter, q.explanation_md, q.review_status) == (2, "حل", "draft")
    assert q.figures == ["q1-1.png"] and (tmp_path / exam.id / "q1-1.png").exists()
    assert exam.ingest_warnings == ["هشدار استخراج", "هشدار توضیح"]


def test_reingest_replaces_the_draft(db):
    first = save_draft(db, META, _extraction(), _enrichments(), _pages())
    second = save_draft(db, META, _extraction(), _enrichments(), _pages())
    assert db.get(FinalExam, first.id) is None
    assert db.query(FinalExam).count() == 1 and second.status == "draft"


def test_reingest_over_a_published_exam_needs_force_and_archives_it(db):
    first = save_draft(db, META, _extraction(), _enrichments(), _pages())
    first.status = "published"
    db.commit()
    with pytest.raises(IngestRefused):
        save_draft(db, META, _extraction(), _enrichments(), _pages())
    save_draft(db, META, _extraction(), _enrichments(), _pages(), force=True)
    assert db.get(FinalExam, first.id).status == "archived"


def test_a_failed_crop_is_a_warning(db):
    def bad_crop(page, bbox, out):
        raise ValueError("empty figure box")
    exam = save_draft(db, META, _extraction(), _enrichments(), _pages(), crop=bad_crop)
    assert exam.questions[0].figures == []
    assert any("شکل 1" in w for w in exam.ingest_warnings)


def test_a_non_numeric_bbox_is_a_warning(db):
    def bad_crop(page, bbox, out):
        raise TypeError("bbox entries must be numbers")
    exam = save_draft(db, META, _extraction(), _enrichments(), _pages(), crop=bad_crop)
    assert exam.questions[0].figures == []
    assert any("شکل 1" in w for w in exam.ingest_warnings)


# ---- CLI ----------------------------------------------------------------------
def test_cli_rejects_questions_without_key():
    from backend.scripts.ingest_final_exam import main
    with pytest.raises(SystemExit):
        main(["--questions", "q.pdf", "--subject", "chemistry", "--title", "شیمی ۳",
              "--tracks", "riazi", "--session", "خرداد ۱۴۰۳", "--year", "1403"])


def test_cli_rejects_an_unknown_track():
    from backend.scripts.ingest_final_exam import main
    with pytest.raises(SystemExit):
        main(["--combined", "x.pdf", "--subject", "chemistry", "--title", "شیمی ۳",
              "--tracks", "art", "--session", "خرداد ۱۴۰۳", "--year", "1403"])


def test_cli_prints_the_draft_summary_after_saving(db, monkeypatch, capsys):
    import ai.ingest.final_exam_extract as ext
    import ai.ingest.final_exam_pages as pg
    import ai.ingest.final_exam_refs as refs
    import ai.rag.vision as vision
    import backend.app.database as database
    from backend.scripts.ingest_final_exam import main
    monkeypatch.setattr(pg, "render_pdf", lambda path, kind: _pages())
    monkeypatch.setattr(vision, "read_page_json", lambda png, prompt: {})
    monkeypatch.setattr(ext, "extract_exam", lambda pages, read, total: _extraction())
    monkeypatch.setattr(refs, "collection_for", lambda subject: None)
    monkeypatch.setattr(refs, "enrich", lambda m, **k: _enrichments()[1])
    monkeypatch.setattr(database, "init_db", lambda: None)
    monkeypatch.setattr(database, "SessionLocal", lambda: db)
    assert main(["--combined", "x.pdf", "--subject", "chemistry", "--title", "شیمی ۳",
                 "--tracks", "riazi", "--session", "خرداد ۱۴۰۳", "--year", "1403"]) == 0
    out = capsys.readouterr().out
    assert "draft exam" in out and "1 question(s)" in out and "هشدار" in out


def test_cli_passes_each_pages_text_layer_to_vision(db, monkeypatch, capsys):
    import ai.ingest.final_exam_extract as ext
    import ai.ingest.final_exam_pages as pg
    import ai.ingest.final_exam_refs as refs
    import ai.rag.vision as vision
    import backend.app.database as database
    from backend.scripts.ingest_final_exam import main
    page = RenderedPage(0, "questions", Image.new("RGB", (100, 100), "white"), "قرامت")
    seen = []
    monkeypatch.setattr(pg, "render_pdf", lambda path, kind: [page])
    monkeypatch.setattr(vision, "read_page_json",
                        lambda png, prompt, **kw: (seen.append(kw), {})[1])
    def fake_extract(pages, read, total):
        read(pages[0])
        return _extraction()
    monkeypatch.setattr(ext, "extract_exam", fake_extract)
    monkeypatch.setattr(refs, "collection_for", lambda subject: None)
    monkeypatch.setattr(refs, "enrich", lambda m, **k: _enrichments()[1])
    monkeypatch.setattr(database, "init_db", lambda: None)
    monkeypatch.setattr(database, "SessionLocal", lambda: db)
    assert main(["--combined", "x.pdf", "--subject", "chemistry", "--title", "شیمی ۳",
                 "--tracks", "riazi", "--session", "خرداد ۱۴۰۳", "--year", "1403"]) == 0
    assert seen == [{"text_layer": "قرامت"}]


def test_cli_refuses_a_published_twin_before_rendering_anything(db, monkeypatch, capsys):
    import ai.ingest.final_exam_pages as pg
    import backend.app.database as database
    from backend.scripts.ingest_final_exam import main
    db.add(FinalExam(subject="chemistry", title_fa="شیمی ۳", grade=12, tracks=["riazi"],
                     session_label="خرداد ۱۴۰۳", year=1403, status="published"))
    db.commit()

    def boom(*a, **k):
        raise AssertionError("render_pdf must not run when the exam is already published")
    monkeypatch.setattr(pg, "render_pdf", boom)
    monkeypatch.setattr(database, "init_db", lambda: None)
    monkeypatch.setattr(database, "SessionLocal", lambda: db)
    assert main(["--combined", "x.pdf", "--subject", "chemistry", "--title", "شیمی ۳",
                 "--tracks", "riazi", "--session", "خرداد ۱۴۰۳", "--year", "1403"]) == 2
    assert "--force" in capsys.readouterr().err


def test_cli_rejects_key_with_combined():
    from backend.scripts.ingest_final_exam import main
    with pytest.raises(SystemExit):
        main(["--combined", "x.pdf", "--key", "k.pdf", "--subject", "chemistry",
              "--title", "شیمی ۳", "--tracks", "riazi", "--session", "خرداد ۱۴۰۳",
              "--year", "1403"])


def test_published_twin_compares_tracks_as_sorted_lists(db):
    from backend.app.services.final_exam_ingest import published_twin
    db.add(FinalExam(subject="chemistry", title_fa="x", grade=12, tracks=["riazi", "tajrobi"],
                     session_label="خرداد ۱۴۰۳", year=1403, status="published"))
    db.commit()
    assert published_twin(db, META) is not None          # META tracks are in the other order
    assert published_twin(db, ExamMeta(**{**META.__dict__, "tracks": ["riazi"]})) is None


def test_language_subjects_never_call_explain_but_keep_refs():
    import ai.ingest.final_exam_refs as refs
    store = FakeStore({49: [{"chapter": "2", "normalized_text": "متن", "page_start": 49}]})

    def explain(q, chunks):
        raise AssertionError("explain must not be called for language subjects")

    book = {"book_id": "arabic_12", "book": "عربی ۳", "grade": "12", "printed_offset": 9}
    assert refs.NO_EXPLANATION_SUBJECTS == frozenset({"farsi", "arabic", "english"})
    en = enrich(_q(), subject="arabic", grade=12, store=store, explain=explain, book=book)
    assert en.explanation_md is None
    assert en.textbook_refs == [{"book": "عربی ۳", "grade": 12, "chapter": 2, "page": 40}]
    assert en.chapter == 2
    assert en.warnings == ["سؤال 1: برای درس‌های زبان توضیح AI ساخته نمی‌شود."]


def test_each_ref_carries_its_own_pages_chapter():
    store = FakeStore({
        49: [{"chapter": "2", "normalized_text": "الف", "page_start": 49}],
        64: [{"chapter": "3", "normalized_text": "ب", "page_start": 64},
             {"chapter": "3", "normalized_text": "پ", "page_start": 64}],
    })
    en = enrich(_q(pages=(40, 55, 70)), subject="chemistry", grade=12, store=store,
                explain=lambda q, c: "حل", book=BOOK)
    assert [(r["page"], r["chapter"]) for r in en.textbook_refs] == [(40, 2), (55, 3), (70, None)]
    assert en.chapter == 3          # question-level chapter stays the majority vote


def test_search_path_refs_carry_their_own_pages_chapter(monkeypatch):
    import ai.ingest.final_exam_refs as refs
    monkeypatch.setattr(refs, "_search", lambda *a, **k: [
        {"chapter": "2", "normalized_text": "الف", "page_start": 49},
        {"chapter": "3", "normalized_text": "ب", "page_start": 64},
        {"chapter": "3", "normalized_text": "پ", "page_start": 64}])
    en = enrich(_q(pages=()), subject="chemistry", grade=12, store=None,
                explain=lambda q, c: "حل", book=BOOK)
    assert [(r["page"], r["chapter"]) for r in en.textbook_refs] == [(40, 2), (55, 3)]
    assert en.chapter == 3
