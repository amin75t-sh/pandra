from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import DiscountCode, DiscountRedemption, Payment

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


def _fresh():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    return _Session()


def _code(**over):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    fields = dict(code="YALDA25", title_fa="یلدا", kind="percent", value=25,
                  valid_from=now, valid_to=now + timedelta(days=2))
    fields.update(over)
    return DiscountCode(**fields)


def test_discount_code_defaults():
    db = _fresh()
    code = _code()
    db.add(code)
    db.commit()
    db.refresh(code)
    assert code.is_active is True
    assert code.paid_uses == 0
    assert code.max_uses_per_user == 1
    assert code.max_uses is None
    assert code.scope_plan_ids == []
    assert code.scope_credit_pack_ids == []


def test_discount_code_is_unique():
    db = _fresh()
    db.add(_code())
    db.commit()
    db.add(_code(title_fa="تکراری"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_one_redemption_per_payment():
    db = _fresh()
    code = _code()
    db.add(code)
    db.commit()
    db.add(DiscountRedemption(code_id=code.id, user_id="u1", payment_id="p1",
                              amount_rials=100, status="reserved"))
    db.commit()
    db.add(DiscountRedemption(code_id=code.id, user_id="u1", payment_id="p1",
                              amount_rials=100, status="paid"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_payment_carries_nullable_discount_columns():
    db = _fresh()
    payment = Payment(user_id="u1", gateway="bazaar", channel="bazaar",
                      status="pending", amount_rials=1000)
    db.add(payment)
    db.commit()
    db.refresh(payment)
    assert payment.discount_code_id is None
    assert payment.discount_amount_rials is None
