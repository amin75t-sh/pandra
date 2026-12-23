#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CLI for the read-only A1/A2 activation report.

Run from the project root:

    python -m backend.scripts.activation_report \
        --start 2026-11-01T00:00:00 --end 2026-12-19T00:00:00 \
        --data-cutoff 2026-12-20T00:00:00 [--causes] [--json]

The report only SELECTs and never changes credit or sends anything.
"""
from __future__ import annotations

import argparse
import json

from backend.app.database import SessionLocal
from backend.app.services.analytics.activation_report import (
    build_activation_report, render_text)
from backend.app.services.analytics.cause_report import (
    build_cause_report, feedback_summary)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", required=True, help="UTC ISO start (inclusive)")
    ap.add_argument("--end", required=True, help="UTC ISO end (exclusive)")
    ap.add_argument("--data-cutoff", dest="data_cutoff", default=None,
                    help="UTC ISO instant; no message/event after it is read")
    ap.add_argument("--causes", action="store_true",
                    help="include the A2 cause hypotheses")
    ap.add_argument("--json", action="store_true", help="print full JSON")
    args = ap.parse_args(argv)

    db = SessionLocal()
    try:
        report = build_activation_report(
            db, args.start, args.end, data_cutoff=args.data_cutoff)
        if args.causes:
            report["causes"] = build_cause_report(
                report, feedback=feedback_summary(db))
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(render_text(report))
            if args.causes:
                causes = report["causes"]
                print("\n--- تحلیل علت (A2) ---")
                for row in causes["hypotheses"]:
                    if row["affected_users"]:
                        print(f"- {row['group']} ({row['affected_users']}): "
                              f"{row['interpretation_fa']} => {row['proposed_change_fa']}")
                if causes.get("selected_first_change"):
                    sel = causes["selected_first_change"]
                    print(f"اولین تغییر پیشنهادی: {sel['group']} — {sel['proposed_change_fa']}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
