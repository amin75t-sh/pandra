# backend/tests/test_final_exam_backfill.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The one-off script that gives existing subscribers `final_exam.open`."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import Plan, Subscription
from backend.scripts.backfill_final_exam_entitlement import backfill

KEY = "final_exam.open"
NOW = datetime(2026, 10, 6, 12, 0, 0)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _plan(db, key, limits):
    plan = Plan(key=key, title_fa=key, limits=limits)
    db.add(plan)
    db.commit()
    return plan


def _sub(db, plan, snapshot, *, ends=NOW + timedelta(days=10), status="active", user="u"):
    sub = Subscription(user_id=user, plan_id=plan.id, status=status, ends_at=ends,
                       plan_key_snapshot=plan.key, limits_snapshot=snapshot)
    db.add(sub)
    db.commit()
    return sub


def test_dry_run_reports_and_writes_nothing(db):
    plan = _plan(db, "pro", {KEY: {"monthly": 5}, "roadmap.node": {"daily": 3}})
    sub = _sub(db, plan, {"roadmap.node": {"daily": 1}})
    assert backfill(db, apply=False, now=NOW) == [(sub.id, "pro")]
    db.refresh(sub)
    assert KEY not in sub.limits_snapshot


def test_apply_adds_only_the_key_and_leaves_the_rest(db):
    plan = _plan(db, "pro", {KEY: {"monthly": 5}, "roadmap.node": {"daily": 3}})
    sub = _sub(db, plan, {"roadmap.node": {"daily": 1}})
    backfill(db, apply=True, now=NOW)
    db.refresh(sub)
    assert sub.limits_snapshot == {"roadmap.node": {"daily": 1}, KEY: {"monthly": 5}}


def test_existing_snapshot_entry_is_left_alone(db):
    plan = _plan(db, "pro", {KEY: {"monthly": 5}})
    sub = _sub(db, plan, {KEY: {"monthly": 1}})
    assert backfill(db, apply=True, now=NOW) == []
    db.refresh(sub)
    assert sub.limits_snapshot == {KEY: {"monthly": 1}}


def test_skips_expired_non_active_and_plans_without_the_key(db):
    with_key = _plan(db, "pro", {KEY: {"monthly": 5}})
    without = _plan(db, "basic", {"roadmap.node": {"daily": 3}})
    expired = _sub(db, with_key, {}, ends=NOW - timedelta(days=1), user="a")
    cancelled = _sub(db, with_key, {}, status="expired", user="b")
    no_key = _sub(db, without, {}, user="c")
    assert backfill(db, apply=True, now=NOW) == []
    for s in (expired, cancelled, no_key):
        db.refresh(s)
        assert s.limits_snapshot == {}


def test_second_run_is_a_no_op(db):
    plan = _plan(db, "pro", {KEY: {"monthly": 5}})
    _sub(db, plan, {})
    assert len(backfill(db, apply=True, now=NOW)) == 1
    assert backfill(db, apply=True, now=NOW) == []


def test_default_now_is_naive_utc_like_the_billing_clock(db):
    from datetime import timezone
    plan = _plan(db, "pro", {KEY: {"monthly": 5}})
    tomorrow = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)
    live = _sub(db, plan, {}, ends=tomorrow, user="live")
    _sub(db, plan, {}, ends=tomorrow - timedelta(days=2), user="lapsed")
    assert backfill(db, apply=True) == [(live.id, "pro")]


def test_default_now_is_bound_as_a_naive_datetime(db, monkeypatch):
    """sqlite silently drops tzinfo, so look at what the query is built with."""
    bound = []
    real_execute = db.execute

    def spy(stmt, *a, **k):
        bound.extend(v for v in stmt.compile().params.values() if isinstance(v, datetime))
        return real_execute(stmt, *a, **k)
    monkeypatch.setattr(db, "execute", spy)
    backfill(db, apply=False)
    assert bound and all(v.tzinfo is None for v in bound)


def test_the_cli_applies_in_a_fresh_process(tmp_path):
    """The module run on its own, as the operator runs it: nothing has imported
    the auth models, and the --apply flush needs users.id for the foreign key."""
    import os
    import subprocess
    import sys
    from datetime import datetime as dt

    url = f"sqlite:///{tmp_path / 'prod.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    plan = _plan(s, "pro", {KEY: {"monthly": None}})
    _sub(s, plan, {}, ends=dt.utcnow() + timedelta(days=10))
    s.close()

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    out = subprocess.run([sys.executable, "-m", "backend.scripts.backfill_final_exam_entitlement", "--apply"],
                         cwd=root, env={**os.environ, "DATABASE_URL": url, "PYTHONPATH": root},
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr[-800:]
    assert "1 subscription(s) updated." in out.stdout
