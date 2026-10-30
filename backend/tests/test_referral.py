#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Referral codes and claim rules (docs/superpowers/specs/2026-10-20-referral-design.md)."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.progress  # noqa: F401
import backend.app.models.referral  # noqa: F401
from backend.app.errors import APIError
from backend.app.models.auth import User
from backend.app.models.billing import CreditPack, Payment, Plan
from backend.app.models.notification import Notification
from backend.app.models.referral import Referral
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.services.billing.billing_service import BillingService
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.progress_service import ProgressService
from backend.app.services.referral_service import (
    CODE_ALPHABET, CODE_LENGTH, ReferralService)

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


def _naive_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _user(db, uid, complete=False, age_days=0):
    u = User(id=uid, phone=f"+98912{abs(hash(uid)) % 10**7:07d}",
             created_at=_naive_now() - timedelta(days=age_days))
    if complete:
        u.display_name, u.grade, u.field = "Ali", "dahom", "riazi"
    db.add(u)
    db.commit()
    return u


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    _user(s, "inviter", complete=True, age_days=60)
    _user(s, "invitee")
    yield s
    s.close()


def _code(db, uid="inviter"):
    code = ReferralService(db).code_for(uid)
    db.commit()
    return code


def _err(fn, *a):
    with pytest.raises(APIError) as e:
        fn(*a)
    assert e.value.status_code == 400
    return e.value.code


def _user_of(db, uid):
    return db.get(User, uid)


def test_code_is_stable_and_uses_alphabet(db):
    svc = ReferralService(db)
    a, b = svc.code_for("inviter"), svc.code_for("inviter")
    assert a == b and len(a) == CODE_LENGTH == 6
    assert all(c in CODE_ALPHABET for c in a)


def test_claim_links_invitee_to_inviter(db):
    code = _code(db)
    ref = ReferralService(db).claim(_user_of(db, "invitee"), code)
    row = db.scalars(select(Referral)).one()
    assert row.id == ref.id
    assert (row.inviter_id, row.invitee_id, row.code) == ("inviter", "invitee", code)
    assert row.activated_at is None
    assert row.inviter_activation_rewarded is False


def test_claim_accepts_lowercase_and_spaces(db):
    code = _code(db)
    ReferralService(db).claim(_user_of(db, "invitee"), f" {code.lower()} ")
    assert db.scalars(select(Referral)).one().code == code


def test_claim_rejects_unknown_code(db):
    assert _err(ReferralService(db).claim, _user_of(db, "invitee"), "ZZZZZZ") == "REFERRAL_INVALID"


def test_claim_rejects_own_code(db):
    code = _code(db, "invitee")
    assert _err(ReferralService(db).claim, _user_of(db, "invitee"), code) == "REFERRAL_SELF"


def test_claim_rejects_completed_profile(db):
    code = _code(db)
    _user(db, "done", complete=True)
    assert _err(ReferralService(db).claim, _user_of(db, "done"), code) == "REFERRAL_NOT_ELIGIBLE"


def test_claim_rejects_account_older_than_7_days(db):
    code = _code(db)
    _user(db, "old", age_days=8)
    assert _err(ReferralService(db).claim, _user_of(db, "old"), code) == "REFERRAL_NOT_ELIGIBLE"


def test_claim_same_code_twice_is_idempotent(db):
    code = _code(db)
    svc, u = ReferralService(db), _user_of(db, "invitee")
    first = svc.claim(u, code)
    # profile finished between the retries: same code must still succeed
    u.display_name, u.grade, u.field = "Ali", "dahom", "riazi"
    db.commit()
    second = svc.claim(u, code.lower())
    assert second.id == first.id
    assert len(db.scalars(select(Referral)).all()) == 1


def test_claim_different_code_after_claim_is_rejected(db):
    code = _code(db)
    _user(db, "other", complete=True, age_days=30)
    other = _code(db, "other")
    svc, u = ReferralService(db), _user_of(db, "invitee")
    svc.claim(u, code)
    assert _err(svc.claim, u, other) == "REFERRAL_NOT_ELIGIBLE"


def test_check_does_not_write(db):
    code = _code(db)
    ReferralService(db).check(_user_of(db, "invitee"), code)
    assert db.scalars(select(Referral)).all() == []


# ---- rewards (Task 4) ------------------------------------------------------

def _claimed(db):
    """inviter -> invitee, claimed through the real flow."""
    ReferralService(db).claim(_user_of(db, "invitee"), _code(db))
    return db.scalars(select(Referral).where(Referral.invitee_id == "invitee")).one()


def _balance(db, uid):
    return CreditService(db).balance(uid)


def _in_sync(db, uid):
    svc = CreditService(db)
    assert svc.ledger_sum(uid) == svc.repo.all_lots_remaining(uid)


def _notes(db, uid):
    return db.scalars(select(Notification).where(Notification.user_id == uid)).all()


def _activate(db, uid="invitee", prev=1, new=2):
    ReferralService(db).on_level_reached(uid, prev, new)
    db.commit()


def test_reaching_level_2_rewards_both(db):
    _claimed(db)
    _activate(db)
    assert (_balance(db, "inviter"), _balance(db, "invitee")) == (30, 30)
    _in_sync(db, "inviter")
    _in_sync(db, "invitee")
    row = db.scalars(select(Referral)).one()
    assert row.activated_at is not None and row.inviter_activation_rewarded is True
    (to_inviter,), (to_invitee,) = _notes(db, "inviter"), _notes(db, "invitee")
    assert to_inviter.type == to_invitee.type == "referral_reward"
    assert to_inviter.title == "یکی از دوست‌هات به سطح ۲ رسید. ۳۰ بامبو گرفتی."
    assert to_invitee.title == "به سطح ۲ رسیدی و ۳۰ بامبوی هدیهٔ دعوت گرفتی."
    assert to_inviter.payload == to_invitee.payload == {"kind": "activation", "bamboo": 30}
    lot = CreditService(db).repo.lot_by_ref("referral:activate:inviter:invitee")
    assert lot.source == "referral" and lot.expires_at is None
    assert CreditService(db).repo.lot_by_ref("referral:activate:invitee:invitee") is not None


def test_level_jump_1_to_3_still_activates(db):
    _claimed(db)
    _activate(db, prev=1, new=3)
    assert (_balance(db, "inviter"), _balance(db, "invitee")) == (30, 30)


def test_level_change_not_crossing_2_does_nothing(db):
    _claimed(db)
    _activate(db, prev=1, new=1)
    _activate(db, prev=2, new=3)
    assert (_balance(db, "inviter"), _balance(db, "invitee")) == (0, 0)
    assert db.scalars(select(Referral)).one().activated_at is None


def test_user_without_inviter_gets_nothing(db):
    _activate(db)
    assert _balance(db, "invitee") == 0 and _notes(db, "invitee") == []


def test_activation_happens_once(db):
    _claimed(db)
    _activate(db)
    first = db.scalars(select(Referral)).one().activated_at
    # e.g. a level recomputed from scratch after a data fix
    _activate(db, prev=1, new=3)
    assert (_balance(db, "inviter"), _balance(db, "invitee")) == (30, 30)
    assert len(_notes(db, "inviter")) == len(_notes(db, "invitee")) == 1
    assert db.scalars(select(Referral)).one().activated_at == first


def _rewarded_invitees(db, n, activated_at):
    for i in range(n):
        uid = f"old{i}"
        _user(db, uid)
        db.add(Referral(inviter_id="inviter", invitee_id=uid, code="XXXXXX",
                        activated_at=activated_at, inviter_activation_rewarded=True))
    db.commit()


def test_monthly_cap_stops_inviter_not_invitee(db):
    _rewarded_invitees(db, 10, _naive_now())
    _claimed(db)
    _activate(db)
    assert (_balance(db, "inviter"), _balance(db, "invitee")) == (0, 30)
    row = db.scalars(select(Referral).where(Referral.invitee_id == "invitee")).one()
    assert row.activated_at is not None and row.inviter_activation_rewarded is False
    assert _notes(db, "inviter") == [] and len(_notes(db, "invitee")) == 1
    _in_sync(db, "invitee")


def test_monthly_cap_counts_only_this_jalali_month(db):
    _rewarded_invitees(db, 10, _naive_now() - timedelta(days=40))
    _claimed(db)
    _activate(db)
    assert (_balance(db, "inviter"), _balance(db, "invitee")) == (30, 30)


def _plan(db, key="pro"):
    plan = Plan(key=key, title_fa="پرو", price_rials=1000, duration_days=30)
    db.add(plan)
    db.commit()
    return plan


def _settle(db, gateway="zarinpal", plan=None, pack=None):
    p = Payment(user_id="invitee", amount_rials=1000, gateway=gateway,
                plan_id=plan.id if plan else None,
                credit_pack_id=pack.id if pack else None,
                credits=pack.credits if pack else None)
    db.add(p)
    db.flush()
    BillingService(db).settle(p)
    db.commit()
    return p


def test_paid_plan_rewards_inviter_50_once(db):
    _claimed(db)
    plan = _plan(db)
    _settle(db, "bazaar", plan)
    sub_at = db.scalars(select(Referral)).one().subscribed_at
    assert sub_at is not None
    # a renewal or a store re-verify settles again for the same invitee
    _settle(db, "bazaar", plan)
    _settle(db, "zarinpal", plan)
    assert _balance(db, "inviter") == 50 and _balance(db, "invitee") == 0
    _in_sync(db, "inviter")
    (note,) = _notes(db, "inviter")
    assert note.type == "referral_reward"
    assert note.title == "یکی از دوست‌هات اشتراک خرید. ۵۰ بامبو گرفتی."
    assert note.payload == {"kind": "subscription", "bamboo": 50}
    assert db.scalars(select(Referral)).one().subscribed_at == sub_at
    lot = CreditService(db).repo.lot_by_ref("referral:subscribe:inviter:invitee")
    assert lot.source == "referral" and lot.expires_at is None


def test_mock_gateway_and_pack_purchase_give_nothing(db):
    _claimed(db)
    _settle(db, "mock", _plan(db))
    pack = CreditPack(key="p10", title_fa="۱۰", credits=10, price_rials=1000)
    db.add(pack)
    db.commit()
    _settle(db, "zarinpal", pack=pack)
    assert _balance(db, "inviter") == 0 and _notes(db, "inviter") == []
    assert db.scalars(select(Referral)).one().subscribed_at is None


def test_plan_paid_before_claim_makes_later_renewal_pay_nothing(db):
    # paid a real plan first (raw API, profile still incomplete), claimed later:
    # the next settle is a renewal, not the first subscription
    plan = _plan(db)
    _settle(db, "zarinpal", plan)
    _claimed(db)
    _settle(db, "zarinpal", plan)
    assert _balance(db, "inviter") == 0 and _notes(db, "inviter") == []
    assert CreditService(db).repo.lot_by_ref("referral:subscribe:inviter:invitee") is None


def test_mock_plan_before_claim_does_not_block_first_real_plan(db):
    plan = _plan(db)
    _settle(db, "mock", plan)
    _claimed(db)
    _settle(db, "bazaar", plan)
    assert _balance(db, "inviter") == 50


def test_paid_plan_without_inviter_gives_nothing(db):
    _settle(db, "zarinpal", _plan(db))
    assert _balance(db, "inviter") == 0


def test_plan_before_level_2_pays_50_immediately(db):
    _claimed(db)
    _settle(db, "myket", _plan(db))
    assert _balance(db, "inviter") == 50
    assert db.scalars(select(Referral)).one().activated_at is None
    _activate(db)
    assert (_balance(db, "inviter"), _balance(db, "invitee")) == (80, 30)
    _in_sync(db, "inviter")


def test_award_through_progress_service_triggers_activation(db):
    _claimed(db)
    svc = ProgressService(ProgressRepository(db), daily_cap=10_000)
    for i in range(4):  # 4 x 30 = 120 XP, level 2 at 100
        out = svc.award("invitee", event_type="lesson_completed", idempotency_key=f"k{i}")
    assert out["currentLevel"] == 2
    assert (_balance(db, "inviter"), _balance(db, "invitee")) == (30, 30)
    # a replayed award is answered from the ledger and triggers nothing
    svc.award("invitee", event_type="lesson_completed", idempotency_key="k3")
    assert (_balance(db, "inviter"), _balance(db, "invitee")) == (30, 30)
    assert len(_notes(db, "invitee")) == 1
    _in_sync(db, "inviter")
    _in_sync(db, "invitee")


def test_referral_bamboo_counts_as_purchased_in_breakdown(db):
    _claimed(db)
    _activate(db)
    b = CreditService(db).breakdown("invitee")
    assert b["balance"] == 30 and b["purchased"] == 30 and b["free"] == 0


def test_the_monthly_cap_is_counted_under_the_inviters_lock(db, monkeypatch):
    """Two invitees reaching level 2 at once would both count the inviter's
    month before either wrote, and both be paid past the cap (audit
    2026-10-27, A15). The lock is PostgreSQL's; this proves it is taken, on
    the inviter, before the count."""
    from backend.app.repositories.billing_repository import BillingRepository
    events = []
    monkeypatch.setattr(BillingRepository, "lock_user",
                        lambda self, uid: events.append(("lock", uid)))
    real_count = ReferralService.rewarded_this_month
    monkeypatch.setattr(ReferralService, "rewarded_this_month",
                        lambda self, uid: (events.append(("count", uid)),
                                           real_count(self, uid))[1])
    _claimed(db)
    _activate(db)
    assert events[:2] == [("lock", "inviter"), ("count", "inviter")]
