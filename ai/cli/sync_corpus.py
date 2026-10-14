#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bring the combined corpus files and Chroma back in line with the per-book files
after any operation that replaces chunk ids (OCR splice, re-chunk).

The per-book ``output/books/<book_id>/chunks_clean.jsonl`` files are the source of
truth. ``prepare_embeddings.py`` and ``load_vectordb.py`` only ever ADD ids, so
without this step the replaced chunks live on: their rows stay in
``embeddings_ready.jsonl`` and their vectors stay in Chroma, where retrieval keeps
serving the old (damaged) text -- and a later non-force load re-inserts anything
pruned by hand.

A re-OCR that keeps a chunk's id but changes its text (same page, same seq)
is just as stale: prepare_embeddings skips an id it has already embedded, so
the old vector would keep serving the old text. Rows whose stored text no
longer matches the per-book file are dropped too.

Steps (dry run unless --write):
  1. rebuild output/chunks_clean.jsonl from the per-book files
  2. drop embeddings_ready.jsonl rows whose id is no longer in it, or whose
     text differs from it
  3. delete those ids from their Chroma collections
Then embed + load the new ids:
  python3 -m ai.cli.prepare_embeddings && python3 -m ai.cli.load_vectordb
  python3 -m ai.cli.load_vectordb --check      # file == in_db == holds

Usage:
  python3 -m ai.cli.sync_corpus            # report only
  python3 -m ai.cli.sync_corpus --write
"""
import argparse
import json
import os
import sys
from collections import defaultdict

from ai.config import OUTPUT_DIR, get_books_meta, get_collection_for_subject

BOOKS_OUT = os.path.join(OUTPUT_DIR, "books")
COMBINED = os.path.join(OUTPUT_DIR, "chunks_clean.jsonl")
EMBEDDINGS = os.path.join(OUTPUT_DIR, "embeddings_ready.jsonl")


def prune_jsonl_lines(lines, keep_ids, texts=None):
    """Split jsonl lines into (kept lines, dropped ids).

    A row is dropped when its id left `keep_ids`, or -- given `texts`
    ({id: normalized_text} of the current chunks) -- when its payload text
    is no longer that chunk's text."""
    kept, dropped = [], []
    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        cid = row["id"]
        changed = (texts is not None and cid in texts and
                   (row.get("payload") or {}).get("normalized_text") != texts[cid])
        if cid in keep_ids and not changed:
            kept.append(line if line.endswith("\n") else line + "\n")
        else:
            dropped.append(cid)
    return kept, dropped


def _per_book_lines():
    for b in get_books_meta():
        p = os.path.join(BOOKS_OUT, b["book_id"], "chunks_clean.jsonl")
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                if line.strip():
                    yield line if line.endswith("\n") else line + "\n"


def _atomic_write(path, lines):
    tmp = path + ".sync.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(lines)
    os.replace(tmp, path)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="apply (default: dry run)")
    args = ap.parse_args()

    combined = list(_per_book_lines())
    texts = {}
    for l in combined:
        r = json.loads(l)
        texts[r["id"]] = r.get("normalized_text")
    keep = set(texts)
    old_combined = {json.loads(l)["id"] for l in open(COMBINED, encoding="utf-8") if l.strip()} \
        if os.path.exists(COMBINED) else set()
    emb_lines = open(EMBEDDINGS, encoding="utf-8").readlines() if os.path.exists(EMBEDDINGS) else []
    emb_kept, stale = prune_jsonl_lines(emb_lines, keep, texts)
    embedded = {json.loads(l)["id"] for l in emb_kept}

    stale_set = set(stale)
    stale_rows = {}
    for line in emb_lines:
        if line.strip():
            r = json.loads(line)
            if r["id"] in stale_set:
                stale_rows[r["id"]] = (r.get("payload") or {}).get("subject")
    by_coll = defaultdict(list)
    for cid, subject in stale_rows.items():
        by_coll[get_collection_for_subject(subject)].append(cid)

    print(f"per-book chunks        : {len(combined)}")
    print(f"combined file          : {len(old_combined)} ids "
          f"(+{len(keep - old_combined)} new, -{len(old_combined - keep)} removed)")
    changed = sum(1 for cid in stale if cid in keep)
    print(f"embeddings_ready stale : {len(stale)} ({changed} with changed text)   "
          f"still to embed afterwards: {len(keep - embedded)}")
    for coll, ids in sorted(by_coll.items()):
        print(f"  chroma {coll}: delete {len(ids)}")

    if not args.write:
        print("dry run -- nothing written. Re-run with --write to apply.")
        return 0

    _atomic_write(COMBINED, combined)
    _atomic_write(EMBEDDINGS, emb_kept)
    from ai.index.vector_store import get_store
    for coll, ids in by_coll.items():
        store = get_store(coll)
        present = store.existing_ids(ids)
        if present:
            store.col.delete(ids=list(present))
        print(f"  chroma {coll}: deleted {len(present)}")
    print("done. Next: python3 -m ai.cli.prepare_embeddings && python3 -m ai.cli.load_vectordb")
    return 0


if __name__ == "__main__":
    sys.exit(main())
