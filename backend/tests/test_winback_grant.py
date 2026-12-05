#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The 30-day step's bamboo: once, with an expiry, and capped per 90 days."""
import itertools
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth      # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.push      # noqa: F401
import backend.app.models.billing   # noqa: F401
import backend.app.models.marketing  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import CreditLedgerEntry, CreditLot
from backend.app.models.marketing import MarketingFlow, MarketingSend, MarketingStep
from backend.app.workers import winback_jobs

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)

NOW = datetime(2026, 12, 5, 12, 0)
_phones = itertools.count(1)


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture
def db(monkeypatch):
    session = _TestSession()
    monkeypatch.setattr(winback_jobs, "SessionLocal", _TestSession)
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db):
    u = User(phone=f"+9891903{next(_phones):05d}")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def send_with_grant_step(db, user):
    flow = MarketingFlow(key="lapsed", title_fa="ساکت", mode="live")
    db.add(flow)
    db.flush()
    step = MarketingStep(flow_id=flow.id, step_index=3, delay_days=30,
                         push_title="هدیه", push_body="بامبو",
                         inbox_title="هدیه", inbox_body="۵ سؤال",
                         path="/app/home", grant_credits=10)
    db.add(step)
    db.flush()
    send = MarketingSend(user_id=user.id, flow_id=flow.id, step_id=step.id,
                         step_index=3, status="queued", created_at=NOW,
                         scheduled_for=NOW)
    db.add(send)
    db.commit()
    db.refresh(send)
    return send, step


def test_grant_created_once_with_expiry(db, send_with_grant_step):
    send, step = send_with_grant_step
    winback_jobs.deliver_send(send.id)
    db.expire_all()
    prefix = f"winback:{send.user_id}:"
    lot = db.query(CreditLot).filter(CreditLot.source == "grant").one()
    assert lot.ref.startswith(prefix)
    assert len(lot.ref) <= 64  # CreditLedgerEntry.ref / CreditLot.ref limit
    ref = lot.ref
    assert lot.source == "grant" and lot.amount == 10 and lot.remaining == 10
    expected = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
    assert abs((lot.expires_at - expected).total_seconds()) < 120

    winback_jobs.deliver_send(send.id)  # already sent -> no-op
    db.expire_all()
    assert db.query(CreditLot).filter_by(ref=ref).count() == 1


def test_ninety_day_cap_blocks_second_grant(db, send_with_grant_step):
    send, step = send_with_grant_step
    older_ref = f"winback:{send.user_id}:older"
    db.add(CreditLot(user_id=send.user_id, source="grant", amount=5, remaining=5,
                     ref=older_ref, created_at=datetime.now(timezone.utc).replace(tzinfo=None)))
    db.add(CreditLedgerEntry(user_id=send.user_id, delta=5, kind="grant",
                             ref=older_ref))
    db.commit()
    winback_jobs.deliver_send(send.id)
    db.expire_all()
    assert db.query(CreditLot).filter_by(source="grant").count() == 1
    assert db.get(MarketingSend, send.id).status == "sent"


def test_no_grant_for_step_with_zero_credits(db, send_with_grant_step):
    send, step = send_with_grant_step
    step.grant_credits = 0
    db.commit()
    winback_jobs.deliver_send(send.id)
    db.expire_all()
    assert db.query(CreditLot).count() == 0
