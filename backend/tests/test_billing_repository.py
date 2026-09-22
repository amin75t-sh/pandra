#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Counter arithmetic and subscription resolution."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import Plan, Subscription, UsageCounter
from backend.app.repositories.billing_repository import BillingRepository

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)

NOW = datetime(2026, 10, 1, 12, 0)   # naive UTC, mid Mehr


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    s.add(User(id="u1", phone="+989120000001"))
    s.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               limits={"tutor.message": {"daily": 2, "monthly": 5}}))
    s.commit()
    yield s
    s.close()


def _sub(db, *, status="active", days=30, plan_id="pro1"):
    sub = Subscription(user_id="u1", plan_id=plan_id, status=status,
                       starts_at=NOW - timedelta(days=1),
                       ends_at=NOW + timedelta(days=days), source="payment",
                       plan_key_snapshot="pro-1m", price_rials_snapshot=1,
                       limits_snapshot={"tutor.message": {"daily": 99, "monthly": 999}})
    db.add(sub)
    db.commit()
    return sub


def test_free_plan_is_found(db):
    assert BillingRepository(db).free_plan().key == "free"


def test_active_subscription_is_returned(db):
    _sub(db)
    assert BillingRepository(db).active_subscription("u1", NOW) is not None


def test_expired_by_date_is_not_active_even_when_status_says_active(db):
    """Nothing sweeps `status`, so the predicate must include `ends_at`."""
    _sub(db, days=-1)
    assert BillingRepository(db).active_subscription("u1", NOW) is None


def test_status_expired_is_not_active_even_when_the_date_is_fine(db):
    _sub(db, status="expired")
    assert BillingRepository(db).active_subscription("u1", NOW) is None


def test_bump_creates_then_increments(db):
    repo = BillingRepository(db)
    assert repo.bump("u1", "tutor.message", date(2026, 10, 1), 1) == 1
    assert repo.bump("u1", "tutor.message", date(2026, 10, 1), 1) == 2


def test_bump_with_a_negative_delta_refunds_and_never_goes_below_zero(db):
    repo = BillingRepository(db)
    repo.bump("u1", "tutor.message", date(2026, 10, 1), 1)
    assert repo.bump("u1", "tutor.message", date(2026, 10, 1), -1) == 0
    assert repo.bump("u1", "tutor.message", date(2026, 10, 1), -1) == 0


def test_used_sums_the_jalali_month_for_the_monthly_figure(db):
    repo = BillingRepository(db)
    # 2026-09-23 .. 2026-10-22 is one Jalali month (مهر ۱۴۰۵)
    repo.bump("u1", "tutor.message", date(2026, 9, 23), 3)
    repo.bump("u1", "tutor.message", date(2026, 10, 1), 4)
    repo.bump("u1", "tutor.message", date(2026, 10, 22), 2)
    # the day before the month started must NOT be counted
    repo.bump("u1", "tutor.message", date(2026, 9, 22), 100)
    daily, monthly = repo.used("u1", "tutor.message", date(2026, 10, 1))
    assert daily == 4
    assert monthly == 9


def test_used_is_scoped_to_the_feature_key(db):
    repo = BillingRepository(db)
    repo.bump("u1", "tutor.message", date(2026, 10, 1), 3)
    repo.bump("u1", "roadmap.generate", date(2026, 10, 1), 5)
    assert repo.used("u1", "tutor.message", date(2026, 10, 1)) == (3, 3)


def test_used_is_zero_for_an_untouched_counter(db):
    assert BillingRepository(db).used("u1", "tutor.message", date(2026, 10, 1)) == (0, 0)


def test_two_sessions_bumping_the_same_counter_compose(db):
    """Two independent sessions must land on 2, not 1.

    Honest limitation: StaticPool hands both sessions the same connection, so
    this does not reproduce true parallelism — it only proves the two bumps
    compose rather than overwrite. The UPSERT is what makes the real
    concurrent case safe, and SQLite in-memory cannot be made to prove that."""
    other = _Session()
    try:
        a = BillingRepository(db).bump("u1", "tutor.message", date(2026, 10, 1), 1)
        b = BillingRepository(other).bump("u1", "tutor.message", date(2026, 10, 1), 1)
        assert {a, b} == {1, 2}
    finally:
        other.close()


def test_bump_picks_the_upsert_construct_for_the_live_dialect(db):
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    assert BillingRepository(db)._insert() is sqlite_insert


class _FakeBind:
    def __init__(self, name):
        self.dialect = type("Dialect", (), {"name": name})()


class _FakeSession:
    """A stand-in exposing only `get_bind().dialect.name`, which is all
    `_insert`/`_floor0` read. No engine or connection is needed: the point is
    to compile the statement for a dialect this SQLite-only suite never
    connects to."""
    def __init__(self, dialect_name):
        self._bind = _FakeBind(dialect_name)

    def get_bind(self):
        return self._bind


def test_bump_floors_with_the_dialect_correct_function():
    """`func.max(a, b)` is a valid scalar call in SQLite but not in PostgreSQL,
    where `max` is aggregate-only and the two-argument floor must be spelled
    `greatest`. SQLAlchemy does not validate function arity against the
    dialect, so the wrong choice compiles without error and only fails against
    a live PostgreSQL connection — which this SQLite-only suite cannot run.
    The only signal available here is the compiled SQL text, so that is what
    this test asserts on, for both dialects, rather than executing anything.
    """
    from sqlalchemy.dialects import postgresql, sqlite

    def _upsert_sql(repo, dialect):
        stmt = repo._insert()(UsageCounter).values(
            user_id="u1", feature_key="tutor.message",
            day=date(2026, 10, 1), count=1)
        stmt = stmt.on_conflict_do_update(
            index_elements=[UsageCounter.user_id, UsageCounter.feature_key,
                            UsageCounter.day],
            set_={"count": repo._floor0(UsageCounter.count + 1)})
        return str(stmt.compile(dialect=dialect)).lower()

    pg_sql = _upsert_sql(BillingRepository(_FakeSession("postgresql")),
                         postgresql.dialect())
    sqlite_sql = _upsert_sql(BillingRepository(_FakeSession("sqlite")),
                             sqlite.dialect())

    assert "greatest" in pg_sql
    assert "max(" not in pg_sql
    assert "max(" in sqlite_sql
