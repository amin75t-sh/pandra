#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DailyChallenge model + repository round-trip tests on an in-memory sqlite DB."""
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth            # noqa: F401  users (FK target)
from backend.app.models.daily_challenge import DailyChallenge


def _db() -> Session:
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return Session(eng)


def test_insert_and_read_daily_challenge():
    db = _db()
    row = DailyChallenge(
        user_id="u1", challenge_date=date(2026, 9, 17),
        items=[{"roadmapId": "r1", "nodeId": "n1", "questionIndex": 0, "source": "recent"}],
        answers={})
    db.add(row)
    db.commit()
    db.refresh(row)
    assert row.id
    assert row.completed_at is None
    assert row.items[0]["source"] == "recent"


def test_duplicate_user_and_date_rejected():
    db = _db()
    db.add(DailyChallenge(user_id="u1", challenge_date=date(2026, 9, 17), items=[], answers={}))
    db.commit()
    db.add(DailyChallenge(user_id="u1", challenge_date=date(2026, 9, 17), items=[], answers={}))
    with pytest.raises(IntegrityError):
        db.commit()
