#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Schema guarantees the planner and the audit trail rely on."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.marketing import (
    MarketingEvent, MarketingFlow, MarketingSend, MarketingStep)

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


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


@pytest.fixture
def user(db):
    u = User(phone="+989190000102")
    db.add(u)
    db.commit()
    return u


def _flow_step(db):
    flow = MarketingFlow(key="lapsed", title_fa="ساکت‌شده")
    db.add(flow)
    db.flush()
    step = MarketingStep(flow_id=flow.id, step_index=1, delay_days=7,
                         push_title="t", push_body="b", inbox_title="T",
                         inbox_body="B", path="/app/home")
    db.add(step)
    db.commit()
    return flow, step


def test_tables_round_trip(db):
    flow = MarketingFlow(key="lapsed", title_fa="ساکت‌شده")
    db.add(flow)
    db.flush()
    step = MarketingStep(flow_id=flow.id, step_index=1, delay_days=7,
                         push_title="t", push_body="b", inbox_title="T",
                         inbox_body="B", path="/app/home")
    db.add(step)
    db.commit()
    assert flow.mode == "off" and flow.holdout_percent == 10
    assert flow.rollout_percent == 100 and flow.priority == 100
    assert step.grant_credits == 0


def test_one_send_per_user_flow_step(db, user):
    flow, step = _flow_step(db)
    db.add(MarketingSend(user_id=user.id, flow_id=flow.id, step_id=step.id,
                         step_index=1, status="sent"))
    db.commit()
    db.add(MarketingSend(user_id=user.id, flow_id=flow.id, step_id=step.id,
                         step_index=1, status="sent"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_click_event_is_unique_per_send(db, user):
    flow, step = _flow_step(db)
    send = MarketingSend(user_id=user.id, flow_id=flow.id, step_id=step.id,
                         step_index=1, status="sent")
    db.add(send)
    db.commit()
    db.add(MarketingEvent(user_id=user.id, send_id=send.id, event_name="clicked"))
    db.commit()
    db.add(MarketingEvent(user_id=user.id, send_id=send.id, event_name="clicked"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
