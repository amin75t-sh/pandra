#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Chapter text as ordered pages, and the windows an outline is extracted from.

A chapter runs from 42 to ~36k tokens; one model call over all of it is costly
and degrades quality, so the chapter is read in ~7k-token windows that only
break between pages."""
import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass

CHARS_PER_TOKEN = 2.5
CHUNK_ID_PAGE_PATTERN = re.compile(r'-p\d+-(\d+)$')


@dataclass(frozen=True)
class ChapterPage:
    page: int      # the stored chunk page_start (printed page in گاج books, pdf page elsewhere)
    text: str


def build_windows(pages, max_tokens=7000):
    max_chars = int(max_tokens * CHARS_PER_TOKEN)
    windows, current, size = [], [], 0
    for p in sorted(pages, key=lambda p: p.page):
        if current and size + len(p.text) > max_chars:
            windows.append(current)
            current, size = [], 0
        current.append(p)
        size += len(p.text)
    if current:
        windows.append(current)
    return windows


def source_hash(chunk_ids):
    """Identity of the chapter text an outline was built from; any re-chunk,
    OCR splice or chapter re-stamp changes it and invalidates the outline."""
    return hashlib.sha1("\n".join(sorted(chunk_ids)).encode("utf-8")).hexdigest()


def order_page_chunks(items: list[tuple[str, str]]) -> list[str]:
    """Order chunks within a single page by their numeric suffix if all match the pattern.

    OCR-style chunk ids like 'x-p119-0', 'x-p119-10', 'x-p119-2' end with a trailing
    integer. String sorting would give 0,1,10,2,... instead of the correct 0,1,2,...,10.

    Args:
        items: List of (chunk_id, doc_text) tuples for one page, in Chroma's returned order.

    Returns:
        List of doc strings ordered by trailing integer if ALL ids match the pattern;
        otherwise returns docs in input order. None docs become empty strings.
    """
    # Check if all chunk_ids match the pattern
    matches = [CHUNK_ID_PAGE_PATTERN.search(cid) for cid, _ in items]

    if all(matches):
        # All ids match the pattern; sort by trailing integer
        def sort_key(item_and_match):
            item, match = item_and_match
            return int(match.group(1))

        sorted_items = sorted(zip(items, matches), key=sort_key)
        return [doc or "" for (cid, doc), _ in sorted_items]
    else:
        # Mixed or no matches; keep input order
        return [doc or "" for _, doc in items]


def load_chapter_pages(book_id, chapter):
    from ai.config import get_book_meta, get_collection_for_subject
    from ai.index.vector_store import get_store

    bm = get_book_meta(book_id=book_id)
    store = get_store(get_collection_for_subject(bm["subject"]))
    got = store.col.get(where={"$and": [{"book_id": book_id}, {"chapter": str(chapter)}]},
                        include=["documents", "metadatas"])
    by_page = defaultdict(list)
    for cid, doc, md in zip(got["ids"], got["documents"], got["metadatas"]):
        by_page[int(md["page_start"])].append((cid, doc))
    pages = [ChapterPage(page, "\n".join(order_page_chunks(items)))
             for page, items in sorted(by_page.items())]
    return pages, list(got["ids"])
