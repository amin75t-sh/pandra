#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Create the six bamboo plans and the two missing bamboo prices.

Additive and safe to re-run: a dry run by default, existing rows (plan or
price) are left exactly as they are, new plans are created ARCHIVED so
nobody can buy them yet, and the free plan and the credit packs are never
touched.

Run from the PROJECT ROOT, against the same DATABASE_URL the API uses:

    python -m backend.scripts.seed_bamboo_plans            # dry run
    python -m backend.scripts.seed_bamboo_plans --apply
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from backend.app.database import SessionLocal
from backend.app.models.billing import FeatureCreditPrice, Plan
from backend.app.services.billing import features as F

PRICES = {F.TUTOR_IMAGE_READ: 2, F.ADAPTIVE_GENERATE: 3}

# key, title_fa, price_rials, duration_days, period_credits, is_featured, sort_order
PLANS = [
    ("starter_1m", "شروع", 2240000, 30, 150, False, 10),
    ("pro_1m", "پیگیر", 4490000, 30, 400, True, 20),
    ("max_1m", "قهرمان", 9080000, 30, 900, False, 30),
    ("starter_6m", "شروع", 10750000, 180, 900, False, 11),
    ("pro_6m", "پیگیر", 20200000, 180, 2400, True, 21),
    ("max_6m", "قهرمان", 38150000, 180, 5400, False, 31),
]

BASE_GATES = (F.TUTOR_MESSAGE, F.TUTOR_IMAGE_READ, F.ROADMAP_GENERATE,
              F.ROADMAP_NODE, F.ADAPTIVE_GENERATE, F.DAILY_CHALLENGE)

# Not a constant in features.py until feat/final-exam-bank merges.
FINAL_EXAM_OPEN = "final_exam.open"

REMINDER = """\
Reminder (not done by this script): when Zarinpal is live, edit the free plan —
set welcome_credits=70 and period_credits=20, clear its quota caps — and
unarchive the six new plans. Until then they stay archived."""


def _gates(plan_key: str) -> dict:
    keys = list(BASE_GATES)
    if not plan_key.startswith("starter") and FINAL_EXAM_OPEN in F.FEATURE_KEYS:
        keys.append(FINAL_EXAM_OPEN)
    return {k: {} for k in keys}


def seed(db: Session, dry_run: bool) -> list[str]:
    """Add what is missing; return what was (or, on a dry run, would be) done.
    Flushes but never commits — the caller owns the transaction."""
    actions: list[str] = []
    verb = "would create" if dry_run else "created"

    for key, credits in PRICES.items():
        if db.get(FeatureCreditPrice, key) is not None:
            actions.append(f"price {key}: exists, skipped")
            continue
        actions.append(f"price {key}={credits}: {verb}")
        if not dry_run:
            db.add(FeatureCreditPrice(feature_key=key, credits=credits))

    for key, title, price, days, credits, featured, order in PLANS:
        exists = db.execute(select(Plan.id).where(Plan.key == key)).first()
        if exists:
            actions.append(f"plan {key}: exists, skipped")
            continue
        actions.append(f"plan {key} ({title}, {credits} bamboo, archived): {verb}")
        if not dry_run:
            db.add(Plan(
                key=key, title_fa=title, is_free=False, is_archived=True,
                price_rials=price, duration_days=days, sort_order=order,
                period_credits=credits, is_featured=featured,
                limits=_gates(key), gateway_skus={}))
    if not dry_run:
        db.flush()
    return actions


def schema_ready(db: Session) -> bool:
    """The new tables/columns come from the app's boot (init_db), never from
    this script, so a database the new backend has not booted against is
    refused rather than migrated."""
    insp = inspect(db.get_bind())
    if not insp.has_table("credit_lots") or not insp.has_table("plans"):
        return False
    return "period_credits" in {c["name"] for c in insp.get_columns("plans")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true",
                    help="write the changes (default: dry run)")
    args = ap.parse_args(argv)

    db = SessionLocal()
    try:
        if not schema_ready(db):
            print("schema is missing credit_lots / plans.period_credits — "
                  "deploy and boot the new backend first, then re-run",
                  file=sys.stderr)
            return 1
        for line in seed(db, dry_run=not args.apply):
            print(line)
        if args.apply:
            db.commit()
        else:
            db.rollback()
            print("dry run — nothing written; pass --apply to write")
        print(REMINDER)
        return 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
