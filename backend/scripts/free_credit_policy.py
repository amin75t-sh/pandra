#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Operator tool for the free-credit policy v2 (B1).

Run from the project root:

    python -m backend.scripts.free_credit_policy --report
    python -m backend.scripts.free_credit_policy --apply-monthly [--batch-size N] [--cursor ID]
    python -m backend.scripts.free_credit_policy --loop-monthly
    python -m backend.scripts.free_credit_policy --rollback-version [--apply]

`--report` is read-only. `--apply-monthly` runs one resumable batch; pass the
returned cursor back to continue. `--rollback-version` is a dry run unless
`--apply` is given, and writes compensating (negative) ledger rows only — it
never deletes history or rewrites balances wholesale.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone

from backend.app.database import SessionLocal
from backend.app.services.billing.free_credit_policy import (
    apply_free_plan_v2, apply_monthly_batch, migration_report,
    reverse_policy_grants, run_resumable_monthly_batch)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", action="store_true",
                    help="read-only pre-migration report")
    ap.add_argument("--apply-monthly", action="store_true",
                    help="run one catch-up batch (resumable via --cursor)")
    ap.add_argument("--loop-monthly", action="store_true",
                    help="keep running batches until done")
    ap.add_argument("--resumable", action="store_true",
                    help="run the cron batch loop using the saved DB cursor")
    ap.add_argument("--batch-size", type=int, default=None)
    ap.add_argument("--cursor", default=None)
    ap.add_argument("--as-of", default=None, help="UTC ISO instant for the batch")
    ap.add_argument("--apply-free-plan", action="store_true",
                    help="align the free plan row to 30/10 open gates (needs --apply to write)")
    ap.add_argument("--rollback-version", action="store_true",
                    help="compensating rollback of unspent policy grants")
    ap.add_argument("--version", default=None)
    ap.add_argument("--apply", action="store_true",
                    help="with --rollback-version: actually write compensating rows")
    args = ap.parse_args(argv)

    as_of = None
    if args.as_of:
        as_of = datetime.fromisoformat(args.as_of.replace("Z", "+00:00"))
        if as_of.tzinfo is not None:
            as_of = as_of.astimezone(timezone.utc).replace(tzinfo=None)

    db = SessionLocal()
    try:
        if args.report:
            print(json.dumps(migration_report(db, as_of=as_of),
                             ensure_ascii=False, indent=2))
            return 0
        if args.apply_free_plan:
            print(json.dumps(apply_free_plan_v2(db, dry_run=not args.apply),
                             ensure_ascii=False, indent=2))
            return 0
        if args.resumable:
            print(json.dumps(run_resumable_monthly_batch(db, as_of=as_of, batch_size=args.batch_size), ensure_ascii=False))
            return 0
        if args.apply_monthly or args.loop_monthly:
            cursor = args.cursor
            total = {"processed": 0, "monthly_grants": 0, "welcome_granted": 0,
                     "errors": 0}
            while True:
                summary = apply_monthly_batch(
                    db, as_of=as_of, batch_size=args.batch_size, cursor=cursor)
                for key in total:
                    total[key] += summary.get(key, 0)
                print(json.dumps(summary, ensure_ascii=False))
                cursor = summary.get("cursor")
                if not args.loop_monthly or summary.get("done"):
                    break
            print(json.dumps({"total": total, "cursor": cursor}, ensure_ascii=False))
            return 0 if total["errors"] == 0 else 2
        if args.rollback_version:
            result = reverse_policy_grants(
                db, version=args.version, dry_run=not args.apply)
            print(json.dumps(result, ensure_ascii=False))
            return 0
        ap.print_help()
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
