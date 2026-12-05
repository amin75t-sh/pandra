#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The auto-pause guard: a live flow that fails its own numbers turns itself off."""
import itertools
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth      # noqa: F401
import backend.app.models.account   # noqa: F401
import backend.app.models.tutor     # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.billing   # noqa: F401
import backend.app.models.marketing  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.marketing import MarketingFlow, MarketingSend, MarketingStep
from backend.app.models.tutor import TutorSession
from backend.app.services.marketing.winback_service import _auto_pause

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)

NOW = datetime.now().replace(microsecond=0)
_phones = itertools.count(1)


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture
def db():
    session = _TestSession()
    try:
        yield session
    finally:
        session.close()


def _flow(db, *, live_days=21, grant=0):
    flow = MarketingFlow(key="lapsed", title_fa="ساکت", mode="live",
                         live_since=NOW - timedelta(days=live_days))
    db.add(flow)
    db.flush()
    step = MarketingStep(flow_id=flow.id, step_index=1, delay_days=7,
                         push_title="t", push_body="b", inbox_title="T",
                         inbox_body="B", path="/app/home", grant_credits=grant)
    db.add(step)
    db.flush()
    return flow, step


def _users(db, n):
    rows = []
    for _ in range(n):
        u = User(phone=f"+9891905{next(_phones):05d}", created_at=NOW - timedelta(days=90))
        db.add(u)
        rows.append(u)
    db.flush()
    return rows


def _sends(db, flow, step, users, *, days_ago=3):
    t0 = NOW - timedelta(days=days_ago)
    for u in users:
        db.add(MarketingSend(user_id=u.id, flow_id=flow.id, step_id=step.id,
                             step_index=1, status="sent", sent_at=t0, created_at=t0))
    db.commit()
    return t0


def test_pauses_a_live_flow_with_weak_uplift(db):
    flow, step = _flow(db)
    _sends(db, flow, step, _users(db, 100), days_ago=3)  # no returns
    assert _auto_pause(db, flow, NOW) is True
    assert flow.mode == "off" and flow.paused_reason


def test_keeps_a_young_flow_running(db):
    flow, step = _flow(db, live_days=3)
    _sends(db, flow, step, _users(db, 100), days_ago=1)
    assert _auto_pause(db, flow, NOW) is False
    assert flow.mode == "live"


def test_keeps_flow_without_enough_sample(db):
    flow, step = _flow(db)
    _sends(db, flow, step, _users(db, 10), days_ago=3)
    assert _auto_pause(db, flow, NOW) is False


def test_pauses_when_grant_cost_per_return_exceeds_cap(db):
    flow, step = _flow(db, grant=10)
    users = _users(db, 100)
    t0 = _sends(db, flow, step, users, days_ago=3)
    for u in users[:5]:  # 5% uplift clears the lift floor, cost does not
        db.add(TutorSession(user_id=u.id, subject="ریاضی",
                            created_at=t0 + timedelta(days=1)))
    db.commit()
    assert _auto_pause(db, flow, NOW) is True
    assert "هزینه" in (flow.paused_reason or "")
