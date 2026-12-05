#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reporting, the dashboard's data, and the operator actions."""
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
import backend.app.models.notification  # noqa: F401
import backend.app.models.push      # noqa: F401
import backend.app.models.marketing  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.marketing import MarketingFlow, MarketingSend, MarketingStep
from backend.app.models.notification import Notification
from backend.app.models.tutor import TutorSession
from backend.app.services.marketing.seed import seed_marketing_flows
from backend.app.services.marketing.winback_service import report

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


def mk_user(db):
    u = User(phone=f"+9891904{next(_phones):05d}",
             created_at=NOW - timedelta(days=60))
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def seeded_live_with_history(db):
    seed_marketing_flows(db)
    flow = db.query(MarketingFlow).filter_by(key="lapsed").one()
    flow.mode = "live"
    db.commit()
    step = db.query(MarketingStep).filter_by(flow_id=flow.id, step_index=1).one()
    returned = mk_user(db)
    control = mk_user(db)
    t0 = NOW - timedelta(days=10)
    db.add(MarketingSend(user_id=returned.id, flow_id=flow.id, step_id=step.id,
                         step_index=1, status="sent", sent_at=t0, created_at=t0))
    db.add(MarketingSend(user_id=control.id, flow_id=flow.id, step_id=step.id,
                         step_index=1, status="holdout", created_at=t0))
    db.add(TutorSession(user_id=returned.id, subject="ریاضی",
                        created_at=t0 + timedelta(days=2)))
    db.commit()
    return flow


def test_report_counts_sent_holdout_returns(db, seeded_live_with_history):
    data = report(db, days=30)
    flow = data["flows"]["lapsed"]
    assert flow["sent"] == 1 and flow["holdout"] == 1
    assert flow["returned_sent"] == 1
    assert flow["returned_holdout"] == 0
    assert set(flow) >= {"sent", "holdout", "returned_sent", "returned_holdout",
                         "uplift", "grant_credits", "cost_per_return"}


def test_report_does_not_count_a_return_outside_the_window(db):
    seed_marketing_flows(db)
    flow = db.query(MarketingFlow).filter_by(key="lapsed").one()
    step = db.query(MarketingStep).filter_by(flow_id=flow.id, step_index=1).one()
    user = mk_user(db)
    t0 = NOW - timedelta(days=20)
    db.add(MarketingSend(user_id=user.id, flow_id=flow.id, step_id=step.id,
                         step_index=1, status="sent", sent_at=t0, created_at=t0))
    db.add(TutorSession(user_id=user.id, subject="ریاضی",
                        created_at=t0 + timedelta(days=9)))
    db.commit()
    assert report(db, days=30)["flows"]["lapsed"]["returned_sent"] == 0


def test_pause_all_sets_every_flow_off(db):
    seed_marketing_flows(db)
    for flow in db.query(MarketingFlow):
        flow.mode = "live"
    db.commit()
    from backend.app.admin.winback_dashboard import pause_all_flows
    assert pause_all_flows(db) == 4
    assert all(f.mode == "off" for f in db.query(MarketingFlow))


def test_send_test_creates_an_inbox_row_for_the_admin(db, monkeypatch):
    seed_marketing_flows(db)
    admin = mk_user(db)
    pushed = []
    from backend.app.admin import winback_dashboard
    monkeypatch.setattr(winback_dashboard, "PushService",
                        lambda _db: type("P", (), {
                            "send_to_user": lambda self, uid, **kw: pushed.append(uid)})())
    winback_dashboard.send_test(db, admin.id)
    note = db.query(Notification).filter_by(user_id=admin.id).one()
    assert note.type == "winback_test"
    assert pushed == [admin.id]


def test_dashboard_data_lists_flows_with_counts(db, seeded_live_with_history):
    user = mk_user(db)
    user.last_learning_at = NOW - timedelta(days=15)
    db.commit()
    from backend.app.admin.winback_dashboard import dashboard_data
    data = dashboard_data(db)
    flow = next(f for f in data["flows"] if f["key"] == "lapsed")
    assert {"key", "title_fa", "mode", "eligible_now", "preview_user_ids",
            "sent", "holdout", "returned_sent", "uplift"} <= set(flow)
    assert isinstance(flow["eligible_now"], int)
    assert len(flow["preview_user_ids"]) <= 5


def _two_flow_sends(db):
    seed_marketing_flows(db)
    lapsed = db.query(MarketingFlow).filter_by(key="lapsed").one()
    chat = db.query(MarketingFlow).filter_by(key="never_chatted").one()
    step_l = db.query(MarketingStep).filter_by(flow_id=lapsed.id, step_index=1).one()
    step_c = db.query(MarketingStep).filter_by(flow_id=chat.id, step_index=1).one()
    return lapsed, chat, step_l, step_c


def test_a_session_is_credited_only_to_the_latest_message(db):
    lapsed, chat, step_l, step_c = _two_flow_sends(db)
    user = mk_user(db)
    t0 = NOW - timedelta(days=10)
    db.add(MarketingSend(user_id=user.id, flow_id=lapsed.id, step_id=step_l.id,
                         step_index=1, status="sent", sent_at=t0, created_at=t0))
    db.add(MarketingSend(user_id=user.id, flow_id=chat.id, step_id=step_c.id,
                         step_index=1, status="sent", sent_at=t0 + timedelta(days=1),
                         created_at=t0 + timedelta(days=1)))
    db.add(TutorSession(user_id=user.id, subject="ریاضی",
                        created_at=t0 + timedelta(days=2)))
    db.commit()
    data = report(db, days=30)["flows"]
    assert data["lapsed"]["returned_sent"] == 0
    assert data["never_chatted"]["returned_sent"] == 1


def test_a_holdout_assignment_is_not_credited_after_a_later_message(db):
    lapsed, chat, step_l, step_c = _two_flow_sends(db)
    user = mk_user(db)
    t0 = NOW - timedelta(days=10)
    db.add(MarketingSend(user_id=user.id, flow_id=lapsed.id, step_id=step_l.id,
                         step_index=1, status="holdout", created_at=t0))
    db.add(MarketingSend(user_id=user.id, flow_id=chat.id, step_id=step_c.id,
                         step_index=1, status="sent", sent_at=t0 + timedelta(days=1),
                         created_at=t0 + timedelta(days=1)))
    db.add(TutorSession(user_id=user.id, subject="ریاضی",
                        created_at=t0 + timedelta(days=2)))
    db.commit()
    data = report(db, days=30)["flows"]
    assert data["lapsed"]["returned_holdout"] == 0
    assert data["never_chatted"]["returned_sent"] == 1
