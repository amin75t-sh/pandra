#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B1 · free credit ledger policy v2 acceptance scenarios."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import (
    CreditLedgerEntry, CreditLot, FeatureCreditPrice, Plan, Subscription)
from backend.app.repositories.auth_repository import AuthRepository
from backend.app.services.auth_service import AuthService
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.billing import free_credit_policy as policy

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)

# Tehran midnight of 1405-01-01 (2026-03-21) in UTC.
POLICY_START = "2026-03-20T20:30:00+00:00"
FARVARDIN_5 = datetime(2026, 3, 25, 8, 0, 0)     # 1405-01-05 Tehran
ORDIBEHESHT_1 = date(2026, 4, 21)                # 1405-02-01
ORDIBEHESHT_15 = date(2026, 5, 5)
KHORDAD_15 = date(2026, 6, 5)


@pytest.fixture
def db(monkeypatch):
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.setattr(settings, "FREE_CREDIT_POLICY_ENABLED", True)
    monkeypatch.setattr(settings, "FREE_CREDIT_POLICY_STARTED_AT", POLICY_START)
    monkeypatch.setattr(settings, "FREE_CREDIT_WELCOME", 30)
    monkeypatch.setattr(settings, "FREE_CREDIT_MONTHLY", 10)
    monkeypatch.setattr(settings, "FREE_CREDIT_CAP", 1000)
    s = _Session()
    s.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               welcome_credits=30, period_credits=10,
               limits={"tutor.message": {}, "tutor.image_read": {},
                       "roadmap.generate": {}}))
    s.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    s.commit()
    try:
        yield s
    finally:
        s.close()


def _user(db, uid="u1", created_at=FARVARDIN_5, phone=None):
    user = User(id=uid, phone=phone or f"+98912{abs(hash(uid)) % 10**7:07d}",
                created_at=created_at, display_name="دانش‌آموز",
                grade="یازدهم", field="تجربی")
    db.add(user)
    db.commit()
    return user


def _welcome_lots(db, uid="u1"):
    return db.query(CreditLot).filter_by(user_id=uid, source="welcome").all()


def _monthly_lots(db, uid="u1"):
    return db.query(CreditLot).filter_by(user_id=uid, source="free_monthly").all()


def _ledger(db, uid="u1", kind=None):
    q = db.query(CreditLedgerEntry).filter_by(user_id=uid)
    if kind:
        q = q.filter_by(kind=kind)
    return q.all()


def _in_sync(db, uid="u1"):
    svc = CreditService(db)
    assert svc.ledger_sum(uid) == svc.repo.all_lots_remaining(uid)


# ---- scenario 1: first login, re-login, repeated requests same month -------

def test_first_login_then_relogin_and_repeated_requests_same_month(db, monkeypatch):
    # Use the real clock so verify_otp's user.created_at is after the boundary.
    monkeypatch.setattr(settings, "FREE_CREDIT_POLICY_STARTED_AT",
                        "2020-01-01T00:00:00+00:00")
    auth = AuthService(AuthRepository(db))
    phone = "+989120000123"
    first = auth.request_otp(phone)
    verified = auth.verify_otp(phone, first.dev_code)
    assert verified.is_new_user is True
    uid = db.query(User).filter_by(phone=phone).one().id
    assert CreditService(db).balance(uid) == 30
    assert len(_welcome_lots(db, uid)) == 1

    # Re-login: no second gift.
    second = auth.request_otp(phone)
    again = auth.verify_otp(phone, second.dev_code)
    assert again.is_new_user is False
    assert CreditService(db).balance(uid) == 30
    assert len(_welcome_lots(db, uid)) == 1

    # Several requests in the same month: still no 10-unit monthly charge.
    for _ in range(4):
        policy.ensure_free_credit_state(db, uid, today=date(2026, 12, 25))
        EntitlementService(db).check(uid, "tutor.message")
    assert _monthly_lots(db, uid) == []
    assert len(_ledger(db, uid, "welcome")) == 1
    assert CreditService(db).balance(uid) == 30
    _in_sync(db, uid)


# ---- scenario 2: month boundary balances 0, 4, 10, 30 ----------------------

@pytest.mark.parametrize("start_balance,expected", [(0, 10), (4, 14), (10, 20), (30, 40)])
def test_next_month_adds_full_10_and_preserves_balance(db, start_balance, expected):
    user = _user(db)
    assert policy.grant_welcome(db, user, now=FARVARDIN_5, commit=True)
    svc = CreditService(db)
    if start_balance < 30:
        svc.grant(user.id, -(30 - start_balance), "test adjust")
    assert svc.balance(user.id) == start_balance
    result = policy.ensure_free_credit_state(
        db, user.id, today=ORDIBEHESHT_1, now=datetime(2026, 4, 21, 8, 0))
    assert result["granted"] == ["140502"]
    assert svc.balance(user.id) == expected
    assert len(_monthly_lots(db, user.id)) == 1
    _in_sync(db, user.id)


# ---- scenario 3: last day of Esfand + leap year + re-run batch -------------

def test_last_day_of_esfand_crosses_leap_year_to_one_farvardin_charge(db, monkeypatch):
    monkeypatch.setattr(settings, "FREE_CREDIT_POLICY_STARTED_AT",
                        "2025-01-01T00:00:00+00:00")
    # 1403 is a leap year: Esfand 30 = 2025-03-20 (Tehran midday).
    esfand_30 = datetime(2025, 3, 20, 9, 0, 0)
    user = _user(db, created_at=esfand_30)
    farvardin_1 = date(2025, 3, 21)   # 1404-01-01
    first = policy.ensure_free_credit_state(
        db, user.id, today=farvardin_1, now=datetime(2025, 3, 21, 9, 0))
    assert first["welcome"] is True
    assert first["granted"] == ["140401"]
    assert CreditService(db).balance(user.id) == 40

    # Re-running the periodic job on the same month must not duplicate.
    summary = policy.apply_monthly_batch(
        db, as_of=datetime(2025, 3, 21, 12, 0), batch_size=50)
    assert summary["monthly_grants"] == 0
    farvardin_refs = [l.ref for l in _monthly_lots(db, user.id)]
    assert farvardin_refs == [f"free:{user.id}:140401"]
    assert len(_ledger(db, user.id, "free_monthly")) == 1
    _in_sync(db, user.id)


# ---- scenario 4: two missed months + batch catch-up -----------------------

def test_two_missed_months_give_two_independent_grants(db):
    user = _user(db)
    assert policy.grant_welcome(db, user, now=FARVARDIN_5, commit=True)
    CreditService(db).grant(user.id, -26, "test adjust")
    assert CreditService(db).balance(user.id) == 4

    summary = policy.apply_monthly_batch(
        db, as_of=datetime(2026, 6, 5, 9, 0), batch_size=50)
    assert summary["monthly_grants"] == 2
    assert summary["done"] is True
    assert CreditService(db).balance(user.id) == 24
    refs = sorted(l.ref for l in _monthly_lots(db, user.id))
    assert refs == [f"free:{user.id}:140502", f"free:{user.id}:140503"]
    deltas = sorted(e.delta for e in _ledger(db, user.id, "free_monthly"))
    assert deltas == [10, 10]
    # Running again is a no-op.
    again = policy.apply_monthly_batch(
        db, as_of=datetime(2026, 6, 5, 9, 0), batch_size=50)
    assert again["monthly_grants"] == 0
    assert CreditService(db).balance(user.id) == 24
    _in_sync(db, user.id)


def test_zero_amount_month_record_blocks_a_second_grant(db):
    user = _user(db)
    assert policy.grant_welcome(db, user, now=FARVARDIN_5, commit=True)
    CreditService(db).grant(user.id, -26, "test adjust")   # balance 4
    svc = CreditService(db)
    assert svc.add_granted_lot(
        user.id, "free_monthly", 0, f"free:{user.id}:140502",
        note="policy:v2")
    db.commit()
    policy.ensure_free_credit_state(db, user.id, today=KHORDAD_15,
                                    now=datetime(2026, 6, 5, 9, 0))
    # Ordibehesht had a zero record; only Khordad gets the +10.
    assert svc.balance(user.id) == 14
    amounts = sorted(l.amount for l in _monthly_lots(db, user.id))
    assert amounts == [0, 10]
    _in_sync(db, user.id)


# ---- scenario 5: pre-policy account, no welcome history --------------------

def test_pre_policy_account_gets_no_new_welcome_and_starts_next_month(db):
    old_created = datetime(2026, 2, 1, 8, 0, 0)
    user = _user(db, created_at=old_created)
    svc = CreditService(db)
    assert svc.add_granted_lot(user.id, "purchase", 5,
                               f"purchase:{user.id}") is True
    db.commit()

    # Still in Farvardin (the boundary month): no welcome, no monthly yet.
    first = policy.ensure_free_credit_state(
        db, user.id, today=date(2026, 3, 25),
        now=datetime(2026, 3, 25, 9, 0))
    assert first["welcome"] is False
    assert first["granted"] == []
    assert _welcome_lots(db, user.id) == []
    assert svc.balance(user.id) == 5

    # Ordibehesht: +10, still no welcome; preserved purchase lot.
    second = policy.ensure_free_credit_state(
        db, user.id, today=ORDIBEHESHT_1,
        now=datetime(2026, 4, 21, 9, 0))
    assert second["welcome"] is False
    assert second["granted"] == ["140502"]
    assert svc.balance(user.id) == 15
    assert _welcome_lots(db, user.id) == []
    assert len(_ledger(db, user.id, "welcome")) == 0
    _in_sync(db, user.id)


# ---- scenario 6: concurrent monthly + access check --------------------------

def test_monthly_batch_and_access_check_write_one_row_per_user_month(db):
    user = _user(db)
    policy.ensure_free_credit_state(db, user.id, today=KHORDAD_15,
                                    now=datetime(2026, 6, 5, 9, 0))
    policy.apply_monthly_batch(db, as_of=datetime(2026, 6, 5, 10, 0),
                               batch_size=50)
    policy.ensure_free_credit_state(db, user.id, today=KHORDAD_15,
                                    now=datetime(2026, 6, 5, 11, 0))
    # One welcome + two monthly rows (Ordibehesht, Khordad), no duplicates.
    assert len(_ledger(db, user.id, "welcome")) == 1
    assert len(_ledger(db, user.id, "free_monthly")) == 2
    assert CreditService(db).balance(user.id) == 50
    _in_sync(db, user.id)


# ---- scenario 7: independent balances (purchase / referral / plan change) ---

def test_purchase_referral_balances_and_plan_edits_are_independent(db):
    user = _user(db)
    policy.ensure_free_credit_state(db, user.id, today=FARVARDIN_5,
                                    now=FARVARDIN_5)
    svc = CreditService(db)
    svc.grant(user.id, -5, "adjust")                    # welcome 30 -> 25
    assert svc.add_granted_lot(user.id, "purchase", 50,
                               f"purchase:{user.id}") is True
    assert svc.add_granted_lot(user.id, "referral", 20,
                               f"referral:{user.id}") is True
    db.commit()
    assert svc.balance(user.id) == 95
    assert svc.breakdown(user.id)["purchased"] == 70
    assert svc.breakdown(user.id)["free"] == 25

    policy.ensure_free_credit_state(db, user.id, today=ORDIBEHESHT_1,
                                    now=datetime(2026, 4, 21, 9, 0))
    assert svc.balance(user.id) == 105
    assert svc.breakdown(user.id)["free"] == 35

    # Editing the free plan does not re-grant, top up, or touch others.
    plan = db.query(Plan).filter_by(key="free").one()
    plan.welcome_credits = 999
    plan.period_credits = 500
    db.commit()
    policy.ensure_free_credit_state(db, user.id, today=ORDIBEHESHT_1,
                                    now=datetime(2026, 4, 21, 10, 0))
    assert svc.balance(user.id) == 105
    assert len(_monthly_lots(db, user.id)) == 1
    assert len(_welcome_lots(db, user.id)) == 1
    _in_sync(db, user.id)


# ---- eligibility exclusions -------------------------------------------------

def _subscribe(db, user_id, *, bamboo=True, starts_at, ends_at, status="active"):
    sub = Subscription(
        user_id=user_id, plan_id="pro", status=status,
        starts_at=starts_at, ends_at=ends_at,
        plan_key_snapshot="pro", price_rials_snapshot=1,
        limits_snapshot={},
        period_credits_snapshot=100 if bamboo else None)
    db.add(sub)
    db.commit()
    return sub


def test_bamboo_subscription_months_are_excluded_but_legacy_sub_is_not(db):
    user = _user(db)
    policy.ensure_free_credit_state(db, user.id, today=FARVARDIN_5,
                                    now=FARVARDIN_5)
    # Active bamboo subscription overlaps Ordibehesht only.
    _subscribe(db, user.id, bamboo=True,
               starts_at=datetime(2026, 4, 21, 0, 0),
               ends_at=datetime(2026, 5, 10, 0, 0))
    result = policy.ensure_free_credit_state(
        db, user.id, today=KHORDAD_15, now=datetime(2026, 6, 5, 9, 0))
    assert result["excluded"] == ["140502"]
    assert result["granted"] == ["140503"]
    assert CreditService(db).balance(user.id) == 40

    # Legacy quota subscription (period snapshot None) keeps the exception.
    user2 = _user(db, uid="u2")
    policy.ensure_free_credit_state(db, user2.id, today=FARVARDIN_5,
                                    now=FARVARDIN_5)
    _subscribe(db, user2.id, bamboo=False,
               starts_at=datetime(2026, 4, 20, 0, 0),
               ends_at=datetime(2026, 5, 20, 0, 0))
    res2 = policy.ensure_free_credit_state(
        db, user2.id, today=ORDIBEHESHT_1, now=datetime(2026, 4, 21, 9, 0))
    assert res2["excluded"] == []
    assert res2["granted"] == ["140502"]
    assert CreditService(db).balance(user2.id) == 40


def test_policy_disabled_stops_grants_and_does_not_resume_old_top_up(db, monkeypatch):
    monkeypatch.setattr(settings, "FREE_CREDIT_POLICY_ENABLED", False)
    user = _user(db)
    result = policy.ensure_free_credit_state(db, user.id, today=ORDIBEHESHT_1)
    assert result["welcome"] is False and result["granted"] == []
    EntitlementService(db).snapshot(user.id)
    assert db.query(CreditLot).filter_by(user_id=user.id).count() == 0


# ---- pre-migration report (read-only) ---------------------------------------

def test_migration_report_is_read_only_and_counts_everything(db):
    old = _user(db, uid="old", created_at=datetime(2026, 2, 1, 8, 0))
    new = _user(db, uid="new", created_at=FARVARDIN_5)
    with_welcome = _user(db, uid="wel", created_at=FARVARDIN_5)
    as_of = datetime(2026, 3, 25, 9, 0)
    svc = CreditService(db)
    assert svc.add_granted_lot(with_welcome.id, "welcome", 30,
                               f"welcome:{with_welcome.id}") is True
    assert svc.add_granted_lot(old.id, "free_monthly", 10,
                               f"free:{old.id}:140501", note="legacy") is True
    db.commit()
    _subscribe(db, old.id, bamboo=True,
               starts_at=datetime(2026, 3, 1), ends_at=datetime(2026, 4, 1))
    _subscribe(db, new.id, bamboo=False,
               starts_at=datetime(2026, 3, 1), ends_at=datetime(2026, 4, 1))
    _subscribe(db, with_welcome.id, bamboo=True,
               starts_at=datetime(2026, 4, 1), ends_at=datetime(2026, 3, 1))  # invalid/ambiguous
    db.commit()
    before_lots = db.query(CreditLot).count()
    before_entries = db.query(CreditLedgerEntry).count()

    report = policy.migration_report(db, as_of=as_of)
    assert report["read_only"] is True
    assert db.query(CreditLot).count() == before_lots
    assert db.query(CreditLedgerEntry).count() == before_entries
    counts = report["counts"]
    assert counts["total_users"] == 3
    assert counts["pre_policy_accounts"] == 1
    assert counts["post_policy_accounts"] == 2
    assert counts["welcome_lot_accounts"] == 1
    assert counts["post_policy_accounts_without_welcome"] == 1   # «new»
    assert counts["current_month_charge_rows"] == 1
    assert counts["deferred_welcome_now"] == 1                   # «old» has no welcome
    assert counts["active_bamboo_subscriptions"] >= 1
    assert counts["active_legacy_subscriptions"] >= 1
    assert report["free_plan"]["welcome_credits"] == 30
    assert report["free_plan"]["period_credits"] == 10
    assert report["policy"]["version"] == "v2"
    assert report["estimate"]["welcome_units"] == 30
    assert report["ambiguous"]["count"] >= 1


def test_rollback_uses_compensating_rows_and_keeps_history(db):
    user = _user(db)
    policy.ensure_free_credit_state(db, user.id, today=FARVARDIN_5,
                                    now=FARVARDIN_5)
    policy.ensure_free_credit_state(db, user.id, today=ORDIBEHESHT_1,
                                    now=datetime(2026, 4, 21, 9, 0))
    svc = CreditService(db)
    assert svc.spend(user.id, "tutor.message", "r1", units=5) is True
    assert svc.balance(user.id) == 35
    lots_before = db.query(CreditLot).count()
    entries_before = db.query(CreditLedgerEntry).count()

    dry = policy.reverse_policy_grants(db, dry_run=True)
    assert dry["count"] == 2 and dry["units"] == 35
    assert db.query(CreditLedgerEntry).count() == entries_before

    applied = policy.reverse_policy_grants(db, dry_run=False)
    assert applied["count"] == 2 and applied["units"] == 35
    assert svc.balance(user.id) == 0
    assert db.query(CreditLot).count() == lots_before      # history kept
    assert db.query(CreditLedgerEntry).count() == entries_before + 2
    _in_sync(db, user.id)
    again = policy.reverse_policy_grants(db, dry_run=False)
    assert again["count"] == 0


# ---- B2: real ledger facts in the billing snapshot + gift funnel ------------

def test_snapshot_reports_real_welcome_and_monthly_grant_facts(db, monkeypatch):
    from backend.app.services.analytics import events as ev
    monkeypatch.setattr(settings, "FREE_CREDIT_POLICY_STARTED_AT",
                        "2020-01-01T00:00:00+00:00")
    now = datetime(2026, 12, 23, 9, 0, 0)
    user = _user(db, created_at=now)
    policy.ensure_free_credit_state(db, user.id, today=date(2026, 12, 23), now=now)
    snap = EntitlementService(db).snapshot(user.id)
    fc = snap["free_credit"]
    assert fc["policy_enabled"] is True
    assert fc["welcome"]["granted"] is True and fc["welcome"]["amount"] == 30
    assert fc["welcome"]["seen"] is False
    # First login month has no monthly grant yet.
    assert fc["monthly"]["granted"] is False
    assert fc["monthly"]["amount"] == 0

    # Record a real current-month grant: the snapshot then reports it.
    from backend.app.services.billing import windows
    jy, jm = windows.jalali_year_month(date(2026, 12, 23))
    ref = f"free:{user.id}:{jy:04d}{jm:02d}"
    assert CreditService(db).add_granted_lot(
        user.id, "free_monthly", 10, ref, note="policy:v2") is True
    db.commit()
    snap2 = EntitlementService(db).snapshot(user.id)
    assert snap2["free_credit"]["monthly"]["granted"] is True
    assert snap2["free_credit"]["monthly"]["amount"] == 10
    assert snap2["free_credit"]["monthly"]["ref"] == ref


def test_gift_funnel_and_insufficient_credit_stalls(db, monkeypatch):
    from backend.app.services.analytics import events as ev
    monkeypatch.setattr(settings, "FREE_CREDIT_POLICY_STARTED_AT",
                        "2020-01-01T00:00:00+00:00")
    now = datetime(2026, 12, 23, 9, 0, 0)
    u1 = _user(db, uid="f1", created_at=now)
    u2 = _user(db, uid="f2", created_at=now)
    for u in (u1, u2):
        policy.ensure_free_credit_state(db, u.id, today=date(2026, 12, 23), now=now)
    ev.record_event(db, "f1", "welcome_gift_seen", commit=True)
    ev.record_event(db, "f1", "tutor_entered", commit=True)
    ev.record_event(db, "f1", "question_accepted", session_id="s1",
                    message_id="m1", commit=True)
    ev.record_event(db, "f1", "valid_continuation", session_id="s1",
                    message_id="m2", commit=True)
    ev.record_event(db, "f2", "welcome_gift_seen", commit=True)
    ev.record_event(db, "f2", "send_error", session_id="s2",
                    meta={"error_code": "INSUFFICIENT_CREDITS"}, commit=True)
    funnel = ev.welcome_gift_funnel(db)
    assert funnel["gifts_recorded"] == 2
    assert funnel["gift_seen"] == 2
    assert funnel["entered_tutor"] == 1
    assert funnel["question_sent"] == 1
    assert funnel["continued_in_same_session"] == 1
    assert funnel["insufficient_credit_stalls"] == 1
    assert funnel["insufficient_credit_stall_pct"] == 50.0
    assert funnel["value"]["welcome_amount"] == 30
    assert funnel["value"]["tutor_message_price"] == 1
    assert funnel["value"]["questions_affordable"] == 30


# ---- free bamboo cap (10) --------------------------------------------------

def test_monthly_grant_respects_free_cap(db, monkeypatch):
    monkeypatch.setattr(settings, "FREE_CREDIT_CAP", 10)
    monkeypatch.setattr(settings, "FREE_CREDIT_WELCOME", 10)
    monkeypatch.setattr(settings, "FREE_CREDIT_MONTHLY", 5)
    user = _user(db)
    svc = CreditService(db)
    assert policy.grant_welcome(db, user, now=FARVARDIN_5, commit=True)
    assert svc.balance(user.id) == 10

    # Already at the cap: the month is still recorded (amount 0), no extra.
    res = policy.ensure_free_credit_state(
        db, user.id, today=ORDIBEHESHT_1, now=datetime(2026, 4, 21, 8, 0))
    assert res["granted"] == ["140502"]
    assert svc.balance(user.id) == 10
    assert [l.amount for l in _monthly_lots(db, user.id)] == [0]
    _in_sync(db, user.id)

    # After spending 2, next month adds only the 2 of room (not the full 5).
    svc.grant(user.id, -2, "test adjust")
    assert svc.balance(user.id) == 8
    res2 = policy.ensure_free_credit_state(
        db, user.id, today=KHORDAD_15, now=datetime(2026, 6, 5, 9, 0))
    assert res2["granted"] == ["140503"]
    assert svc.balance(user.id) == 10
    assert sorted(l.amount for l in _monthly_lots(db, user.id)) == [0, 2]
    _in_sync(db, user.id)


def test_cap_free_bamboo_reduces_only_free_lots(db, monkeypatch):
    monkeypatch.setattr(settings, "FREE_CREDIT_CAP", 10)
    user = _user(db)
    svc = CreditService(db)
    assert svc.add_granted_lot(user.id, "welcome", 30, f"welcome:{user.id}") is True
    assert svc.add_granted_lot(user.id, "purchase", 7, f"purchase:{user.id}") is True
    db.commit()
    assert svc.cap_free_bamboo(user.id, 10) == 20
    b = svc.breakdown(user.id)
    assert b["free"] == 10 and b["purchased"] == 7 and b["balance"] == 17
    assert svc.cap_free_bamboo(user.id, 10) == 0  # idempotent
    _in_sync(db, user.id)
