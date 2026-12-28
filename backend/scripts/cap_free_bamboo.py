#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cap free (welcome/free_monthly) bamboo of non-subscriber learners.

One-off cleanup for the 10/5 free-credit policy: every learner without an
active subscription whose live FREE_SOURCES lots add up to more than
FREE_CREDIT_CAP keeps at most the cap; the excess is removed from those free
lots only (purchased/plan/grant/legacy lots are never touched). Each removal
writes a negative ledger adjustment and per-lot debits so the ledger and the
lots stay in sync. Safe to re-run: learners already at/below the cap are
skipped.

    python -m backend.scripts.cap_free_bamboo          # dry run
    python -m backend.scripts.cap_free_bamboo --apply
"""
from __future__ import annotations

import argparse

from sqlalchemy import func, or_, select

from backend.app.config import settings
from backend.app.database import SessionLocal
from backend.app.models.billing import CreditLot
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.repositories.credit_repository import FREE_SOURCES, _now
from backend.app.services.billing.credit_service import CreditService


def candidates(db, cap: int) -> list[tuple[str, int]]:
    now = _now()
    rows = db.execute(
        select(CreditLot.user_id, func.coalesce(func.sum(CreditLot.remaining), 0))
        .where(
            CreditLot.source.in_(FREE_SOURCES),
            CreditLot.remaining > 0,
            or_(CreditLot.expires_at.is_(None), CreditLot.expires_at > now),
        )
        .group_by(CreditLot.user_id)
        .having(func.coalesce(func.sum(CreditLot.remaining), 0) > cap)
    ).all()
    repo = BillingRepository(db)
    out = []
    for user_id, total in rows:
        if repo.active_subscription(user_id) is not None:
            continue  # subscribers keep their bamboo untouched
        out.append((user_id, int(total)))
    return out


def run(db, *, cap: int, apply: bool) -> dict:
    rows = candidates(db, cap)
    removed_total = 0
    changed = 0
    svc = CreditService(db)
    for user_id, total in rows:
        if not apply:
            removed_total += total - cap
            changed += 1
            continue
        removed = svc.cap_free_bamboo(user_id, cap)
        if removed:
            removed_total += removed
            changed += 1
            print(f"  user={user_id} free={total} removed={removed} -> {cap}")
    return {"users": len(rows), "changed": changed,
            "removed": removed_total, "cap": cap, "applied": apply}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true",
                    help="write the changes (default: dry run)")
    ap.add_argument("--cap", type=int, default=int(settings.FREE_CREDIT_CAP))
    args = ap.parse_args(argv)
    db = SessionLocal()
    try:
        summary = run(db, cap=args.cap, apply=args.apply)
        print(summary)
        if not args.apply:
            print("dry run — nothing written; pass --apply to write")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
