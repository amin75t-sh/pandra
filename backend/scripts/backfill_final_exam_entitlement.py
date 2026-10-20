#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Give existing subscribers the final-exam entitlement their plan now carries.

A subscription freezes its plan's limits at purchase (`limits_snapshot`), so a
plan edited later to include `final_exam.open` does not reach people who already
bought it. For every ACTIVE subscription (status "active" and ends_at in the
future) whose snapshot lacks the key while the plan's live `limits` has it, this
adds exactly that one key, copied from the plan. Nothing else in a snapshot is
ever added, changed or removed.

Run by a human, once, before FINAL_EXAM_ENABLED is turned on. Dry-run by
default; idempotent (a second run finds nothing to do).

    python -m backend.scripts.backfill_final_exam_entitlement           # preview
    python -m backend.scripts.backfill_final_exam_entitlement --apply   # write
"""
import argparse
import sys
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.billing import Plan, Subscription
from backend.app.services.billing.features import FINAL_EXAM_OPEN


def backfill(db: Session, *, apply: bool, now: datetime | None = None) -> list[tuple[str, str]]:
    """Returns (subscription_id, plan_key) for each subscription changed (or, in
    a dry run, that would be)."""
    moment = now or datetime.now(timezone.utc).replace(tzinfo=None)   # naive UTC, like billing_repository._now()
    subs = db.execute(
        select(Subscription).where(Subscription.status == "active",
                                   Subscription.ends_at > moment)
    ).scalars().all()
    plans = {p.id: p for p in db.execute(select(Plan)).scalars()}
    changed = []
    for sub in subs:
        plan = plans.get(sub.plan_id)
        snapshot = sub.limits_snapshot or {}
        if plan is None or FINAL_EXAM_OPEN in snapshot or FINAL_EXAM_OPEN not in (plan.limits or {}):
            continue
        changed.append((sub.id, plan.key))
        if apply:
            # A new dict: in-place mutation of a JSON column is not tracked.
            sub.limits_snapshot = {**snapshot, FINAL_EXAM_OPEN: plan.limits[FINAL_EXAM_OPEN]}
    if apply and changed:
        db.commit()
    return changed


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Backfill final_exam.open into active snapshots.")
    p.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    a = p.parse_args(argv)

    from backend.app.database import SessionLocal
    # Subscription.user_id references users.id; the flush on --apply needs that
    # table in the metadata, and nothing else here imports the auth models.
    import backend.app.models.auth  # noqa: F401
    db = SessionLocal()
    try:
        changed = backfill(db, apply=a.apply)
    finally:
        db.close()
    verb = "updated" if a.apply else "would update"
    for sub_id, plan_key in changed:
        print(f"{verb} subscription {sub_id} (plan {plan_key})")
    print(f"{len(changed)} subscription(s) {verb}." + ("" if a.apply else " Dry run; pass --apply to write."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
