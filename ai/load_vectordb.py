#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Load output/embeddings_ready.jsonl into the vector DB (ChromaDB).

  python3 load_vectordb.py            # load only chunks not already in the DB
  python3 load_vectordb.py --check    # report what is / isn't in the DB (no writes)
  python3 load_vectordb.py --force    # re-upsert everything (overwrite)
"""
import sys, json, os
from collections import defaultdict
from ai.vector_store import get_store, COLLECTION
from ai.config import get_collection_for_subject

EMB = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "output", "embeddings_ready.jsonl")

def _collection_of(row):
    """Route a chunk to its subject's collection (chemistry_books, math_books, ...)."""
    subj = (row.get("payload") or {}).get("subject")
    return get_collection_for_subject(subj) or COLLECTION

def main():
    args = sys.argv[1:]
    check = "--check" in args
    force = "--force" in args

    rows = [json.loads(l) for l in open(EMB, encoding="utf-8")]
    by_coll = defaultdict(list)
    for r in rows:
        by_coll[_collection_of(r)].append(r)

    print(f"embeddings file : {len(rows)} chunks across {len(by_coll)} collection(s)")
    for coll in sorted(by_coll):
        crows = by_coll[coll]
        store = get_store(coll)
        present = store.existing_ids([r["id"] for r in crows])
        missing = [r for r in crows if r["id"] not in present]
        print(f"\n[{coll}] file={len(crows)} in_db={len(present)} "
              f"missing={len(missing)} holds={store.count()}")

        if check:
            if missing:
                for r in missing[:5]:
                    print(f"   - {r['id']} (p{r['payload'].get('page_start')})")
            else:
                print("   ✅ all present")
            continue

        to_load = crows if force else missing
        if not to_load:
            print("   nothing to load — up to date ✅")
            continue
        store.upsert(ids=[r["id"] for r in to_load],
                     vectors=[r["vector"] for r in to_load],
                     payloads=[r["payload"] for r in to_load])
        print(f"   loaded {len(to_load)} -> collection now holds {store.count()}")

if __name__ == "__main__":
    main()
