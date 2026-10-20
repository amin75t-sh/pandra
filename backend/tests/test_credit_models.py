#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bamboo schema, and the one-off migration that lets a Payment buy a pack."""
import re

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from backend.app.database import Base, _relax_payment_plan_id
import backend.app.models.auth  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import (
    CreditBalance, CreditLedgerEntry, CreditLot, CreditPack, FeatureCreditPrice,
    Payment)


def _engine():
    return create_engine("sqlite://", connect_args={"check_same_thread": False},
                         poolclass=StaticPool)


@pytest.fixture
def db():
    eng = _engine()
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, autoflush=False, autocommit=False)()
    s.add(User(id="u1", phone="+989120000001"))
    s.commit()
    yield s
    s.close()


def test_a_spend_ref_cannot_be_charged_twice(db):
    db.add(CreditLedgerEntry(user_id="u1", delta=-1, kind="spend", ref="r1"))
    db.commit()
    db.add(CreditLedgerEntry(user_id="u1", delta=-1, kind="spend", ref="r1"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_a_spend_and_its_refund_share_a_ref(db):
    db.add(CreditLedgerEntry(user_id="u1", delta=-1, kind="spend", ref="r1"))
    db.add(CreditLedgerEntry(user_id="u1", delta=1, kind="refund", ref="r1"))
    db.commit()


def test_a_payment_credits_bamboo_at_most_once(db):
    db.add(CreditLedgerEntry(user_id="u1", delta=50, kind="purchase", payment_id="p1"))
    db.commit()
    db.add(CreditLedgerEntry(user_id="u1", delta=50, kind="purchase", payment_id="p1"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_rows_without_a_ref_do_not_collide(db):
    """NULL never equals NULL in a UNIQUE index, on SQLite and PostgreSQL."""
    db.add(CreditLedgerEntry(user_id="u1", delta=5, kind="grant", note="a"))
    db.add(CreditLedgerEntry(user_id="u1", delta=5, kind="grant", note="b"))
    db.commit()


def test_a_payment_can_buy_a_pack_instead_of_a_plan(db):
    db.add(CreditPack(id="k1", key="bamboo-50", title_fa="۵۰ بامبو",
                      credits=50, price_rials=200_000))
    db.add(Payment(user_id="u1", plan_id=None, credit_pack_id="k1", credits=50,
                   amount_rials=200_000, gateway="mock", channel="web"))
    db.commit()
    assert db.query(Payment).one().plan_id is None


def test_balance_and_price_rows(db):
    db.add(CreditBalance(user_id="u1", balance=7))
    db.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    db.commit()
    assert db.get(CreditBalance, "u1").balance == 7
    assert db.get(FeatureCreditPrice, "tutor.message").credits == 1


# ---- migration --------------------------------------------------------------
def _old_shape_engine():
    """`payments` exactly as a database created before this change has it:
    `plan_id NOT NULL`, its two indexes, both unique constraints, one row."""
    eng = _engine()
    Base.metadata.create_all(eng, tables=[User.__table__])
    # The migration leaves `PRAGMA foreign_keys=ON` on this single shared
    # connection, so the user must exist: otherwise every later insert would
    # fail on the foreign key and the unique-constraint checks below would
    # pass for the wrong reason.
    seed = sessionmaker(bind=eng)()
    seed.add(User(id="u1", phone="+989120000001"))
    seed.commit()
    seed.close()
    ddl = str(CreateTable(Payment.__table__).compile(eng))
    ddl, n = re.subn(r"(plan_id VARCHAR\(36\))", r"\1 NOT NULL", ddl, count=1)
    assert n == 1
    with eng.begin() as conn:
        conn.exec_driver_sql(ddl)
        for idx in Payment.__table__.indexes:
            idx.create(conn)
        conn.execute(text(
            "INSERT INTO payments (id, user_id, plan_id, amount_rials, gateway, "
            "gateway_ref, channel, status, purchase_token_hash, created_at) VALUES "
            "('p1', 'u1', 'plan1', 100, 'mock', 'ref1', 'web', 'paid', 'h1', CURRENT_TIMESTAMP)"))
    return eng


def _plan_id_nullable(eng) -> bool:
    col = next(c for c in inspect(eng).get_columns("payments") if c["name"] == "plan_id")
    return bool(col["nullable"])


def test_migration_relaxes_plan_id_and_keeps_rows_indexes_and_constraints():
    eng = _old_shape_engine()
    assert not _plan_id_nullable(eng)

    _relax_payment_plan_id(eng)
    _relax_payment_plan_id(eng)  # idempotent: the second run is a no-op

    assert _plan_id_nullable(eng)
    with eng.begin() as conn:
        assert conn.execute(text(
            "SELECT plan_id FROM payments WHERE id = 'p1'")).scalar() == "plan1"
        conn.execute(text(
            "INSERT INTO payments (id, user_id, plan_id, amount_rials, gateway, "
            "channel, status, created_at) VALUES "
            "('p2', 'u1', NULL, 1, 'mock', 'web', 'pending', CURRENT_TIMESTAMP)"))
    names = {i["name"] for i in inspect(eng).get_indexes("payments")}
    assert {"ix_payments_user_id", "ix_payments_plan_id"} <= names
    with pytest.raises(IntegrityError):  # uq_payment_gateway_ref survived
        with eng.begin() as conn:
            conn.execute(text(
                "INSERT INTO payments (id, user_id, plan_id, amount_rials, gateway, "
                "gateway_ref, channel, status, created_at) VALUES "
                "('p3', 'u1', 'x', 1, 'mock', 'ref1', 'web', 'paid', CURRENT_TIMESTAMP)"))
    with pytest.raises(IntegrityError):  # UNIQUE (purchase_token_hash) survived
        with eng.begin() as conn:
            conn.execute(text(
                "INSERT INTO payments (id, user_id, plan_id, amount_rials, gateway, "
                "channel, status, purchase_token_hash, created_at) VALUES "
                "('p4', 'u1', 'x', 1, 'mock', 'web', 'paid', 'h1', CURRENT_TIMESTAMP)"))


def test_migration_is_a_noop_on_a_fresh_database():
    eng = _engine()
    Base.metadata.create_all(eng)
    _relax_payment_plan_id(eng)
    assert _plan_id_nullable(eng)


def test_migration_is_a_noop_without_a_payments_table():
    _relax_payment_plan_id(_engine())


def test_credit_lot_ref_is_unique(db):
    db.add(CreditLot(user_id="u1", source="welcome", amount=70, remaining=70,
                     ref="welcome:u1"))
    db.commit()
    db.add(CreditLot(user_id="u1", source="welcome", amount=70, remaining=70,
                     ref="welcome:u1"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_credit_lot_null_refs_do_not_collide(db):
    db.add(CreditLot(user_id="u1", source="grant", amount=5, remaining=5))
    db.add(CreditLot(user_id="u1", source="grant", amount=5, remaining=5))
    db.commit()
