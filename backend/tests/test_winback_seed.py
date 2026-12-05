#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The seeded flows are the product surface: four flows, nine messages, and a
grant sized in tutor messages rather than a magic number."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth    # noqa: F401
import backend.app.models.billing  # noqa: F401
from backend.app.models.billing import FeatureCreditPrice
from backend.app.models.marketing import MarketingFlow, MarketingStep
from backend.app.services.marketing.seed import seed_marketing_flows

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture
def db():
    session = _TestSession()
    try:
        yield session
    finally:
        session.close()


def test_seed_creates_four_flows_and_nine_steps(db):
    seed_marketing_flows(db)
    assert db.query(MarketingFlow).count() == 4
    assert db.query(MarketingStep).count() == 9
    assert all(f.mode == "off" for f in db.query(MarketingFlow))


def test_seed_grant_is_five_tutor_messages(db):
    db.add(FeatureCreditPrice(feature_key="tutor.message", credits=2))
    db.commit()
    seed_marketing_flows(db)
    step = (db.query(MarketingStep).join(MarketingFlow)
            .filter(MarketingFlow.key == "lapsed", MarketingStep.step_index == 3).one())
    assert step.grant_credits == 10
    others = (db.query(MarketingStep).join(MarketingFlow)
              .filter(MarketingStep.step_index != 3).all())
    assert all(s.grant_credits == 0 for s in others)


def test_seed_does_not_overwrite_admin_edits(db):
    seed_marketing_flows(db)
    flow = db.query(MarketingFlow).filter_by(key="lapsed").one()
    flow.mode = "dry_run"
    db.commit()
    seed_marketing_flows(db)
    assert db.query(MarketingFlow).filter_by(key="lapsed").one().mode == "dry_run"


def test_seed_is_idempotent(db):
    seed_marketing_flows(db)
    assert seed_marketing_flows(db) == []
    assert db.query(MarketingStep).count() == 9
