#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Primary V2 offline/CLI entry point (`python3 -m ai.cli.primary_v2`).

Default mode is offline and free: no download, OCR, embedding or model call.
Remote work requires an explicit `--allow-remote --max-requests N`.
"""
import argparse
import json
import sys
from pathlib import Path

from ai.primary.catalog import inspect_catalog, load_catalog
from ai.primary.pages import scan_book, write_pages_jsonl
from ai.primary.paths import (
    PILOT_CODES, PRIMARY_BOOKS_ROOT, PRIMARY_OUTPUT_ROOT, safe_run_dir,
)


def _parse_codes(value: str):
    return [c.strip() for c in str(value).split(",") if c.strip()]


def cmd_inspect(args) -> int:
    codes = _parse_codes(args.codes) if args.codes else None
    report = inspect_catalog(Path(args.root), codes=codes)
    printable = {k: v for k, v in report.items() if k != "books"}
    printable["book_codes"] = [b["code"] for b in report["books"]]
    if args.json:
        print(json.dumps(printable, ensure_ascii=False, indent=2))
    else:
        print(f"academic_year={report['academic_year']} "
              f"books={report['totals']['books']} pages={report['totals']['pages']} "
              f"pilot={report['pilot']['books']}/{report['pilot']['pages']} "
              f"missing={report['missing_codes']}")
    return 0 if report["content_ready"] else 1


def cmd_scan(args) -> int:
    codes = _parse_codes(args.codes)
    catalog = load_catalog(Path(args.root), codes=codes)
    missing = [c for c in codes if c not in catalog]
    if missing:
        print(f"unknown/missing book codes: {missing}", file=sys.stderr)
        return 1
    out_dir = safe_run_dir("staging", args.run_id, Path(args.out_root))
    maps_dir = Path(args.maps_dir) if args.maps_dir else None

    def _pages():
        for code in codes:
            yield from scan_book(catalog[code], maps_dir=maps_dir)

    count = write_pages_jsonl(_pages(), out_dir / "pages.jsonl")
    summary = {"run_id": args.run_id, "books": len(codes), "pages": count,
               "output": str(out_dir / "pages.jsonl")}
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="primary_v2")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="validate the primary textbook catalog")
    p.add_argument("--codes", default="306,405,503,607")
    p.add_argument("--root", default=str(PRIMARY_BOOKS_ROOT))
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("scan", help="page ledger scan for selected books")
    p.add_argument("--codes", default="306,405,503,607")
    p.add_argument("--run-id", required=True)
    p.add_argument("--root", default=str(PRIMARY_BOOKS_ROOT))
    p.add_argument("--out-root", default=str(PRIMARY_OUTPUT_ROOT))
    p.add_argument("--maps-dir", default=None)
    p.set_defaults(func=cmd_scan)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
