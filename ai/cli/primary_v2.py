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

from ai.primary.catalog import inspect_catalog
from ai.primary.paths import PRIMARY_BOOKS_ROOT, PRIMARY_OUTPUT_ROOT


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="primary_v2")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="validate the primary textbook catalog")
    p.add_argument("--codes", default="306,405,503,607")
    p.add_argument("--root", default=str(PRIMARY_BOOKS_ROOT))
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_inspect)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
