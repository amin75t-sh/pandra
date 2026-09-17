#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage layer for DailyChallenge rows. Pure persistence — the generation
algorithm and grading logic live in DailyChallengeService."""
from datetime import date
from typing import Optional, List
from sqlalchemy import select
from sqlalchemy.orm import Session
from backend.app.models.daily_challenge import DailyChallenge
from backend.app.models.auth import User


class DailyChallengeRepository:
    def __init__(self, db: Session):
        self.db = db

    def commit(self) -> None:
        self.db.commit()

    def get_for_date(self, user_id: str, challenge_date: date) -> Optional[DailyChallenge]:
        stmt = select(DailyChallenge).where(
            DailyChallenge.user_id == user_id,
            DailyChallenge.challenge_date == challenge_date)
        return self.db.execute(stmt).scalar_one_or_none()

    def get_owned(self, challenge_id: str, user_id: str) -> Optional[DailyChallenge]:
        stmt = select(DailyChallenge).where(
            DailyChallenge.id == challenge_id, DailyChallenge.user_id == user_id)
        return self.db.execute(stmt).scalar_one_or_none()

    def create(self, *, user_id: str, challenge_date: date, items: list) -> DailyChallenge:
        row = DailyChallenge(user_id=user_id, challenge_date=challenge_date,
                             items=items, answers={})
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def list_active_user_ids(self) -> List[str]:
        stmt = select(User.id).where(User.is_active.is_(True))
        return [row[0] for row in self.db.execute(stmt).all()]
