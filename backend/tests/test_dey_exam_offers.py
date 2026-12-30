from collections import Counter
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.database import Base
from backend.app.models.account import UserSettings
from backend.app.models.auth import User
from backend.app.models.billing import Payment, Plan, Subscription, UsageCounter
from backend.app.services.billing import billing_service
from backend.scripts import dey_exam_offers as offers

NOW = datetime(2026, 12, 25, 21, 30)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        for i in range(19):
            uid = str(i)
            session.add(User(id=uid, phone=f"+989000000{i:03}", is_admin=i == 12,
                             display_name="تست" if i == 13 else "دانش‌آموز",
                             grade={10: "دهم", 14: "هفتم", 15: "سوم دبستان", 16: None}.get(i, "دوازدهم")))
            session.add(UsageCounter(user_id=uid, day=NOW.date(),
                                     feature_key="tutor.message", count=i+1))
        session.add(UserSettings(user_id="17", smart_reminders=False))
        session.add(Payment(user_id="18", gateway="bazaar", status="paid",
                            created_at=NOW, amount_rials=20000))
        session.add(Payment(user_id="0", gateway="bazaar", status="pending",
                            created_at=NOW, amount_rials=20000))
        session.add(Plan(id="one", key="one", title_fa="طرح", price_rials=20000))
        session.add(Subscription(user_id="11", plan_id="one", plan_key_snapshot="one",
                                 ends_at=NOW + timedelta(days=5)))
        session.commit()
        yield session


def test_preview_is_read_only_and_eligibility_is_grade_specific(db):
    groups, rows = offers.audience(db, NOW)
    assert groups == {"primary": 1, "middle": 1, "unknown": 1, "high": 16}
    assert [r.id for r in rows] == ["0"] + [str(i) for i in range(10, 0, -1)]
    assert offers.segment("پایه ۱۲") == "high"
    assert offers.segment("بیستم") == "unknown"
    assert offers.batch(db) == []
    with pytest.raises(ValueError):
        offers.issue(db, rows, 10, NOW)
    assert offers.batch(db) == []


def test_replay_preserves_personal_codes_and_drafts(db):
    _, rows = offers.audience(db, NOW)
    codes = offers.issue(db, rows, 11, NOW)
    db.commit()
    before = {c.user_id: c.code for c in codes}
    assert Counter(c.value for c in codes) == {25: 1, 35: 10}
    assert next(c.value for c in codes if c.user_id == "0") == 35
    assert next(c.value for c in codes if c.user_id == "10") == 25
    replay = offers.issue(db, rows[::-1], 11, NOW)
    assert {c.user_id: c.code for c in replay} == before
    for c in codes:
        msg = offers.draft(c.value, c.code)
        assert msg.startswith("می‌دونیم روزهای امتحان چقدر می‌تونه پراسترس باشه!")
        percent = {25: "۲۵", 35: "۳۵"}[c.value]
        assert f"{percent}٪ تخفیف ویژه امتحانات دی‌ماه" in msg
        assert "لغو" not in msg
        assert msg.endswith(f"با کد {c.code}\n\nفقط ۲ روز فرصت داری! از کدت استفاده کنی")
        assert c.max_uses == c.max_uses_per_user == 1


@pytest.mark.parametrize("school,opening,detail", [
    ("primary", "هوش مصنوعی پاندرا از امروز برای دانش‌آموزان دبستانی هم فعاله!",
     "پاندرا توی تمام مسیر درس خوندن همراهته."),
    ("middle", "پاندرا حالا برای دانش‌آموزان متوسطه اول هم فعاله!",
     "آموزش دقیقاً مطابق کتاب‌های درسی، نه کمتر، نه بیشتر!"),
])
def test_other_drafts_keep_original_copy_without_issuing_codes(db, school, opening, detail):
    msg = offers.draft(25, "TESTDEY6", school=school)
    assert msg.startswith(opening) and detail in msg
    assert "۲۵٪" in msg and "با کد TESTDEY6" in msg and "لغو" not in msg
    assert msg.endswith("با کد TESTDEY6\n\nفقط ۲ روز فرصت داری! از کدت استفاده کنی")
    assert offers.batch(db) == []


def test_special_selection_never_backfills_from_other_grades(db):
    db.get(User, "2").grade = "یازدهم"
    db.flush()
    _, rows = offers.audience(db, NOW)
    with pytest.raises(ValueError, match="grade 12"):
        offers.issue(db, rows, 11, NOW)
    assert offers.batch(db) == []


def test_bazaar_validates_owner_time_and_amount(db, monkeypatch):
    _, rows = offers.audience(db, NOW)
    codes = offers.issue(db, rows, 11, NOW)
    assert offers.START == datetime(2026, 12, 27, 14, 30)
    assert offers.END == offers.START + timedelta(hours=48)
    monkeypatch.setattr(offers.settings, "DISCOUNT_CODES_ENABLED", True)
    monkeypatch.setattr(offers.settings, "BAZAAR_DISCOUNT_KEY", "test")
    service = billing_service.BillingService(db)
    for c in codes:
        def check(at, user_id, channel="bazaar"):
            monkeypatch.setattr(billing_service, "_now", lambda: at)
            return service.validate_discount(user_id, code=c.code, plan_id="one",
                                             credit_pack_id=None, channel=channel)
        assert not check(NOW, c.user_id)["valid"]
        assert not check(offers.START, "another")["valid"]
        assert not check(offers.START, c.user_id, "myket")["valid"]
        assert check(offers.START, c.user_id)["discount_rials"] == c.value * 200
        assert not check(offers.END + timedelta(seconds=1), c.user_id)["valid"]
