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
import backend.app.models.referral  # noqa: F401
from backend.app.errors import APIError
from backend.app.models.auth import User
from backend.app.models.referral import Referral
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
