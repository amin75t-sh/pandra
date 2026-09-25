#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Re-stamp source-authority metadata onto already-embedded chunks.

Why this exists (RAG-004): the two گاج «فرمول بیست» فارسی guides (adabiat_11,
adabiat_12) were ingested with ``is_official=True`` and the ministry books' own
display names («فارسی ۲», «فارسی ۳»). Fixing ``ai/config/books.py`` does not fix
the chunks: they were stamped at ingestion. This copies the book's CURRENT
authority fields onto every stored copy of its chunks:

    book, source_kind, is_official, authority_rank

Nothing is re-extracted or re-embedded. Every place a chunk's metadata lives is
rewritten, for the same reason as ``restamp_chapters`` — any copy left behind is
restored by the next loader run:

  1. output/books/<book_id>/chunks_clean.jsonl   (per-book)
  2. output/chunks_clean.jsonl                  (combined)
  3. output/embeddings_ready.jsonl              (payload; load_vectordb reads this)
  4. the subject's Chroma collection            (what retrieval actually queries)

After --write, RESTART the backend: the in-process BM25 index is rebuilt only
when a collection's document count changes (RAG-009), and an in-place metadata
update does not change it, so a running worker keeps serving the old labels on
its lexical hits until it restarts.

Usage:
  python3 -m ai.cli.restamp_source adabiat_11 adabiat_12            # dry run (default)
  python3 -m ai.cli.restamp_source adabiat_11 adabiat_12 --write
"""
import argparse
import os
import sys

from ai.cli.restamp_chapters import BOOKS_OUT, COMBINED, EMBEDDINGS
from ai.cli.restamp_chapters import _rewrite_jsonl as _walk
from ai.config import get_book_meta, get_collection_for_subject

FIELDS = ("book", "source_kind", "is_official", "authority_rank")


def restamp_payload(payload: dict, book_meta: dict) -> bool:
    """Copy the book's authority fields onto one chunk's metadata in place.
    Returns whether anything changed."""
    if payload.get("book_id") != book_meta.get("book_id"):
        return False
    changed = False
    for field in FIELDS:
        if field in book_meta and payload.get(field) != book_meta[field]:
            payload[field] = book_meta[field]
            changed = True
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


def _rewrite_jsonl(path, books, payload_of, write):
    """restamp_chapters' file walk (streaming, atomic replace) with this module's
    re-stamp, so the two tools cannot drift apart on file handling."""
    return _walk(path, books, payload_of, write, restamp=restamp_payload)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("books", nargs="+")
    ap.add_argument("--write", action="store_true", help="apply changes (default: dry run)")
    args = ap.parse_args()

    books = {}
    for bid in args.books:
        meta = get_book_meta(book_id=bid)
        if meta.get("book_id") != bid:
            print(f"[{bid}] unknown book id -- skipped")
            continue
        books[bid] = meta
    if not books:
        return 1

    print(f"{'WRITE' if args.write else 'DRY RUN'}: {', '.join(books)}")
    per_book = {}
    for bid in books:
        per_book.update(_rewrite_jsonl(os.path.join(BOOKS_OUT, bid, "chunks_clean.jsonl"),
                                       books, lambda r: r, args.write))
    combined = _rewrite_jsonl(COMBINED, books, lambda r: r, args.write)
    embeddings = _rewrite_jsonl(EMBEDDINGS, books, lambda r: r.get("payload") or {}, args.write)
    for bid, meta in books.items():
        chroma = _restamp_chroma(meta, args.write)
        print(f"[{bid}] -> book={meta['book']!r} official={meta['is_official']}  "
              f"per-book={per_book.get(bid, 0)}  combined={combined[bid]}  "
              f"embeddings={embeddings[bid]}  chroma={chroma}")
    if args.write:
        print("done. Restart the backend so BM25 drops its cached payloads.")
    else:
        print("dry run -- nothing written. Re-run with --write to apply.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
