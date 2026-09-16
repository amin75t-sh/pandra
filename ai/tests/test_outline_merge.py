#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from ai.outline.windows import ChapterPage
from ai.outline.merge import merge_window_sections

PAGES = [ChapterPage(p, "متن " * 300) for p in (10, 11, 12, 14, 15, 16)]


def _w(title, a, b, concepts=("مفهوم",)):
    return {"title": title, "page_start": a, "page_end": b, "concepts": list(concepts)}


def test_sections_become_contiguous_over_existing_pages_and_cover_the_chapter():
    out = merge_window_sections([[_w("الف", 11, 11), _w("ب", 14, 14)], [_w("ج", 16, 16)]], PAGES)
    assert [(s["section_key"], s["page_start"], s["page_end"]) for s in out] == \
        [("s1", 10, 12), ("s2", 14, 15), ("s3", 16, 16)]
    assert all(s["prerequisite_section_keys"] == [] for s in out)


def test_a_section_split_across_a_window_boundary_is_joined():
    out = merge_window_sections(
        [[_w("الف", 10, 11), _w("ب", 12, 12, ["یک"])], [_w("ب", 14, 14, ["دو"]), _w("ج", 15, 16)]], PAGES)
    assert [s["title"] for s in out] == ["الف", "ب", "ج"]
    assert out[1]["concepts"] == ["یک", "دو"]


def test_a_tiny_section_is_folded_into_the_previous_one():
    pages = [ChapterPage(10, "متن " * 300), ChapterPage(11, "کوتاه"), ChapterPage(12, "متن " * 300)]
    out = merge_window_sections([[_w("الف", 10, 10), _w("ریز", 11, 11, ["x"]), _w("ب", 12, 12)]], pages)
    assert [(s["title"], s["page_start"], s["page_end"]) for s in out] == [("الف", 10, 11), ("ب", 12, 12)]


def test_sections_starting_on_a_page_outside_the_chapter_are_dropped():
    out = merge_window_sections([[_w("الف", 10, 12), _w("خیالی", 13, 13), _w("ب", 14, 16)]], PAGES)
    assert [s["title"] for s in out] == ["الف", "ب"]
