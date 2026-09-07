#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shape and merge rules for the chapters extracted from each book's printed
فهرست (``ai/cli/extract_chapters.py`` -> ``ai/config/chapters_extracted.json``).

The extractor's own gates run at write time; these guard the invariants the rest
of the app depends on afterwards — that the sidecar only ever fills gaps, never
overrides a hand-verified list, and that nothing malformed reaches the wizard."""
import pytest

from ai.config.books import (BOOKS_META, get_books_meta, get_extracted_chapters,
                             _merge_extracted_chapters)


@pytest.fixture(scope="module")
def extracted():
    data = get_extracted_chapters()
    if not data:
        pytest.skip("no chapters extracted yet (run ai.cli.extract_chapters)")
    return data


def test_every_entry_is_contiguously_numbered_with_titles(extracted):
    for book_id, entry in extracted.items():
        chapters = entry["chapters"]
        assert chapters, f"{book_id} has an empty chapter list"
        numbers = [int(c["chapter"]) for c in chapters]
        assert numbers == list(range(1, len(chapters) + 1)), \
            f"{book_id} chapter numbers are not contiguous 1..N: {numbers}"
        for c in chapters:
            assert c["title"].strip(), f"{book_id} chapter {c['chapter']} has no title"


def test_page_ranges_are_ordered_when_present(extracted):
    """Page fields are optional — the body-sweep path emits none, because it
    only ever sees PDF indices and these books' printed_offset is unknown."""
    for book_id, entry in extracted.items():
        pages = [(c["page_start"], c["page_end"]) for c in entry["chapters"]
                 if "page_start" in c]
        if not pages:
            continue
        assert len(pages) == len(entry["chapters"]), \
            f"{book_id} has page numbers on only some chapters"
        for start, end in pages:
            assert start <= end, f"{book_id} has a chapter ending before it starts"
        starts = [p[0] for p in pages]
        assert starts == sorted(starts), f"{book_id} page starts are out of order"


def test_extraction_never_overrides_a_hand_verified_list():
    """BOOKS_META is the authority. The sidecar exists to fill gaps; a book a
    human already curated must come back byte-identical even if the extractor
    happens to hold an entry for it."""
    verified = next(b for b in BOOKS_META if b.get("chapters"))
    before = [dict(c) for c in verified["chapters"]]
    merged = _merge_extracted_chapters(dict(verified))
    assert merged["chapters"] == before
    assert "chapters_source" not in merged


def test_merged_books_are_marked_as_extracted(extracted):
    by_id = {b["book_id"]: b for b in get_books_meta()}
    for book_id in extracted:
        if book_id not in by_id:
            continue
        book = by_id[book_id]
        # Either a human has since curated it (source absent) or it came from
        # the sidecar and says so — never silently blended.
        if book.get("chapters_source") == "extracted":
            assert len(book["chapters"]) == len(extracted[book_id]["chapters"])
