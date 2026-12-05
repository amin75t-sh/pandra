#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The win-back system's notion of "learning activity".

Mere login or opening the app is not activity: the product cares whether a
learner actually studied. Every real learning entry point stamps
`users.last_learning_at`, and the segment queries read that one column instead
of unioning five event tables on each tick.
"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from backend.app.models.auth import User


def touch_last_learning(db: Session, user_id: str,
                        now: Optional[datetime] = None) -> None:
    """Stamp the user's newest learning signal.

    Caller owns the commit, so the stamp lands in the same transaction as the
    learning action that earned it. Never raises for a missing user: the row was
    authenticated moments earlier, and a nudge is not worth failing a request.
    """
    moment = now or datetime.now(timezone.utc).replace(tzinfo=None)
    db.query(User).filter(User.id == user_id).update(
        {User.last_learning_at: moment}, synchronize_session=False)
