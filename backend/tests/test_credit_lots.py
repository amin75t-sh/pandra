#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bamboo lots: spend order, per-lot refund, legacy migration, breakdown."""
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import (
    CreditBalance, CreditLedgerEntry, CreditLot, FeatureCreditPrice, Plan)
from backend.app.repositories.credit_repository import _now
from backend.app.services.billing.credit_service import (
    CreditService, migrate_legacy_balances)

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    s.add(User(id="u1", phone="+989120000001"))
    s.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    s.add(FeatureCreditPrice(feature_key="adaptive.generate", credits=3))
    s.commit()
    yield s
    s.close()


def _lot(db, source, amount, expires_at=None, ref=None):
    svc = CreditService(db)
    assert svc.add_granted_lot("u1", source, amount, ref or f"{source}:{amount}",
                               expires_at=expires_at)
    db.commit()
    return svc.repo.lot_by_ref(ref or f"{source}:{amount}")


def _in_sync(db):
    svc = CreditService(db)
    assert svc.ledger_sum("u1") == svc.repo.all_lots_remaining("u1")


def test_spend_takes_expiring_lot_first(db):
    plan = _lot(db, "plan", 5, _now() + timedelta(days=1))
    purchase = _lot(db, "purchase", 5)
    assert CreditService(db).spend("u1", "adaptive.generate", "r1") is True
    db.refresh(plan); db.refresh(purchase)
    assert (plan.remaining, purchase.remaining) == (2, 5)
    _in_sync(db)


def test_spend_prefers_free_over_purchased(db):
    welcome = _lot(db, "welcome", 2)
    purchase = _lot(db, "purchase", 5)
    assert CreditService(db).spend("u1", "adaptive.generate", "r1") is True
    db.refresh(welcome); db.refresh(purchase)
    assert (welcome.remaining, purchase.remaining) == (0, 4)
    _in_sync(db)


def test_expired_lot_is_not_spendable(db):
    _lot(db, "plan", 5, _now() - timedelta(days=1))
    svc = CreditService(db)
    assert svc.balance("u1") == 0
    assert svc.spend("u1", "tutor.message", "r1") is False
    assert db.query(CreditLedgerEntry).filter_by(kind="spend").count() == 0
    _in_sync(db)


def test_spend_across_lots_and_refund_restores_each(db):
    a = _lot(db, "welcome", 2)
    b = _lot(db, "purchase", 2)
    svc = CreditService(db)
    assert svc.spend("u1", "adaptive.generate", "r1") is True
    db.refresh(a); db.refresh(b)
    assert (a.remaining, b.remaining) == (0, 1)
    assert svc.refund("u1", "r1") is True
    db.refresh(a); db.refresh(b)
    assert (a.remaining, b.remaining) == (2, 2)
    _in_sync(db)


def test_refund_to_expired_lot_is_lost(db):
    plan = _lot(db, "plan", 5, _now() + timedelta(days=1))
    svc = CreditService(db)
    assert svc.spend("u1", "tutor.message", "r1") is True
    plan.expires_at = _now() - timedelta(seconds=1)
    db.commit()
    assert svc.refund("u1", "r1") is True
    assert svc.balance("u1") == 0
    _in_sync(db)


def test_a_short_balance_across_lots_writes_nothing(db):
    a = _lot(db, "welcome", 1)
    b = _lot(db, "purchase", 1)
    assert CreditService(db).spend("u1", "adaptive.generate", "r1") is False
    db.refresh(a); db.refresh(b)
    assert (a.remaining, b.remaining) == (1, 1)
    _in_sync(db)


def test_refund_of_pre_migration_spend_creates_refund_lot_once(db):
    db.add(CreditLedgerEntry(user_id="u1", delta=3, kind="grant"))
    db.add(CreditLedgerEntry(user_id="u1", delta=-3, kind="spend",
                             feature_key="adaptive.generate", ref="old"))
    db.commit()
    svc = CreditService(db)
    assert svc.refund("u1", "old") is True
    assert svc.refund("u1", "old") is True
    lots = db.query(CreditLot).filter_by(source="refund").all()
    assert [(l.ref, l.remaining, l.expires_at) for l in lots] == [("refund:old", 3, None)]
    assert svc.balance("u1") == 3
    _in_sync(db)


def test_migrate_legacy_balances_is_idempotent(db):
    db.add(CreditBalance(user_id="u1", balance=7))
    db.commit()
    assert migrate_legacy_balances(db) == 1
    assert migrate_legacy_balances(db) == 0
    lots = db.query(CreditLot).all()
    assert [(l.source, l.amount, l.remaining) for l in lots] == [("legacy", 7, 7)]
    assert CreditService(db).balance("u1") == 7


def test_add_granted_lot_ref_once(db):
    svc = CreditService(db)
    assert svc.add_granted_lot("u1", "welcome", 3, "welcome:u1") is True
    db.commit()
    assert svc.add_granted_lot("u1", "welcome", 3, "welcome:u1") is False
    assert svc.balance("u1") == 3
    assert db.query(CreditLedgerEntry).count() == 1
    _in_sync(db)


def test_zero_amount_grant_still_records_the_lot(db):
    svc = CreditService(db)
    assert svc.add_granted_lot("u1", "free_monthly", 0, "fm:u1:1405-07") is True
    assert svc.add_granted_lot("u1", "free_monthly", 5, "fm:u1:1405-07") is False
    assert svc.balance("u1") == 0


def test_breakdown_splits_sources(db):
    d = _now() + timedelta(days=3)
    _lot(db, "plan", 10, d)
    _lot(db, "welcome", 3)
    _lot(db, "purchase", 4)
    assert CreditService(db).breakdown("u1") == {
        "balance": 17, "plan": {"amount": 10, "expires_at": d.isoformat()},
        "free": 3, "purchased": 4}


def test_breakdown_without_plan_lots(db):
    _lot(db, "purchase", 4)
    assert CreditService(db).breakdown("u1")["plan"] is None


# ---- free-plan grants -------------------------------------------------------

_DAY1 = date(2026, 10, 19)   # 27 Mehr 1405
_DAY2 = date(2026, 11, 25)   # Azar 1405, the next Jalali month


def _free_plan(welcome=70, period=20):
    return Plan(key="free", title_fa="رایگان", is_free=True,
                welcome_credits=welcome, period_credits=period)


def _free_lots(db):
    return db.query(CreditLot).filter(CreditLot.ref.like("free:%")).all()


def test_first_touch_gives_70_and_no_top_up(db):
    svc = CreditService(db)
    svc.ensure_free_grants("u1", _free_plan(), True, _DAY1)
    assert svc.balance("u1") == 70
    lots = _free_lots(db)
    assert [(l.source, l.amount) for l in lots] == [("free_monthly", 0)]
    _in_sync(db)


def test_top_up_fills_to_20_next_month(db):
    svc = CreditService(db)
    svc.ensure_free_grants("u1", _free_plan(), True, _DAY1)
    welcome = svc.repo.lot_by_ref("welcome:u1")
    welcome.remaining = 5
    svc.repo.add_entry(user_id="u1", delta=-65, kind="spend", ref="spent:x")
    db.commit()
    svc.ensure_free_grants("u1", _free_plan(), True, _DAY2)
    assert svc.balance("u1") == 20
    assert sorted(l.amount for l in _free_lots(db)) == [0, 15]
    _in_sync(db)


def test_top_up_does_not_stack(db):
    svc = CreditService(db)
    _lot(db, "free_monthly", 20, ref="free:u1:old")
    svc.ensure_free_grants("u1", _free_plan(welcome=None), True, _DAY2)
    assert svc.balance("u1") == 20
    assert [l.amount for l in _free_lots(db) if l.ref != "free:u1:old"] == [0]


def test_top_up_once_per_month(db):
    svc = CreditService(db)
    svc.ensure_free_grants("u1", _free_plan(), True, _DAY1)
    svc.ensure_free_grants("u1", _free_plan(), True, _DAY1)
    assert len(_free_lots(db)) == 1
    assert svc.balance("u1") == 70


def test_no_monthly_when_not_eligible(db):
    svc = CreditService(db)
    svc.ensure_free_grants("u1", _free_plan(), False, _DAY1)
    assert _free_lots(db) == []
    assert [l.source for l in db.query(CreditLot).all()] == ["welcome"]


def test_unset_columns_grant_nothing(db):
    svc = CreditService(db)
    svc.ensure_free_grants("u1", _free_plan(None, None), True, _DAY1)
    assert db.query(CreditLot).count() == 0


def test_ensure_plan_periods_is_idempotent_and_skips_legacy(db):
    from backend.app.models.billing import Subscription
    svc = CreditService(db)
    t0 = _now()
    sub = Subscription(user_id="u1", plan_id="p", status="active", starts_at=t0,
                       ends_at=t0 + timedelta(days=60), source="payment",
                       plan_key_snapshot="k", price_rials_snapshot=1,
                       limits_snapshot={}, period_credits_snapshot=10)
    legacy = Subscription(user_id="u2", plan_id="p", status="active", starts_at=t0,
                          ends_at=t0 + timedelta(days=30), source="payment",
                          plan_key_snapshot="k", price_rials_snapshot=1,
                          limits_snapshot={})
    db.add_all([sub, legacy])
    db.flush()
    svc.ensure_plan_periods(sub, 30)
    svc.ensure_plan_periods(sub, 30)
    svc.ensure_plan_periods(legacy, 30)
    db.commit()
    # One lot however long the first stretch is: periods are counted per
    # renewal, never from elapsed time.
    assert db.query(CreditLot).filter_by(source="plan").count() == 1
    assert svc.balance("u1") == 10 and svc.balance("u2") == 0
    _in_sync(db)
