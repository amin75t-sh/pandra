#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Chapter pages -> windows -> model proposals -> merged outline -> validation."""
from datetime import datetime, timezone

from ai.outline.extract import extract_window
from ai.outline.merge import merge_window_sections
from ai.outline.validate import validate_outline
from ai.outline.windows import build_windows, source_hash

REAL_CHAPTER_EXCLUDED = (None, "", "unknown", "front_matter")


def build_chapter_outline(book_title, chapter_title, pages, chunk_ids, chat_fn, model):
    proposals = []
    for window in build_windows(pages):
        try:
            proposals.append(extract_window(book_title, chapter_title, window, chat_fn))
        except Exception as e:                               # noqa: BLE001 - reported per chapter
            return None, [f"EXTRACT_FAILED:{type(e).__name__}"]
    sections = merge_window_sections(proposals, pages)
    outline = {"source_hash": source_hash(chunk_ids),
               "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "model": model, "sections": sections}
    return outline, validate_outline(sections, pages)


def chapter_label_coverage(book_id):
    from ai.config import get_book_meta, get_collection_for_subject
    from ai.index.vector_store import get_store

    bm = get_book_meta(book_id=book_id)
    metas = get_store(get_collection_for_subject(bm["subject"])).col.get(
        where={"book_id": book_id}, include=["metadatas"])["metadatas"]
    if not metas:
        return 0.0
    return sum(1 for m in metas if m.get("chapter") not in REAL_CHAPTER_EXCLUDED) / len(metas)
