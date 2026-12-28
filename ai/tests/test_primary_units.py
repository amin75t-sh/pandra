#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T04: subject-aware educational unit segmentation contract."""
from pathlib import Path

import pytest

from ai.primary.units import (
    find_units, ids, write_units_jsonl, read_units_jsonl,
)


class Book:
    def __init__(self, code="405", grade="4", subject_id="math", title="ریاضی"):
        self.code = code
        self.book_id = f"primary_1405_{code}"
        self.grade = grade
        self.subject_id = subject_id
        self.display_title = title
        self.academic_year = "1405-1406"
        self.sha256 = "a" * 64


def _block(text, y, *, order=0, heading=False, x0=0.1, x1=0.9):
    lines = [ln for ln in text.split("\n")]
    n = len(lines)
    h = 0.03
    line_boxes = []
    current = y
    for ln in lines:
        line_boxes.append({"text": ln, "bbox": [x0, current, x1, current + h], "size": 16 if heading else 11})
        current += h + 0.005
    return {
        "text": text, "lines": lines, "kind": "text",
        "bbox": [x0, y, x1, current], "column_id": "main",
        "reading_order": order, "direction": "rtl", "is_heading": heading,
        "font_size": 16 if heading else 11, "warnings": [], "errors": [],
        "line_boxes": line_boxes,
    }


def _page(book, pdf_page, blocks, printed_page=None, chapter_id=None, lesson_id=None):
    from ai.primary.pages import Page

    return Page(
        book_id=book.book_id, pdf_page=pdf_page,
        printed_page=pdf_page - 6 if printed_page is None else printed_page,
        chapter_id=chapter_id, lesson_id=lesson_id, status="content",
        reasons=[], method="text_pdf", review_status="auto", blocks=blocks,
        source_sha256=book.sha256,
    )


def _fake_printed(page, *a, **kw):
    return page


def test_primary_units_contract():
    from ai.primary.segment import segment

    book = Book()
    page42 = _page(book, 48, [
        _block("فرهنگ نوشتن", 0.05, order=0, heading=True),
        _block("1- کسر یعنی چه؟", 0.12, order=1),
        _block("2- عدد بالای کسر را چه می‌نامند؟ شکل زیر را ببینید.", 0.2, order=2),
        _block("تمرین", 0.35, order=3, heading=True),
        _block("1- شکل‌های زیر را رنگ کنید.", 0.42, order=4),
        _block("2- کدام شکل از نصف کوچک‌تر است؟", 0.5, order=5),
    ], printed_page=42)

    units = segment([page42], book)
    q2 = find_units(units, page=42, exercise_no="2")
    assert len(q2) == 2
    writing_q2 = [u for u in q2 if u.section == "فرهنگ نوشتن"][0]
    practice_q2 = [u for u in q2 if u.section == "تمرین"][0]
    assert writing_q2.parent_id != practice_q2.parent_id
    assert writing_q2.requires_visual is True   # «شکل زیر»
    assert practice_q2.requires_visual is True  # «شکل» + تمرین
    assert writing_q2.part is None

    # deterministic identifiers and hashes
    again = segment([page42], book)
    assert ids(again) == ids(units)
    assert [u.content_hash for u in again] == [u.content_hash for u in units]

    # every child has an existing parent in the same output
    by_id = {u.unit_id: u for u in units}
    for unit in units:
        if unit.parent_id is not None:
            assert unit.parent_id in by_id
            assert by_id[unit.parent_id].kind == "section"
        assert unit.book_id == "primary_1405_405"
        assert unit.grade == "4"
        assert unit.subject_id == "math"
        assert unit.academic_year == "1405-1406"
        assert unit.source_sha256 == book.sha256
        assert len(unit.content_hash) == 64
        assert isinstance(unit.spans, list) and unit.spans
        for span in unit.spans:
            assert span["pdf_page"] == 48
            assert span["printed_page"] == 42
            assert len(span["bbox"]) == 4
            assert all(0.0 <= v <= 1.0 for v in span["bbox"])
    # parent context carries children text
    parent = by_id[writing_q2.parent_id]
    assert "فرهنگ نوشتن" in parent.raw_text
    assert "کسر یعنی چه" in parent.raw_text


def test_science_experiment_and_thinking_station_have_separate_parents():
    from ai.primary.segment import segment

    book = Book(code="306", grade="3", subject_id="science", title="علوم تجربی")
    page51 = _page(book, 51, [
        _block("فعالیت", 0.05, order=0, heading=True),
        _block("دو بطری پلاستیکی خالی بردارید و در یکی آب بریزید.", 0.12, order=1),
        _block("در بطری بالایی قطره تشکیل می‌شود.", 0.2, order=2),
        _block("ایستگاه فکر", 0.4, order=3, heading=True),
        _block("چرا در بطری بالایی قطره تشکیل شد؟", 0.47, order=4),
    ], printed_page=51)

    units = segment([page51], book)
    experiment = [u for u in units if u.kind == "experiment"][0]
    thinking = [u for u in units if u.section == "ایستگاه فکر" and u.kind != "section"][0]
    assert experiment.parent_id != thinking.parent_id
    assert "قطره" in experiment.raw_text
    assert "قطره" in thinking.raw_text
    assert thinking.requires_visual is False


def test_multipart_question_stays_together_and_short_exercise_kept():
    from ai.primary.segment import segment

    book = Book()
    page = _page(book, 20, [
        _block("تمرین", 0.05, order=0, heading=True),
        _block("1- جاهای خالی را پر کنید.\nالف) ۲ + ۳ = __\nب) ۷ - ۴ = __", 0.12, order=1),
        _block("2- این چند است؟", 0.35, order=2),
    ], printed_page=14)
    units = segment([page], book)
    q1 = find_units(units, page=14, exercise_no="1")
    assert len(q1) == 1
    assert "الف" in q1[0].raw_text and "ب)" in q1[0].raw_text
    assert q1[0].kind == "exercise"
    q2 = find_units(units, page=14, exercise_no="2")
    assert len(q2) == 1
    assert "این چند است" in q2[0].raw_text  # short valid unit is not dropped


def test_two_page_narrative_joins_only_with_continuation_evidence():
    from ai.primary.segment import segment

    book = Book(code="503", grade="5", subject_id="farsi", title="فارسی")
    p1 = _page(book, 10, [
        _block("داستان", 0.05, order=0, heading=True),
        _block("روزی روزگاری مردی بود که", 0.12, order=1),
    ], printed_page=10)
    p2 = _page(book, 11, [
        _block("در کنار رودخانه زندگی می‌کرد و هر روز ماهی می‌گرفت.", 0.05, order=0),
    ], printed_page=11)
    units = segment([p1, p2], book)
    narratives = [u for u in units if u.kind != "section"]
    assert len(narratives) == 1
    assert narratives[0].raw_text.count("روزی روزگاری") == 1
    assert {s["pdf_page"] for s in narratives[0].spans} == {10, 11}

    # a finished sentence on page 1 starts a new unit on page 2
    p1b = _page(book, 10, [
        _block("داستان", 0.05, order=0, heading=True),
        _block("روزی روزگاری مردی بود.", 0.12, order=1),
    ], printed_page=10)
    units2 = segment([p1b, p2], book)
    narratives2 = [u for u in units2 if u.kind != "section"]
    assert len(narratives2) == 2


def test_poetry_preserves_lines_and_stays_as_poetry():
    from ai.primary.segment import segment

    book = Book(code="503", grade="5", subject_id="farsi", title="فارسی")
    page = _page(book, 12, [
        _block("بخوان و حفظ کن", 0.05, order=0, heading=True),
        _block("ای ایران ای مرز پرگهر\nای خاکت سرچشمه هنر", 0.12, order=1),
    ], printed_page=12)
    units = segment([page], book)
    poems = [u for u in units if u.kind != "section"]
    assert len(poems) == 1
    assert poems[0].kind == "poetry"
    assert "\n" in poems[0].raw_text


def test_long_text_ending_in_answer_splits_at_semantic_boundary():
    from ai.primary.segment import segment

    book = Book(code="607", grade="6", subject_id="social_studies", title="مطالعات اجتماعی")
    sentences = []
    for i in range(22):
        sentences.append(f"جمله شماره {i + 1} درباره تصمیم‌گیری در زندگی است و باید درست مصرف کنیم.")
    sentences.append("پاسخ: تصمیم درست آن است که به اندازه نیاز مصرف کنیم.")
    long_text = " ".join(sentences)
    assert len(long_text) > 1200
    page = _page(book, 30, [
        _block("مفهوم", 0.05, order=0, heading=True),
        _block(long_text, 0.12, order=1),
    ], printed_page=24)
    units = segment([page], book)
    children = [u for u in units if u.kind != "section"]
    assert len(children) >= 2
    assert len({u.parent_id for u in children}) == 1
    assert [u.part for u in children] == [str(i + 1) for i in range(len(children))]
    rebuilt = "".join(u.raw_text for u in children)
    assert rebuilt == long_text
    assert "پاسخ" in children[-1].raw_text
    # no unit is cut mid-word: each part starts/ends at word boundaries
    for child in children:
        assert child.raw_text.split()[0] in long_text
        assert child.raw_text.split()[-1] in long_text


def test_id_stability_when_early_text_changes():
    from ai.primary.segment import segment

    book = Book(code="503", grade="5", subject_id="farsi", title="فارسی")
    p1 = _page(book, 10, [
        _block("فصل اول", 0.05, order=0, heading=True),
        _block("متن آغازین صفحه اول.", 0.12, order=1),
    ], printed_page=10)
    p2 = _page(book, 11, [
        _block("تمرین", 0.05, order=0, heading=True),
        _block("1- تمرین صفحه دوم.", 0.12, order=1),
    ], printed_page=11)
    first = segment([p1, p2], book)
    changed_p1 = _page(book, 10, [
        _block("فصل اول", 0.05, order=0, heading=True),
        _block("متن آغازین تغییر کرد.", 0.12, order=1),
    ], printed_page=10)
    second = segment([changed_p1, p2], book)
    later_first = {u.unit_id for u in first if u.spans[0]["pdf_page"] == 11}
    later_second = {u.unit_id for u in second if u.spans[0]["pdf_page"] == 11}
    assert later_first and later_first == later_second


def test_content_hash_changes_with_text_and_figure_ids():
    from ai.primary.segment import segment

    book = Book(code="503", grade="5", subject_id="farsi", title="فارسی")
    p = _page(book, 10, [_block("داستان", 0.05, order=0, heading=True),
                         _block("یک متن کوتاه.", 0.12, order=1)], printed_page=10)
    u1 = [u for u in segment([p], book) if u.kind != "section"][0]
    p2 = _page(book, 10, [_block("داستان", 0.05, order=0, heading=True),
                          _block("یک متن دیگر.", 0.12, order=1)], printed_page=10)
    u2 = [u for u in segment([p2], book) if u.kind != "section"][0]
    assert u1.unit_id == u2.unit_id
    assert u1.content_hash != u2.content_hash


def test_units_jsonl_roundtrip(tmp_path):
    from ai.primary.segment import segment

    book = Book()
    page = _page(book, 20, [
        _block("تمرین", 0.05, order=0, heading=True),
        _block("1- سؤال اول.", 0.12, order=1),
    ], printed_page=14)
    units = segment([page], book)
    path = tmp_path / "units.jsonl"
    count = write_units_jsonl(units, path)
    rows = read_units_jsonl(path)
    assert count == len(units) == len(rows)
    assert rows[0]["unit_id"] == units[0].unit_id
    assert "spans" in rows[0] and "content_hash" in rows[0]
    required = {"unit_id", "parent_id", "book_id", "education_level", "academic_year",
                "grade", "subject_id", "chapter_id", "lesson_id", "section",
                "exercise_no", "part", "kind", "sequence", "pdf_page", "printed_page",
                "bbox", "spans", "figure_ids", "requires_visual", "raw_text",
                "search_text", "source_sha256", "content_hash", "method",
                "confidence", "review_status"}
    assert required <= set(rows[0])


def test_reordered_rtl_exercise_markers():
    """Real 405/48 extraction scrambles «١ــ»/«٢ــ» and leading fractions."""
    from ai.primary.segment import segment

    book = Book()
    page = _page(book, 48, [
        _block("فرهنگ نوشتن", 0.05, order=0, heading=True),
        _block("8      ١ــ کسر یعنی چه؟", 0.12, order=1),
        _block("کند؟ ٢ــ عدد بالای کسر (صورت) چیست؟", 0.24, order=2),
        _block("تمرین", 0.36, order=3, heading=True),
        _block("2 تر از ١ــ کدام شکل، کسر بزرگ", 0.44, order=4),
        _block("2 ٢ــ کدام شکل، کسر کوچک‌تر است؟", 0.56, order=5),
        _block("3 .آموز دارد دانش", 0.68, order=6),
    ], printed_page=42)
    units = segment([page], book)
    q2 = find_units(units, page=42, exercise_no="2")
    assert len(q2) == 2
    assert {u.section for u in q2} == {"فرهنگ نوشتن", "تمرین"}
    assert len({u.parent_id for u in q2}) == 2
    q1 = find_units(units, page=42, exercise_no="1")
    assert len(q1) == 2


def test_search_text_includes_chapter_and_lesson_titles():
    from ai.primary.segment import segment

    book = Book(code="507", grade="5", subject_id="social_studies",
                title="مطالعات اجتماعی")
    page = _page(book, 8, [_block("خوب گوش کنیم", 0.05, order=0, heading=True),
                           _block("وقتی کسی با ما صحبت می‌کند خوب گوش می‌دهیم.", 0.12, order=1)],
                 printed_page=2)
    page.chapter_id = "ch1"
    page.lesson_id = "ls1"
    units = [u for u in segment([page], book) if u.kind != "section"]
    assert units
    text = units[0].search_text
    assert "زندگی با دیگران" in text            # chapter title from map 507
    assert "من با دیگران ارتباط برقرار می‌کنم" in text  # lesson title from map 507
