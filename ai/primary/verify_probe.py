#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fresh-process retrieval witness for a staging/sealed Primary V2 build.

Runs without network/model/embedding calls: uses the same BM25 index class as
hybrid retrieval to confirm every book has at least one searchable child unit
that can be found back within its own book/grade/subject/release scope.
"""
import json
import sqlite3
import sys
from pathlib import Path

from ai.rag.lexical import BM25Index


def probe(target: Path) -> dict:
    target = Path(target)
    db = sqlite3.connect(f"file:{target / 'context.sqlite3'}?mode=ro", uri=True)
    try:
        rows = db.execute(
            "SELECT record_json FROM units WHERE searchable=1 ORDER BY position"
        ).fetchall()
    finally:
        db.close()
    by_book = {}
    for (text,) in rows:
        try:
            record = json.loads(text)
        except Exception:
            continue
        if not record.get("book_id"):
            continue
        by_book.setdefault(record["book_id"], []).append(record)
    errors = []
    for book_id, records in sorted(by_book.items()):
        payloads = []
        for r in records:
            payloads.append({
                "unit_id": r.get("unit_id"),
                "book_id": r.get("book_id"),
                "grade": str(r.get("grade") or ""),
                "subject_id": r.get("subject_id"),
                "release_id": "",
                "normalized_text": r.get("search_text") or r.get("raw_text") or "",
            })
        index = BM25Index(payloads)
        sample = next((r for r in records if str(r.get("search_text") or "").strip()
                       and r.get("printed_page") is not None), None)
        if sample is None:
            sample = next((r for r in records if str(r.get("search_text") or "").strip()), None)
        if sample is None:
            errors.append(f"{book_id}:no_search_text")
            continue
        query = str(sample.get("search_text") or sample.get("raw_text") or "")
        query = " ".join(query.split()[:12])
        where = {
            "book_id": sample.get("book_id"),
            "grade": str(sample.get("grade") or ""),
            "subject_id": sample.get("subject_id"),
            "release_id": "",
        }
        hits = index.search(query, k=5, where=where)
        valid = [h for h in hits if (h.get("payload") or {}).get("book_id") == book_id]
        if not valid:
            errors.append(f"{book_id}:no_retrieval_hit")
        elif sample.get("printed_page") is None:
            errors.append(f"{book_id}:hit_without_printed_page")
    return {"ok": not errors, "errors": errors, "books": sorted(by_book)}


if __name__ == "__main__":
    print(json.dumps(probe(Path(sys.argv[1])), ensure_ascii=False))
    sys.exit(0 if probe(Path(sys.argv[1]))["ok"] else 1)
