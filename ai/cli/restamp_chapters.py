#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Re-stamp chapter metadata onto already-embedded chunks.

Why this exists: ``extract_chapters.py`` filled chapter tables into
``ai/config/chapters_extracted.json`` for books ingested without one, which made
them selectable in the adaptive-learning wizard. But the chunks themselves were
stamped at ingestion time, when no chapter table existed, so every one of them
still says ``chapter: "unknown"`` -- and a chapter-pinned retrieval can never
reach them.

Chapter is derived purely from ``page_start`` + the book's ``printed_offset`` +
its chapter table (``ai.ingest.chunking._chapter_for``), so nothing needs to be
re-extracted or re-embedded. Only metadata changes, in every place a chunk's
metadata is stored -- all four must agree, or the next loader run silently
restores the old value:

  1. output/books/<book_id>/chunks_clean.jsonl   (per-book)
  2. output/chunks_clean.jsonl                  (combined)
  3. output/embeddings_ready.jsonl              (payload; load_vectordb reads this)
  4. the subject's Chroma collection            (what retrieval actually queries)

``printed_offset`` is read from ``ai/config/books.py`` and must be set there first.
A book with no verified offset is refused, never treated as offset 0.

Usage:
  python3 -m ai.cli.restamp_chapters religion_11 art_11            # dry run (default)
  python3 -m ai.cli.restamp_chapters religion_11 art_11 --write
"""
import argparse
import json
import os
import sys
from collections import Counter

from ai.config import OUTPUT_DIR, get_book_meta, get_collection_for_subject
from ai.ingest.chunking import _chapter_for

BOOKS_OUT = os.path.join(OUTPUT_DIR, "books")
COMBINED = os.path.join(OUTPUT_DIR, "chunks_clean.jsonl")
EMBEDDINGS = os.path.join(OUTPUT_DIR, "embeddings_ready.jsonl")


def restamp_payload(payload: dict, book_meta: dict) -> bool:
    """Set chapter/chapter_title on one chunk's metadata in place.
    Returns whether anything changed."""
    if payload.get("book_id") != book_meta.get("book_id"):
        return False
    if book_meta.get("printed_offset") is None or not book_meta.get("chapters"):
        return False
    page = payload.get("page_start")
    if not isinstance(page, int) or page <= 0:
        return False
    chapter, title = _chapter_for(page, book_meta["printed_offset"], book_meta["chapters"])
    if (payload.get("chapter"), payload.get("chapter_title")) == (chapter, title):
        return False
    payload["chapter"], payload["chapter_title"] = chapter, title
    return True


def _rewrite_jsonl(path: str, books: dict, payload_of, write: bool,
                   restamp=None) -> Counter:
    """Stream a jsonl file, re-stamping rows of the given books. Atomic replace.

    `restamp(payload, book_meta) -> bool` defaults to this module's chapter
    re-stamp; `restamp_source` passes its own so both tools share one file walk."""
    restamp = restamp or restamp_payload
    changed = Counter()
    if not os.path.exists(path):
        return changed
    tmp = path + ".restamp.tmp"
    with open(path, encoding="utf-8") as src, \
            (open(tmp, "w", encoding="utf-8") if write else open(os.devnull, "w")) as dst:
        for line in src:
            row = json.loads(line) if line.strip() else None
            if row is not None:
                payload = payload_of(row)
                meta = books.get(payload.get("book_id"))
                if meta and restamp(payload, meta):
                    changed[payload["book_id"]] += 1
                    line = json.dumps(row, ensure_ascii=False) + "\n"
            dst.write(line)
    if write:
        os.replace(tmp, path)
    return changed


def _restamp_chroma(meta: dict, write: bool) -> int:
    from ai.index.vector_store import get_store
    store = get_store(get_collection_for_subject(meta["subject"]))
    got = store.col.get(where={"book_id": meta["book_id"]}, include=["metadatas"])
    ids, metas = [], []
    for cid, md in zip(got["ids"], got["metadatas"]):
        md = dict(md)
        if restamp_payload(md, meta):
            ids.append(cid)
            metas.append(md)
    if write:
        for i in range(0, len(ids), 256):
            store.col.update(ids=ids[i:i + 256], metadatas=metas[i:i + 256])
    return len(ids)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("books", nargs="+")
    ap.add_argument("--write", action="store_true", help="apply changes (default: dry run)")
    args = ap.parse_args()

    books = {}
    for bid in args.books:
        meta = get_book_meta(book_id=bid)
        if meta.get("book_id") != bid:
            print(f"[{bid}] unknown book id -- skipped")
            continue
        if meta.get("printed_offset") is None:
            print(f"[{bid}] printed_offset is not set in ai/config/books.py -- refused")
            continue
        if not meta.get("chapters") or any(c.get("page_start") is None for c in meta["chapters"]):
            print(f"[{bid}] chapter table has no page ranges -- refused")
            continue
        books[bid] = meta
    if not books:
        return 1

    mode = "WRITE" if args.write else "DRY RUN"
    print(f"{mode}: {', '.join(books)}")
    per_book = Counter()
    for bid in books:
        per_book += _rewrite_jsonl(os.path.join(BOOKS_OUT, bid, "chunks_clean.jsonl"),
                                   books, lambda r: r, args.write)
    combined = _rewrite_jsonl(COMBINED, books, lambda r: r, args.write)
    embeddings = _rewrite_jsonl(EMBEDDINGS, books, lambda r: r.get("payload") or {}, args.write)
    for bid, meta in books.items():
        chroma = _restamp_chroma(meta, args.write)
        print(f"[{bid}] offset={meta['printed_offset']}  per-book={per_book[bid]}  "
              f"combined={combined[bid]}  embeddings={embeddings[bid]}  chroma={chroma}")
    if not args.write:
        print("dry run -- nothing written. Re-run with --write to apply.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
