#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-off backfill of `users.last_learning_at` from the activity tables.

The win-back segments need a truthful "last studied" stamp, but the column is
new: every account that existed before it reads NULL. This derives the stamp
from the newest signal already on disk. Additive and safe to re-run; it only
ever moves a stamp forward.

Run from the PROJECT ROOT against the same DATABASE_URL the API uses:

    python -m backend.scripts.backfill_last_learning          # dry run
    python -m backend.scripts.backfill_last_learning --apply
"""
from __future__ import annotations

import argparse
from datetime import datetime
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.database import SessionLocal
from backend.app.models.auth import User
from backend.app.models.account import QuizResult
from backend.app.models.final_exam import FinalExamAttempt
from backend.app.models.progress import XpEvent
from backend.app.models.tutor import TutorSession
import backend.app.models.tutor_attachment  # noqa: F401  TutorMessage -> TutorAttachment


def _max_by_user(db: Session, column, time_column) -> dict[str, datetime]:
    stmt = (select(column, func.max(time_column))
            .where(time_column.isnot(None))
            .group_by(column))
    return {uid: stamp for uid, stamp in db.execute(stmt).all() if stamp is not None}


def compute_last_learning(db: Session) -> dict[str, datetime]:
    """Newest learning timestamp per user across every signal that exists."""
    stamps: dict[str, datetime] = {}
    sources = (
        _max_by_user(db, XpEvent.user_id, XpEvent.created_at),
        _max_by_user(db, QuizResult.user_id, QuizResult.created_at),
        _max_by_user(db, FinalExamAttempt.user_id, FinalExamAttempt.finished_at),
        _max_by_user(db, TutorSession.user_id, TutorSession.updated_at),
    )
    for source in sources:
        for user_id, stamp in source.items():
            current = stamps.get(user_id)
            if current is None or stamp > current:
                stamps[user_id] = stamp
    return stamps


def apply_stamps(db: Session, stamps: dict[str, datetime]) -> int:
    """Move each user's stamp forward only; never backward, never to None."""
    changed = 0
    for user_id, stamp in stamps.items():
        user = db.get(User, user_id)
        if user is None:
            continue
        if user.last_learning_at is None or user.last_learning_at < stamp:
            user.last_learning_at = stamp
            changed += 1
    db.commit()
    return changed


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="write the stamps (default is a dry run)")
    args = parser.parse_args(argv)

    db = SessionLocal()
    try:
        stamps = compute_last_learning(db)
        print(f"users with a learning signal: {len(stamps)}")
        if not stamps:
            return 0
        newest = max(stamps.values())
        print(f"newest signal: {newest.isoformat()}")
        if args.apply:
            changed = apply_stamps(db, stamps)
            print(f"updated {changed} user(s)")
        else:
            print("dry run — nothing written; re-run with --apply")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
