#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Turn Plan executors: structured slots -> deterministic primary handlers."""
from types import SimpleNamespace

from ai.primary.outline import outline_rows_for_plan
from backend.app.services.primary.tutor import Answer, PrimaryTutor


def _scope():
    return SimpleNamespace(book_id="primary_1405_303", grade="3",
                           subject_id="farsi", release_id="rel")


def _outline():
    return {
        "book_id": "primary_1405_303",
        "chapters": [
            {"chapter_id": "ch1", "title": "فصل ۱: محله‌ی ما",
             "from_pdf": 4, "to_pdf": 20, "from_printed": 2, "to_printed": 18,
             "lessons": [
                 {"lesson_id": "ls1", "title": "درس ۱: محله‌ی ما",
                  "from_pdf": 5, "to_pdf": 10, "from_printed": 3, "to_printed": 8},
                 {"lesson_id": "ls2", "title": "درس ۲: زنگ علوم",
                  "from_pdf": 11, "to_pdf": 16, "from_printed": 9, "to_printed": 14},
             ]},
            {"chapter_id": "ch2", "title": "فصل ۲: دوستان ما",
             "from_pdf": 21, "to_pdf": 40, "from_printed": 19, "to_printed": 38,
             "lessons": [
                 {"lesson_id": "ls3", "title": "درس ۳: ایران من",
                  "from_pdf": 22, "to_pdf": 30, "from_printed": 20, "to_printed": 28},
             ]},
        ],
        "lessons": [
            {"lesson_id": "ls1", "title": "درس ۱: محله‌ی ما",
             "from_pdf": 5, "to_pdf": 10, "from_printed": 3, "to_printed": 8},
            {"lesson_id": "ls2", "title": "درس ۲: زنگ علوم",
             "from_pdf": 11, "to_pdf": 16, "from_printed": 9, "to_printed": 14},
            {"lesson_id": "ls3", "title": "درس ۳: ایران من",
             "from_pdf": 22, "to_pdf": 30, "from_printed": 20, "to_printed": 28},
        ],
    }


def test_outline_rows_for_plan_slices_lessons_chapters_and_ranges():
    outline, scope = _outline(), _scope()

    whole = outline_rows_for_plan(outline, scope, {"source_kind": "book"})
    assert len(whole) == 2 and "فصل ۱" in whole[0]["raw_text"]

    one = outline_rows_for_plan(
        outline, scope, {"source_kind": "lesson", "source_number": 2})
    assert len(one) == 1 and "درس ۲" in one[0]["raw_text"]

    rng = outline_rows_for_plan(
        outline, scope, {"source_kind": "lesson", "range_from": 1, "range_to": 3})
    assert [r["unit_id"] for r in rng] == [
        "outline:primary_1405_303:ls1", "outline:primary_1405_303:ls2",
        "outline:primary_1405_303:ls3"]

    chapter = outline_rows_for_plan(
        outline, scope, {"source_kind": "chapter", "source_number": 1})
    assert len(chapter) == 1 and "درس ۲: زنگ علوم" in chapter[0]["raw_text"]

    assert outline_rows_for_plan(
        outline, scope, {"source_kind": "lesson", "source_number": 9}) == []


def test_book_overview_reply_returns_grounded_outline_text(monkeypatch):
    import ai.primary.outline as outline_mod

    monkeypatch.setattr(outline_mod, "outline_for_book", lambda rel, bid: _outline())
    tutor = PrimaryTutor()
    ans = tutor.book_overview_reply(
        _scope(), {"source_kind": "book"})
    assert isinstance(ans, Answer)
    assert ans.grounding_status == "grounded" and ans.billable
    assert "کتاب «فارسی» پایهٔ سوم" in ans.text
    assert "فصل ۱: محله‌ی ما" in ans.text
    assert ans.evidence["sources"][0]["source_kind"] == "outline"
    assert ans.evidence["sources"][0]["page_start"] == 2

    single = tutor.book_overview_reply(
        _scope(), {"source_kind": "lesson", "range_from": 1, "range_to": 2})
    assert "درس ۱" in single.text and "درس ۲" in single.text
    assert "درس ۳" not in single.text


def test_book_overview_reply_missing_outline_is_insufficient(monkeypatch):
    import ai.primary.outline as outline_mod

    monkeypatch.setattr(outline_mod, "outline_for_book", lambda rel, bid: {})
    ans = PrimaryTutor().book_overview_reply(_scope(), {"source_kind": "book"})
    assert ans.grounding_status == "insufficient"
    assert "در دسترس نیست" in ans.text
