#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from ai.outline.windows import ChapterPage
from ai.outline.validate import validate_outline, _found_ratio, _words

PAGES = [
    ChapterPage(10, "حرکت هماهنگ ساده دوره تناوب بسامد نوسانگر وزنه و فنر"),
    ChapterPage(11, "معادله مکان زمان دامنه نوسان سرعت بیشینه"),
    ChapterPage(13, "آونگ ساده طول آونگ شتاب گرانش دوره آونگ"),   # page 12 has no text chunks
    ChapterPage(14, "موج مکانیکی موج عرضی موج طولی طول موج"),
    ChapterPage(15, "تندی انتشار موج بسامد موج"),
]

# Page text for testing _found_ratio edge cases
PAGE_TEXT_FOR_RATIO_TEST = "حرکت هماهنگ ساده دوره تناوب بسامد نوسانگر وزنه و فنر"


def _s(key, title, a, b, concepts, prereq=None):
    return {"section_key": key, "title": title, "page_start": a, "page_end": b,
            "concepts": concepts, "prerequisite_section_keys": prereq or []}


def _good():
    return [_s("s1", "حرکت هماهنگ ساده", 10, 11, ["دوره تناوب", "بسامد", "دامنه نوسان"]),
            _s("s2", "آونگ ساده", 13, 13, ["طول آونگ", "شتاب گرانش"]),
            _s("s3", "موج مکانیکی", 14, 15, ["موج عرضی", "طول موج", "تندی انتشار"])]


def test_a_contiguous_grounded_outline_is_valid():
    """Page 12 has no chunks; s1 ending at 11 and s2 starting at 13 is contiguous."""
    assert validate_outline(_good(), PAGES) == []


def test_gap_between_sections_is_rejected():
    s = _good()
    s[2]["page_start"] = 15
    assert any(e.startswith("GAP_OR_OVERLAP:s3") for e in validate_outline(s, PAGES))


def test_uncovered_first_or_last_page_is_rejected():
    s = _good()
    s[0]["page_start"] = 11
    s[2]["page_end"] = 14
    errors = validate_outline(s, PAGES)
    assert any(e.startswith("COVERAGE_START") for e in errors)
    assert any(e.startswith("COVERAGE_END") for e in errors)


def test_title_not_found_in_its_own_pages_is_rejected():
    s = _good()
    s[1]["title"] = "انرژی هسته‌ای"                      # appears nowhere in pages 13-13
    assert "TITLE_NOT_IN_PAGES:s2" in validate_outline(s, PAGES)


def test_concepts_from_another_section_are_rejected():
    s = _good()
    s[1]["concepts"] = ["موج عرضی", "طول موج"]           # belong to s3's pages
    assert "CONCEPTS_NOT_IN_PAGES:s2" in validate_outline(s, PAGES)


def test_section_count_limits():
    assert any(e.startswith("SECTION_COUNT") for e in validate_outline(_good()[:2], PAGES))


def test_prerequisite_must_point_to_an_earlier_section():
    s = _good()
    s[0]["prerequisite_section_keys"] = ["s3"]
    assert "BAD_PREREQUISITE:s1->s3" in validate_outline(s, PAGES)


def test_range_on_a_page_with_no_text_is_rejected():
    s = _good()
    s[1]["page_start"] = 12
    assert any(e.startswith("PAGE_NOT_IN_CHAPTER:s2") for e in validate_outline(s, PAGES))


# Additional tests for _found_ratio precision (anti-hallucination gate)
def test_fabricated_word_straddling_two_words_is_not_found():
    """A word that only exists by concatenating adjacent real words must not be found."""
    # "گساده" = straddles "هماهنگ" + "ساده"; should be 0.0, not 1.0
    assert _found_ratio(["گساده"], PAGE_TEXT_FOR_RATIO_TEST) == 0.0


def test_concept_with_zwnj_joined_words_is_found():
    """ZWNJ-joined words in text should match when model writes them with normal spacing."""
    # "دوره تناوب" (space-separated) should match "دوره‌تناوب" (ZWNJ-joined) in text
    page_text_zwnj = "حرکت هماهنگ ساده دوره‌تناوب بسامد"
    assert _found_ratio(_words("دوره تناوب"), page_text_zwnj) == 1.0


def test_exact_two_word_phrase_with_space_is_found_joined():
    """Two adjacent words written with space in text should be found when written joined."""
    # Text has "حرکت هماهنگ" (space-separated); model says "حرکتهماهنگ" (joined)
    page_text_phrase = "حرکت هماهنگ ساده دوره تناوب"
    assert _found_ratio(["حرکتهماهنگ"], page_text_phrase) == 1.0


def test_genuinely_unrelated_word_is_not_found():
    """A word that doesn't appear anywhere in the text should have ratio 0.0."""
    assert _found_ratio(["انرژی"], PAGE_TEXT_FOR_RATIO_TEST) == 0.0
