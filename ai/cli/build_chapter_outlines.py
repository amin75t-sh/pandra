#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Build chapter outlines for the chapter-scope roadmap
(docs/superpowers/specs/2026-09-14-chapter-scope-roadmap-design.md).

Only books whose chunks carry real chapter labels (>= 90%) and chapters with page
ranges in the book config are considered. Nothing is written unless the chapter
passes every validation rule, and only with --write.

A single book's or chapter's failure never aborts the batch: it is recorded as a
BOOK_ERROR/CHAPTER_ERROR row and the run moves on, since a full run over many
books against a live gateway can take a long time and losing everything computed
so far to one bad chapter would be expensive. --report is written after every row
for the same reason (a crash or Ctrl-C must not discard already-computed rows).

Usage:
  python3 -m ai.cli.build_chapter_outlines --books physics_12 --model ag/gemini-3.8-flash-high
  python3 -m ai.cli.build_chapter_outlines --skip adabiat_11 adabiat_12 arabic_10 arabic_11 arabic_12 \
      --only-missing --report outline_report.json --write
"""
import argparse
import json
import sys

from ai.config import get_books_meta
from ai.outline.build import build_chapter_outline, chapter_label_coverage
from ai.outline.store import get_valid_outline, save_chapter_outline
from ai.outline.windows import load_chapter_pages, source_hash
import ai.rag.clients as clients

MIN_LABEL_COVERAGE = 0.9


def _write_report(report, path):
    """Best-effort durability: dump the whole report so far. Never lets a report
    write failure kill the run -- the console output and the rows already on
    disk from the previous call are more valuable than a hard stop here."""
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    except OSError as e:
        print(f"warning: could not write report to {path}: {type(e).__name__}: {e}", file=sys.stderr)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--books", nargs="+")
    ap.add_argument("--skip", nargs="*", default=[])
    ap.add_argument("--only-missing", action="store_true", help="skip chapters that already have a valid outline")
    ap.add_argument("--model", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    clients.MODEL_NAME = args.model or clients.OFFLINE_MODEL   # offline tool: never the product's model
    model = clients.MODEL_NAME

    def chat_fn(messages, max_tokens, temperature):
        # clients.chat defaults to a 120s timeout; a ~7k-token window on a thinking
        # model can take longer, which would reject healthy chapters as EXTRACT_FAILED
        return clients.chat(messages, max_tokens=max_tokens, temperature=temperature, timeout=300)

    report = []
    for bm in get_books_meta():
        bid = bm["book_id"]
        if (args.books and bid not in args.books) or bid in args.skip:
            continue
        chapters = [c for c in (bm.get("chapters") or []) if c.get("page_start") is not None]
        if not chapters:
            continue
        try:
            coverage = chapter_label_coverage(bid)
        except Exception as e:                                  # noqa: BLE001 - one bad book must not end the batch
            report.append({"book_id": bid, "status": "BOOK_ERROR", "error": f"{type(e).__name__}: {e}"})
            print(f"[{bid}] BOOK_ERROR {type(e).__name__}: {e}")
            _write_report(report, args.report)
            continue
        if coverage < MIN_LABEL_COVERAGE:
            report.append({"book_id": bid, "status": "BOOK_NOT_READY", "label_coverage": round(coverage, 3)})
            print(f"[{bid}] skipped: chapter label coverage {coverage:.0%}")
            _write_report(report, args.report)
            continue
        for ch in chapters:
            key = str(ch["chapter"])
            row = {"book_id": bid, "chapter": key, "title": ch["title"]}
            try:
                pages, ids = load_chapter_pages(bid, key)
                row["pages"] = len(pages)
                if not pages:
                    row["status"] = "NO_CHUNKS"
                elif args.only_missing and get_valid_outline(bid, key, source_hash(ids)):
                    row["status"] = "ALREADY_VALID"
                else:
                    outline, errors = build_chapter_outline(bm["book"], ch["title"], pages, ids, chat_fn, model)
                    row["errors"] = errors
                    row["sections"] = [(s["title"], s["page_start"], s["page_end"]) for s in outline["sections"]] \
                        if outline else []
                    row["status"] = "PASS" if outline and not errors else "REJECTED"
                    if row["status"] == "PASS" and args.write:
                        save_chapter_outline(bid, key, outline)
                        row["written"] = True
            except Exception as e:                               # noqa: BLE001 - one bad chapter must not end the batch
                row["status"] = "CHAPTER_ERROR"
                row["error"] = f"{type(e).__name__}: {e}"
            report.append(row)
            print(f"[{bid} ch{key}] {row['status']} pages={row.get('pages')} "
                  f"sections={len(row.get('sections', []))} {row.get('errors') or row.get('error') or ''}")
            _write_report(report, args.report)

    counts = {}
    for r in report:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("\n" + "  ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    _write_report(report, args.report)
    if not args.write:
        print("dry run -- nothing written. Re-run with --write to save PASS chapters.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
