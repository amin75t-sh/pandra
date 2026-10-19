#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The bamboo plan seed script: dry-run by default, idempotent, additive only."""
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
from backend.app.models.billing import CreditPack, FeatureCreditPrice, Plan
from backend.app.services.billing import features as F
import backend.scripts.seed_bamboo_plans as script
from backend.scripts.seed_bamboo_plans import seed

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)

# key, title_fa, price_rials, duration_days, period_credits, is_featured, sort_order
TABLE = [
    ("starter_1m", "شروع", 2240000, 30, 150, False, 10),
    ("pro_1m", "پیگیر", 4490000, 30, 400, True, 20),
    ("max_1m", "قهرمان", 9080000, 30, 900, False, 30),
    ("starter_6m", "شروع", 10750000, 180, 900, False, 11),
    ("pro_6m", "پیگیر", 20200000, 180, 2400, True, 21),
    ("max_6m", "قهرمان", 38150000, 180, 5400, False, 31),
]
BASE_GATES = [F.TUTOR_MESSAGE, F.TUTOR_IMAGE_READ, F.ROADMAP_GENERATE,
              F.ROADMAP_NODE, F.ADAPTIVE_GENERATE, F.DAILY_CHALLENGE]


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    yield s
    s.close()


def _plans(db):
    return {p.key: p for p in db.execute(select(Plan)).scalars()}


def test_dry_run_writes_nothing(db):
    actions = seed(db, dry_run=True)
    db.rollback()
    assert actions
    assert db.execute(select(Plan)).scalars().all() == []
    assert db.execute(select(FeatureCreditPrice)).scalars().all() == []


def test_apply_creates_six_archived_plans_with_spec_values(db):
    seed(db, dry_run=False)
    db.commit()
    plans = _plans(db)
    assert set(plans) == {t[0] for t in TABLE}
    for key, title, price, days, credits, featured, order in TABLE:
        p = plans[key]
        assert (p.title_fa, p.price_rials, p.duration_days, p.period_credits,
                p.is_featured, p.sort_order) == (
            title, price, days, credits, featured, order)
        assert p.is_archived is True
        assert p.is_free is False
        assert p.gateway_skus == {}
        # final_exam.open is not in FEATURE_KEYS on this branch, so every
        # tier (starter, pro, max) gets exactly the six base gates.
        assert "final_exam.open" not in F.FEATURE_KEYS
        assert set(p.limits) == set(BASE_GATES)
        assert all(v == {} for v in p.limits.values())
    prices = {r.feature_key: r.credits
              for r in db.execute(select(FeatureCreditPrice)).scalars()}
    assert prices == {F.TUTOR_IMAGE_READ: 2, F.ADAPTIVE_GENERATE: 3}


def test_apply_is_idempotent(db):
    seed(db, dry_run=False)
    db.commit()
    again = seed(db, dry_run=False)
    db.commit()
    assert len(_plans(db)) == 6
    assert len(db.execute(select(FeatureCreditPrice)).scalars().all()) == 2
    assert all("skipped" in a for a in again)


def test_existing_price_is_not_overwritten(db):
    db.add(FeatureCreditPrice(feature_key=F.TUTOR_IMAGE_READ, credits=7))
    db.commit()
    seed(db, dry_run=False)
    db.commit()
    row = db.get(FeatureCreditPrice, F.TUTOR_IMAGE_READ)
    assert row.credits == 7
    assert db.get(FeatureCreditPrice, F.ADAPTIVE_GENERATE).credits == 3


def test_existing_plan_and_other_rows_are_untouched(db):
    db.add(Plan(key="free", title_fa="رایگان", is_free=True, limits={"x": 1}))
    db.add(Plan(key="pro_1m", title_fa="دستکاری", price_rials=1,
                is_archived=False, limits={}))
    db.add(CreditPack(key="pk", title_fa="بسته", credits=5, price_rials=10))
    db.commit()
    actions = seed(db, dry_run=False)
    db.commit()
    plans = _plans(db)
    assert len(plans) == 6 + 1
    assert plans["pro_1m"].title_fa == "دستکاری"
    assert plans["pro_1m"].price_rials == 1
    assert plans["free"].limits == {"x": 1}
    assert any("pro_1m" in a and "exists, skipped" in a for a in actions)
    assert len(db.execute(select(CreditPack)).scalars().all()) == 1


# ---- CLI ------------------------------------------------------------------

@pytest.fixture
def cli(db, monkeypatch):
    """Point the CLI at the test engine; init_db must never be reached."""
    monkeypatch.setattr(script, "SessionLocal", _Session)
    assert not hasattr(script, "init_db")
    return script.main


def _fresh(db):
    db.rollback()
    return len(db.execute(select(Plan)).scalars().all())


def test_cli_default_is_dry_run(cli, db):
    assert cli([]) == 0
    assert _fresh(db) == 0
    assert db.execute(select(FeatureCreditPrice)).scalars().all() == []


def test_cli_apply_commits_six_plans(cli, db):
    assert cli(["--apply"]) == 0
    assert _fresh(db) == 6


def test_cli_refuses_database_without_new_schema(monkeypatch, capsys):
    old = create_engine("sqlite://", poolclass=StaticPool,
                        connect_args={"check_same_thread": False})
    with old.begin() as c:
        c.exec_driver_sql("CREATE TABLE plans (id VARCHAR(36), key VARCHAR(40))")
    Old = sessionmaker(bind=old, autoflush=False, autocommit=False)
    monkeypatch.setattr(script, "SessionLocal", Old)
    assert script.main(["--apply"]) != 0
    assert "boot the new backend" in capsys.readouterr().err
    with old.connect() as c:
        assert c.exec_driver_sql("SELECT COUNT(*) FROM plans").scalar() == 0
