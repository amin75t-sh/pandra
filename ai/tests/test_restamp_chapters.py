#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Re-stamping chapter metadata onto already-embedded chunks.

Books whose chapter table was filled in after ingestion (chapters_extracted.json)
still carry chapter="unknown" on every chunk, which makes them unreachable by any
chapter-pinned retrieval. These tests pin down the pure mapping the re-stamp
applies to each stored copy of a chunk's metadata."""
from ai.cli.restamp_chapters import restamp_payload

BOOK = {
    "book_id": "religion_12",
    "printed_offset": 6,                      # pdf page 16 == printed page 10
    "chapters": [
        {"chapter": "1", "title": "هستی‌بخش", "page_start": 10, "page_end": 21},
        {"chapter": "2", "title": "یگانهٔ بی‌همتا", "page_start": 22, "page_end": 35},
    ],
}


def _chunk(pdf_page, book_id="religion_12", chapter="unknown"):
    return {"book_id": book_id, "page_start": pdf_page, "page_end": pdf_page,
            "chapter": chapter, "chapter_title": ""}


def test_pdf_page_maps_through_offset_to_its_chapter():
    """Ignoring printed_offset would stamp pdf page 28 (printed 22) as chapter 1."""
    p = _chunk(28)
    assert restamp_payload(p, BOOK) is True
    assert (p["chapter"], p["chapter_title"]) == ("2", "یگانهٔ بی‌همتا")


def test_page_before_first_chapter_is_front_matter_not_chapter_one():
    p = _chunk(3)                               # printed -3: cover / فهرست
    restamp_payload(p, BOOK)
    assert p["chapter"] == "front_matter"


def test_other_books_chunks_are_left_alone():
    p = _chunk(28, book_id="religion_11")
    assert restamp_payload(p, BOOK) is False
    assert p["chapter"] == "unknown"


def test_second_run_reports_no_change():
    """The script reports how many rows it changed; a re-run must report 0 so a
    partial failure can be resumed without double-counting."""
    p = _chunk(16)
    assert restamp_payload(p, BOOK) is True
    assert restamp_payload(p, BOOK) is False
    assert p["chapter"] == "1"


def test_unknown_offset_refuses_to_guess():
    """No verified offset must never silently become offset 0."""
    p = _chunk(16)
    assert restamp_payload(p, {**BOOK, "printed_offset": None}) is False
    assert p["chapter"] == "unknown"
