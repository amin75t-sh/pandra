#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The tick: who gets which step, on which channel-day, and when it fires."""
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
from backend.app.services.marketing.seed import seed_marketing_flows
from backend.app.services.marketing.winback_service import WORKER_PATH, WinbackService

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)

NOW = datetime(2026, 12, 5, 12, 0)  # 15:30 Tehran, Saturday
_phones = itertools.count(1)


class FakeQueue:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def enqueue_in(self, delta, func, *args, **kwargs):
        if self.fail:
            raise RuntimeError("redis down")
        self.calls.append((delta, func, args, kwargs))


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


def live_all(db, *, holdout=0, rollout=100):
    seed_marketing_flows(db)
    for flow in db.query(MarketingFlow):
        flow.mode = "live"
        flow.holdout_percent = holdout
        flow.rollout_percent = rollout
    db.commit()


def mk_user(db, *, created_days=60, learning_days_ago=30, complete=True):
    u = User(phone=f"+9891901{next(_phones):05d}",
             created_at=NOW - timedelta(days=created_days))
    if complete:
        u.display_name, u.grade, u.field = "سارا", "10", "riazi"
    if learning_days_ago is not None:
        u.last_learning_at = NOW - timedelta(days=learning_days_ago)
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def flow_by_key(db, key):
    return db.query(MarketingFlow).filter_by(key=key).one()


def test_priority_sends_one_message_per_user(db):
    live_all(db)
    mk_user(db)  # complete profile, no tutor session, stale learning
    WinbackService(db, FakeQueue()).tick(NOW)
    sends = db.query(MarketingSend).all()
    assert len(sends) == 1
    assert sends[0].flow_id == flow_by_key(db, "never_chatted").id  # priority 30 beats 40


def test_only_the_next_step_is_sent(db):
    live_all(db)
    mk_user(db, learning_days_ago=40)  # day 7 AND day 14 both pass, sequence must not skip
    WinbackService(db, FakeQueue()).tick(NOW)
    sends = db.query(MarketingSend).all()
    assert [s.step_index for s in sends] == [1]


def test_frequency_cap_blocks_three_day_repeat(db):
    live_all(db)
    flow = flow_by_key(db, "lapsed")
    step1 = db.query(MarketingStep).filter_by(flow_id=flow.id, step_index=1).one()
    user = mk_user(db, learning_days_ago=40)
    db.add(MarketingSend(user_id=user.id, flow_id=flow.id, step_id=step1.id,
                         step_index=1, status="sent", sent_at=NOW - timedelta(days=1),
                         created_at=NOW - timedelta(days=1)))
    db.commit()
    # Keep the user out of the higher-priority flows.
    user.last_learning_at = NOW - timedelta(days=40)
    db.commit()
    WinbackService(db, FakeQueue()).tick(NOW)
    assert db.query(MarketingSend).count() == 1


def test_dry_run_writes_rows_but_enqueues_nothing(db):
    seed_marketing_flows(db)
    for flow in db.query(MarketingFlow):
        flow.mode = "dry_run"
        flow.holdout_percent = 0
    db.commit()
    mk_user(db)
    queue = FakeQueue()
    summary = WinbackService(db, queue).tick(NOW)
    assert db.query(MarketingSend).filter_by(status="dry_run").count() == 1
    assert summary["sends"] == 0 and summary["dry_run"] == 1
    assert queue.calls == []


def test_holdout_is_recorded_and_not_sent(db):
    live_all(db, holdout=100)
    mk_user(db)
    queue = FakeQueue()
    first = WinbackService(db, queue).tick(NOW)
    rows = db.query(MarketingSend).filter_by(status="holdout").count()
    assert rows == 1 and first["holdout"] == 1
    assert queue.calls == []
    second = WinbackService(db, queue).tick(NOW)
    assert db.query(MarketingSend).count() == 1
    assert second["holdout"] == 0


def test_rollout_skips_users_outside_the_percentage(db):
    live_all(db, rollout=0)
    mk_user(db)
    WinbackService(db, FakeQueue()).tick(NOW)
    assert db.query(MarketingSend).count() == 0


def test_schedule_lands_in_window_and_late_tick_uses_next_day(db):
    service = WinbackService(db, FakeQueue())
    normal = service._scheduled_for("u1", NOW)
    assert datetime(2026, 12, 5, 13, 30) <= normal < datetime(2026, 12, 5, 17, 30)

    late = datetime(2026, 12, 5, 18, 30)  # 22:00 Tehran
    nxt = service._scheduled_for("u1", late)
    assert nxt.date() == datetime(2026, 12, 6).date()
    assert datetime(2026, 12, 6, 13, 30) <= nxt < datetime(2026, 12, 6, 17, 30)


def test_every_bucket_stays_inside_the_window(db, monkeypatch):
    from backend.app.services.marketing import winback_service as ws
    monkeypatch.setattr(ws, "_bucket", lambda user_id, flow_key, salt: int(user_id))
    service = WinbackService(db, FakeQueue())
    for bucket in ("0", "50", "88", "99"):
        moment = service._scheduled_for(bucket, NOW)
        assert datetime(2026, 12, 5, 13, 30) <= moment < datetime(2026, 12, 5, 17, 30)


def test_friday_tick_sends_nothing(db):
    live_all(db)
    mk_user(db)
    friday = datetime(2026, 12, 4, 12, 0)  # Friday 15:30 Tehran
    assert WinbackService(db, FakeQueue()).tick(friday)["sends"] == 0
    assert db.query(MarketingSend).count() == 0


def test_enqueue_failure_leaves_queued_and_next_tick_requeues(db):
    live_all(db)
    mk_user(db)
    failing = FakeQueue(fail=True)
    summary = WinbackService(db, failing).tick(NOW)
    assert summary["enqueue_errors"] == 1
    row = db.query(MarketingSend).one()
    assert row.status == "queued"

    good = FakeQueue()
    later = NOW + timedelta(hours=6)  # 21:30 Tehran, past the window
    WinbackService(db, good).tick(later)
    assert good.calls and good.calls[0][1] == WORKER_PATH
    assert good.calls[0][2] == (row.id,)
    db.expire_all()
    requeued = db.get(MarketingSend, row.id)
    assert requeued.scheduled_for > later  # re-targeted into a real window
    assert good.calls[0][0] > timedelta(0)


def test_control_rows_do_not_consume_the_thirty_day_message_cap(db):
    live_all(db)
    user = mk_user(db, learning_days_ago=None)
    lapsed = flow_by_key(db, "lapsed")
    steps = (db.query(MarketingStep).filter_by(flow_id=lapsed.id)
             .order_by(MarketingStep.step_index).all())
    # Three control assignments spread over the month, none within 3 days.
    for step, days in zip(steps, (5, 10, 15)):
        db.add(MarketingSend(user_id=user.id, flow_id=lapsed.id, step_id=step.id,
                             step_index=step.step_index, status="holdout",
                             created_at=NOW - timedelta(days=days)))
    db.commit()
    WinbackService(db, FakeQueue()).tick(NOW)
    rows = db.query(MarketingSend).filter_by(user_id=user.id,
                                             status="queued").all()
    assert len(rows) == 1  # holdout rows did not eat the 3-per-30 cap


def test_thursday_late_tick_targets_saturday(db):
    service = WinbackService(db, FakeQueue())
    thursday_late = datetime(2026, 12, 3, 18, 30)  # Thursday 22:00 Tehran
    moment = service._scheduled_for("u1", thursday_late)
    assert moment.date() == datetime(2026, 12, 5).date()  # Saturday
    assert datetime(2026, 12, 5, 13, 30) <= moment < datetime(2026, 12, 5, 17, 30)


def test_friday_requeues_overdue_instead_of_dropping_it(db):
    live_all(db)
    flow = flow_by_key(db, "lapsed")
    step = db.query(MarketingStep).filter_by(flow_id=flow.id, step_index=1).one()
    user = mk_user(db)
    stale = MarketingSend(user_id=user.id, flow_id=flow.id, step_id=step.id,
                          step_index=1, status="queued",
                          scheduled_for=NOW - timedelta(days=1),
                          created_at=NOW - timedelta(days=1))
    db.add(stale)
    db.commit()
    friday = datetime(2026, 12, 4, 12, 0)  # Friday 15:30 Tehran
    queue = FakeQueue()
    WinbackService(db, queue).tick(friday)
    assert queue.calls and queue.calls[0][2] == (stale.id,)
    db.expire_all()
    requeued = db.get(MarketingSend, stale.id)
    assert requeued.scheduled_for.date() == datetime(2026, 12, 5).date()


def test_failed_rows_do_not_block_the_next_step(db):
    live_all(db)
    flow = flow_by_key(db, "lapsed")
    steps = (db.query(MarketingStep).filter_by(flow_id=flow.id)
             .order_by(MarketingStep.step_index).all())
    user = mk_user(db, learning_days_ago=40)
    from backend.app.models.tutor import TutorSession
    db.add(TutorSession(user_id=user.id, subject="ریاضی"))  # not a never-chatted user
    db.add(MarketingSend(user_id=user.id, flow_id=flow.id, step_id=steps[0].id,
                         step_index=1, status="failed",
                         created_at=NOW - timedelta(days=1)))
    db.commit()
    WinbackService(db, FakeQueue()).tick(NOW)
    fresh = (db.query(MarketingSend).filter_by(user_id=user.id, status="queued")
             .all())
    assert [s.step_index for s in fresh] == [2]
