#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Load output/embeddings_ready.jsonl into the vector DB (ChromaDB).

  python3 load_vectordb.py            # load only chunks not already in the DB
  python3 load_vectordb.py --check    # report what is / isn't in the DB (no writes)
  python3 load_vectordb.py --force    # re-upsert everything (overwrite)
"""
import sys, json, os
from ai.vector_store import get_store

EMB = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "output", "embeddings_ready.jsonl")

def main():
    args = sys.argv[1:]
    check = "--check" in args
    force = "--force" in args

    rows = [json.loads(l) for l in open(EMB, encoding="utf-8")]
    ids = [r["id"] for r in rows]
    store = get_store()
    present = store.existing_ids(ids)
    missing = [r for r in rows if r["id"] not in present]

    print(f"embeddings file : {len(rows)} chunks")
    print(f"already in DB   : {len(present)}")
    print(f"missing from DB : {len(missing)}")
    print(f"collection holds: {store.count()} total")

    if check:                                   # report only, no writes
        if missing:
            print("\nmissing ids (first 10):")
            for r in missing[:10]:
                print(f"  - {r['id']}  (page {r['payload'].get('page_start')})")
            print("run without --check to load them.")
        else:
            print("\n✅ all chunks are in the vector DB.")
        return

    to_load = rows if force else missing
    if not to_load:
        print("\nnothing to load — DB is up to date. ✅")
        return
    store.upsert(ids=[r["id"] for r in to_load],
                 vectors=[r["vector"] for r in to_load],
                 payloads=[r["payload"] for r in to_load])
    print(f"\nloaded {len(to_load)} chunks -> collection now holds {store.count()}")

if __name__ == "__main__":
    main()
