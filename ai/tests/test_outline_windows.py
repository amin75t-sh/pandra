#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from ai.outline.windows import ChapterPage, build_windows, source_hash, order_page_chunks


def _pages(sizes, start=10):
    return [ChapterPage(start + i, "ا" * n) for i, n in enumerate(sizes)]


def test_windows_break_only_between_pages_and_respect_the_budget():
    pages = _pages([6000, 6000, 6000, 6000])           # 2.5 chars/token -> 17500 chars per window
    windows = build_windows(pages, max_tokens=7000)
    assert [[p.page for p in w] for w in windows] == [[10, 11], [12, 13]]


def test_a_single_oversized_page_gets_its_own_window():
    pages = _pages([100, 40000, 100])
    assert [[p.page for p in w] for w in build_windows(pages, max_tokens=7000)] == [[10], [11], [12]]


def test_pages_are_windowed_in_page_order_whatever_the_input_order():
    pages = list(reversed(_pages([10, 10, 10])))
    assert [p.page for w in build_windows(pages) for p in w] == [10, 11, 12]


def test_source_hash_ignores_order_but_changes_when_the_chapter_text_changes():
    assert source_hash(["b", "a"]) == source_hash(["a", "b"])
    assert source_hash(["a", "b"]) != source_hash(["a", "b", "c"])


def test_order_page_chunks_numeric_sort_by_trailing_integer():
    # OCR-style ids like x-p119-0, x-p119-10, x-p119-2, x-p119-1 should sort numerically by trailing int
    items = [("x-p119-0", "a"), ("x-p119-10", "k"), ("x-p119-2", "c"), ("x-p119-1", "b")]
    assert order_page_chunks(items) == ["a", "b", "c", "k"]


def test_order_page_chunks_handles_hp_and_df_style_ids():
    # Different OCR style ids like -hp-p120-3 and -df-p24-0 should also sort numerically
    items = [("-hp-p120-3", "d"), ("-hp-p120-0", "a"), ("-hp-p120-1", "b")]
    assert order_page_chunks(items) == ["a", "b", "d"]

    items2 = [("-df-p24-2", "c"), ("-df-p24-0", "a"), ("-df-p24-1", "b")]
    assert order_page_chunks(items2) == ["a", "b", "c"]


def test_order_page_chunks_mixed_id_styles_keeps_input_order():
    # If page has mixed id styles (e.g., md5-hash + ocr-style), keep input order
    items = [("phy12-54888d664f15742b", "x"), ("x-p5-1", "y")]
    assert order_page_chunks(items) == ["x", "y"]


def test_order_page_chunks_none_docs_become_empty_string():
    # None docs should become empty strings
    items = [("x-p10-0", "a"), ("x-p10-1", None)]
    assert order_page_chunks(items) == ["a", ""]
