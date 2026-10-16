#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Page-range asks are read from the learner's own book by page number.

Reported: a grade-11 learner in a شیمی chat asked «۲۰ صفحه اول کتاب رو توضیح
بده» and was taught from شیمی ۱ (grade 10). Similarity search has nothing to
match in "the first twenty pages", so the pages are now fetched by number.
"""
import pytest

from ai.rag import page_range
from ai.rag.page_range import detect_page_range, page_window


@pytest.fixture(autouse=True)
def _fresh_offsets():
    """Detected offsets are cached per book_id for the process."""
    page_range._offset_cache.clear()
    yield
    page_range._offset_cache.clear()


@pytest.mark.parametrize("text, expected", [
    ("۲۰ صفحه اول کتاب رو توضیح بده", (1, 20)),
    ("بیست صفحه‌ی اول", (1, 20)),
    ("صفحه ۳۰ تا ۴۰", (30, 40)),
    ("صفحات ۱۲-۱۵ رو خلاصه کن", (12, 15)),
    ("از صفحه 5 تا صفحه 9", (5, 9)),
    ("صفحه ۴۰ تا ۳۰", (30, 40)),
    ("مسئله صفحه ۴۲ رو حل کن", (42, 42)),
    ("صفحهٔ ۱۰", (10, 10)),
    ("صفحه ۱ تا ۵۰۰", (1, page_range.MAX_SPAN)),
    # not a page range
    ("مول چیه", None), ("صفحه داغ چیه", None), ("اختصاص ۳ تا", None),
    ("۵ صفحه‌ی اول فصل ۲", None), ("", None), (None, None),
    # a number word inside another word is not a number
    ("توضیح بده صفحه اول کتاب", None), ("صفحه نهایی", None),
    ("صفحه هفته‌ی بعد", None),
])
def test_detect_page_range(text, expected):
    assert detect_page_range(text) == expected


class _Store:
    """Just enough of ChromaStore: `get_payloads(where={"book_id": ...})`."""

    def __init__(self, chunks):
        self.chunks = chunks

    def get_payloads(self, ids=None, where=None):
        return [dict(c) for c in self.chunks if c["book_id"] == where["book_id"]]


def _chunk(book_id, pdf_page, text, order=0):
    return {"id": f"{book_id}-{pdf_page}-{order}", "book_id": book_id,
            "page_start": pdf_page, "reading_order": order, "column_id": 0,
            "normalized_text": text, "text": text, "grade": "11"}


def _book(book_id="shimi_11", offset=8):
    return {"book_id": book_id, "book": "شیمی ۲", "grade": "11",
            "printed_offset": offset, "is_official": True}


def test_the_range_counts_printed_pages():
    """Printed page 1 of a book with offset 8 is PDF page 9: the cover and the
    front matter (PDF 1-8) are not «the first pages of the book»."""
    store = _Store([_chunk("shimi_11", p, f"متن صفحه {p}") for p in range(1, 20)])
    w = page_window(store, [_book()], 1, 3)
    assert [h["payload"]["page_start"] for h in w.hits] == [9, 10, 11]
    assert (w.covered_last, w.truncated) == (3, False)


def test_an_unverified_offset_is_read_off_the_page_footers():
    store = _Store([_chunk("shimi_11", p, f"متن صفحه\n{p - 8}") for p in range(9, 30)])
    w = page_window(store, [_book(offset=None)], 1, 2)
    assert [h["payload"]["page_start"] for h in w.hits] == [9, 10]


def test_a_range_over_budget_stops_at_a_page_boundary_and_says_where():
    store = _Store([_chunk("shimi_11", p, "x" * 400, order=o)
                    for p in range(9, 29) for o in range(2)])
    w = page_window(store, [_book()], 1, 20, budget_chars=2000)
    pages = sorted({h["payload"]["page_start"] for h in w.hits})
    assert pages == [9, 10]                      # two whole pages, 1600 chars
    assert (w.covered_last, w.truncated) == (2, True)


def test_reading_order_within_a_page_is_kept():
    store = _Store([_chunk("shimi_11", 9, "دوم", order=2),
                    _chunk("shimi_11", 9, "اول", order=1)])
    w = page_window(store, [_book()], 1, 1)
    assert [h["payload"]["normalized_text"] for h in w.hits] == ["اول", "دوم"]


def test_pages_outside_the_book_give_no_window():
    store = _Store([_chunk("shimi_11", p, "متن") for p in range(9, 20)])
    assert page_window(store, [_book()], 300, 310) is None


# ---- wired into the tutor ---------------------------------------------------
def _service(chunks):
    from backend.app.services.tutor_rag_service import TutorRagService
    return TutorRagService(store=_Store(chunks))


def test_the_reported_case_reads_the_learners_own_book(monkeypatch):
    """Grade 11, شیمی, «۲۰ صفحه اول کتاب»: only شیمی ۲ pages, never شیمی ۱."""
    import backend.app.services.tutor_rag_service as svc_mod
    monkeypatch.setattr(svc_mod, "retrieve_multi", lambda *a, **k: pytest.fail("searched"))
    monkeypatch.setattr(svc_mod, "retrieve_topic", lambda *a, **k: pytest.fail("searched"))
    chunks = ([_chunk("shimi_10", p, "شیمی ۱") for p in range(1, 40)]
              + [_chunk("shimi_11", p, "شیمی ۲") for p in range(1, 40)])
    hits, tail = _service(chunks)._search(
        "شیمی", ["۲۰ صفحه اول کتاب"], "۲۰ صفحه اول کتاب", plan=None,
        text="۲۰ صفحه اول کتاب رو توضیح بده",
        original_text="۲۰ صفحه اول کتاب رو توضیح بده", grade="یازدهم",
        field="علوم تجربی")
    assert hits and {h["payload"]["book_id"] for h in hits} == {"shimi_11"}
    assert tail == ""


def test_a_cut_range_tells_the_learner_how_to_continue(monkeypatch):
    monkeypatch.setattr(page_range, "PAGE_BUDGET_CHARS", 1000)
    chunks = [_chunk("shimi_11", p, "x" * 400) for p in range(1, 40)]
    _, tail = _service(chunks)._search(
        "شیمی", ["q"], "q", plan=None, text="صفحه ۱ تا ۲۰",
        original_text="صفحه ۱ تا ۲۰", grade="یازدهم", field=None)
    assert "صفحه‌های ۱ تا ۲" in tail
    assert "«صفحه ۳ تا ۲۰ را توضیح بده»" in tail


def test_the_router_keeps_a_page_range_on_the_rag_path():
    """No LLM call: with history the planner has sent it to `followup`."""
    from ai.rag.intent_router import classify, RAG_QUESTION
    plan = classify("صفحه ۲۱ تا ۴۰ رو هم توضیح بده",
                    history=[{"role": "user", "content": "۲۰ صفحه اول"},
                             {"role": "assistant", "content": "..."}],
                    subject="شیمی")
    assert plan["intent"] == RAG_QUESTION
    assert plan["reason"] == "page_range"
    assert plan["standalone_query"] == "صفحه ۲۱ تا ۴۰ رو هم توضیح بده"
