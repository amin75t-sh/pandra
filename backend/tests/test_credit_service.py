#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bamboo bookkeeping: atomic debit, idempotent refund, ledger == lots."""
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
from backend.app.errors import APIError
from backend.app.models.adaptive_learning import GenerationJob
from backend.app.models.auth import User
from backend.app.models.billing import (
    CreditBalance, CreditLedgerEntry, FeatureCreditPrice, Payment)
from backend.app.services.billing.credit_service import CreditService

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    s.add(User(id="u1", phone="+989120000001"))
    s.add(User(id="u2", phone="+989120000002"))
    s.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    s.add(FeatureCreditPrice(feature_key="adaptive.generate", credits=3))
    s.commit()
    yield s
    s.close()


def _in_sync(db, user_id="u1"):
    svc = CreditService(db)
    assert svc.ledger_sum(user_id) == svc.repo.all_lots_remaining(user_id)


def test_no_row_means_zero_balance_and_no_price(db):
    svc = CreditService(db)
    assert svc.balance("u1") == 0
    assert svc.price("daily_challenge") is None


def test_grant_then_spend(db):
    svc = CreditService(db)
    svc.grant("u1", 5, "welcome")
    assert svc.spend("u1", "adaptive.generate", "r1") is True
    assert svc.balance("u1") == 2
    _in_sync(db)


def test_spending_more_than_the_balance_writes_nothing(db):
    svc = CreditService(db)
    svc.grant("u1", 2, "x")
    assert svc.spend("u1", "adaptive.generate", "r1") is False
    assert svc.balance("u1") == 2
    assert db.query(CreditLedgerEntry).filter_by(kind="spend").count() == 0
    _in_sync(db)


def test_spending_with_no_balance_row_is_refused(db):
    assert CreditService(db).spend("u1", "tutor.message", "r1") is False


def test_a_feature_without_a_price_cannot_be_bought(db):
    svc = CreditService(db)
    svc.grant("u1", 10, "x")
    assert svc.spend("u1", "daily_challenge", "r1") is False
    assert svc.balance("u1") == 10


def test_units_multiply_the_price(db):
    svc = CreditService(db)
    svc.grant("u1", 10, "x")
    assert svc.spend("u1", "adaptive.generate", "r1", units=2) is True
    assert svc.balance("u1") == 4


def test_the_last_unit_goes_to_exactly_one_spender(db):
    svc = CreditService(db)
    svc.grant("u1", 3, "x")
    assert svc.spend("u1", "adaptive.generate", "a") is True
    assert svc.spend("u1", "adaptive.generate", "b") is False
    assert svc.balance("u1") == 0


def test_a_reused_ref_is_a_conflict_and_charges_nothing(db):
    svc = CreditService(db)
    svc.grant("u1", 5, "x")
    svc.spend("u1", "tutor.message", "r1")
    with pytest.raises(APIError) as err:
        svc.spend("u1", "tutor.message", "r1")
    assert err.value.status_code == 409
    assert svc.balance("u1") == 4
    _in_sync(db)


def test_a_failed_spend_keeps_the_callers_uncommitted_work(db):
    """Review Focus #1: for a feature the free plan locks, nothing commits
    before the bamboo charge, so a ledger failure must not roll back the
    route's own pending writes."""
    svc = CreditService(db)
    svc.grant("u1", 5, "x")
    svc.spend("u1", "tutor.message", "r1")
    db.add(GenerationJob(id="job-pending", kind="roadmap", owner_id="u1",
                         session_id="s1", idempotency_key="k", payload={}))
    with pytest.raises(APIError):
        svc.spend("u1", "tutor.message", "r1")
    db.commit()
    assert db.get(GenerationJob, "job-pending") is not None


def test_refund_returns_exactly_what_was_spent_once(db):
    svc = CreditService(db)
    svc.grant("u1", 5, "x")
    svc.spend("u1", "adaptive.generate", "r1")
    assert svc.refund("u1", "r1") is True
    assert svc.refund("u1", "r1") is True  # second refund: answered, not paid
    assert svc.balance("u1") == 5
    assert db.query(CreditLedgerEntry).filter_by(kind="refund").count() == 1
    _in_sync(db)


def test_refund_of_a_ref_bamboo_never_paid_for_is_declined(db):
    assert CreditService(db).refund("u1", "never-charged") is False


def test_refund_never_credits_another_learners_spend(db):
    svc = CreditService(db)
    svc.grant("u1", 5, "x")
    svc.spend("u1", "tutor.message", "r1")
    assert svc.refund("u2", "r1") is False
    assert svc.balance("u2") == 0


def test_a_negative_grant_cannot_overdraw(db):
    svc = CreditService(db)
    svc.grant("u1", 2, "x")
    with pytest.raises(ValueError):
        svc.grant("u1", -3, "too much")
    assert svc.balance("u1") == 2
    svc.grant("u1", -2, "correction")
    assert svc.balance("u1") == 0
    _in_sync(db)


def test_a_zero_grant_is_rejected(db):
    with pytest.raises(ValueError):
        CreditService(db).grant("u1", 0, "nothing")


def test_grant_purchase_credits_the_payments_snapshot_without_committing(db):
    payment = Payment(id="pay1", user_id="u1", credit_pack_id="k1", credits=50,
                      amount_rials=1, gateway="mock", channel="web")
    db.add(payment)
    db.flush()
    CreditService(db).grant_purchase(payment)
    db.rollback()  # the caller decides; nothing was committed underneath it
    assert CreditService(db).balance("u1") == 0
    db.add(Payment(id="pay2", user_id="u1", credit_pack_id="k1", credits=50,
                   amount_rials=1, gateway="mock", channel="web"))
    db.flush()
    CreditService(db).grant_purchase(db.get(Payment, "pay2"))
    db.commit()
    assert CreditService(db).balance("u1") == 50
    _in_sync(db)


@pytest.mark.parametrize("units", [0, -1])
def test_non_positive_units_are_rejected_and_write_nothing(db, units):
    svc = CreditService(db)
    svc.grant("u1", 5, "x")
    with pytest.raises(ValueError):
        svc.spend("u1", "tutor.message", "r1", units=units)
    assert svc.balance("u1") == 5
    assert db.query(CreditLedgerEntry).filter_by(kind="spend").count() == 0
    _in_sync(db)


def test_grant_purchase_twice_for_one_payment_raises_and_rolls_back(db):
    db.add(Payment(id="pay1", user_id="u1", credit_pack_id="k1", credits=50,
                   amount_rials=1, gateway="mock", channel="web"))
    db.flush()
    svc = CreditService(db)
    svc.grant_purchase(db.get(Payment, "pay1"))
    db.commit()
    with pytest.raises(IntegrityError):
        svc.grant_purchase(db.get(Payment, "pay1"))
    db.rollback()
    assert svc.balance("u1") == 50
    _in_sync(db)
