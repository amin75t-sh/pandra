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


from backend.app.repositories.daily_challenge_repository import DailyChallengeRepository
from backend.app.models.auth import User


def test_create_then_get_for_date():
    db = _db()
    repo = DailyChallengeRepository(db)
    created = repo.create(
        user_id="u1", challenge_date=date(2026, 9, 17),
        items=[{"roadmapId": "r1", "nodeId": "n1", "questionIndex": 0, "source": "recent"}])
    assert created.id
    got = repo.get_for_date("u1", date(2026, 9, 17))
    assert got is not None and got.id == created.id
    assert repo.get_for_date("u1", date(2026, 9, 18)) is None


def test_get_owned_rejects_other_user():
    db = _db()
    repo = DailyChallengeRepository(db)
    created = repo.create(user_id="owner", challenge_date=date(2026, 9, 17), items=[])
    assert repo.get_owned(created.id, "owner") is not None
    assert repo.get_owned(created.id, "someone-else") is None


def test_list_active_user_ids_excludes_inactive():
    db = _db()
    db.add(User(id="active1", phone="0900", is_active=True))
    db.add(User(id="inactive1", phone="0901", is_active=False))
    db.commit()
    repo = DailyChallengeRepository(db)
    ids = repo.list_active_user_ids()
    assert "active1" in ids
    assert "inactive1" not in ids
