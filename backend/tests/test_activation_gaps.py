#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Follow-up coverage for legacy integration, cron, SMS provider, roles and entry reasons."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.account  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.tutor_voice  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.marketing  # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.push  # noqa: F401
import backend.app.models.final_exam  # noqa: F401
import backend.app.models.analytics  # noqa: F401
import backend.app.models.campaigns  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import FeatureCreditPrice, Plan, PolicyJobCheckpoint
from backend.app.models.campaigns import (
    Campaign, CampaignDelivery, CampaignMembership, CampaignStep)
from backend.app.models.marketing import MarketingFlow, MarketingSend, MarketingStep
from backend.app.services.billing import free_credit_policy as fcp
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.seed import seed_free_plan
from backend.app.services.marketing import campaign_service as cs
from backend.app.services.marketing import segments
from backend.app.services.marketing import sms_provider as sms
from backend.app.services.marketing import winback_service as ws
from backend.app.admin.campaigns_panel import CampaignsView
from backend.app.admin.roles import Role, Tier, can_read, can_write

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)
NOW = datetime(2026, 12, 10, 12, 0)
_pn = iter(range(1, 9999))


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.setattr(settings, "FREE_CREDIT_POLICY_ENABLED", True)
    monkeypatch.setattr(settings, "FREE_CREDIT_POLICY_STARTED_AT", "2020-01-01T00:00:00+00:00")
    monkeypatch.setattr(settings, "CAMPAIGN_SMS_PROVIDER", "simulated")
    monkeypatch.setattr(settings, "CAMPAIGN_SMS_SIGNING_SECRET", "secret")
    monkeypatch.setattr(settings, "CAMPAIGN_LINK_BASE_URL", "https://app.example.ir")
    yield


@pytest.fixture
def db():
    s = _Session()
    try:
        yield s
    finally:
        s.close()


def _user(db, uid, **kw):
    u = User(id=uid, phone=f"+98913{next(_pn):07d}",
             created_at=kw.pop("created_at", NOW - timedelta(days=4)),
             display_name="سارا", grade="11", field="riazi", **kw)
    db.add(u)
    db.commit()
    return u


def test_seeded_free_plan_is_bamboo_30_and_10(db):
    plan = seed_free_plan(db)
    assert plan.welcome_credits == 30 and plan.period_credits == 10
    assert all(caps == {} for caps in plan.limits.values())


def test_resumable_monthly_batch_is_idempotent_and_resets_cursor(db):
    db.add(Plan(id="f", key="free", title_fa="رایگان", is_free=True,
                welcome_credits=30, period_credits=10,
                limits={"tutor.message": {}}))
    db.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    u = _user(db, "u1", created_at=datetime(2026, 3, 25, 8, 0))
    db.commit()
    as_of = datetime(2026, 6, 5, 9, 0)   # Khordad 1405
    first = fcp.run_resumable_monthly_batch(db, as_of=as_of, batch_size=10)
    assert first["welcome_granted"] == 1
    assert first["monthly_grants"] == 2   # Ordibehesht + Khordad
    assert first["done"] is True
    state = db.get(PolicyJobCheckpoint, "free_credit_monthly")
    assert state.cursor is None
    second = fcp.run_resumable_monthly_batch(db, as_of=as_of, batch_size=10)
    assert second["monthly_grants"] == 0 and second["welcome_granted"] == 0
    assert CreditService(db).balance(u.id) == 50


def test_legacy_winback_excludes_campaign_holdout(db):
    flow = MarketingFlow(key="never_chatted", title_fa="هرگز", mode="live")
    db.add(flow)
    db.flush()
    db.add(MarketingStep(flow_id=flow.id, step_index=1, delay_days=1,
                         push_title="t", push_body="b", inbox_title="T",
                         inbox_body="B", path="/app/tutor"))
    campaign = Campaign(key="cmp", template_key="first_question",
                        title_fa="c", goal="g", exit_event="first_question")
    db.add(campaign)
    db.flush()
    hold = _user(db, "hold")
    treat = _user(db, "treat")
    db.add(CampaignMembership(campaign_id=campaign.id, user_id=hold.id,
                              version=1, cohort="holdout", anchor_at=NOW,
                              entered_at=NOW))
    db.add(CampaignMembership(campaign_id=campaign.id, user_id=treat.id,
                              version=1, cohort="treatment", anchor_at=NOW,
                              entered_at=NOW))
    db.commit()
    ids = segments.eligible_user_ids(db, "never_chatted", 1, 1, NOW)
    assert treat.id in ids
    assert hold.id not in ids


def test_shared_frequency_cap_covers_legacy_and_campaign_deliveries(db):
    flow = MarketingFlow(key="lapsed", title_fa="ساکت", mode="live")
    db.add(flow)
    db.flush()
    step = MarketingStep(flow_id=flow.id, step_index=1, delay_days=7,
                         push_title="t", push_body="b", inbox_title="T",
                         inbox_body="B", path="/app/home")
    db.add(step)
    db.commit()
    u = _user(db, "cap")
    # A recent legacy send blocks scheduling a new campaign step.
    db.add(MarketingSend(user_id=u.id, flow_id=flow.id, step_id=step.id,
                         step_index=1, status="sent", created_at=NOW - timedelta(days=1),
                         sent_at=NOW - timedelta(days=1)))
    db.commit()
    camp = cs.create_campaign(db, {"template_key": "first_question",
                                   "key": "cap-camp", "holdout_percent": 0,
                                   "sms_enabled": True}, actor="owner")
    cs.activate_campaign(db, camp.id, "owner", now=NOW)
    summary = cs.tick(db, now=NOW, queue=None)
    assert summary["skipped_cap"] >= 1
    assert db.query(CampaignDelivery).filter_by(campaign_id=camp.id).count() == 0

    # Conversely, a recent campaign delivery counts in legacy spacing/cap.
    u2 = _user(db, "cap2", last_learning_at=NOW - timedelta(days=30))
    other = cs.create_campaign(db, {"template_key": "first_question",
                                    "key": "cap-camp2", "holdout_percent": 0,
                                    "sms_enabled": True}, actor="owner")
    cstep = cs.get_steps(db, other)[0]
    mem = CampaignMembership(campaign_id=other.id, user_id=u2.id, version=1,
                             cohort="treatment", anchor_at=NOW,
                             entered_at=NOW)
    db.add(mem)
    db.flush()
    db.add(CampaignDelivery(campaign_id=other.id, membership_id=mem.id,
                            user_id=u2.id, version=1, step_id=cstep.id,
                            step_index=1, channel="inbox_push",
                            idempotency_key="k-recent", status="sent",
                            created_at=NOW - timedelta(days=1),
                            sent_at=NOW - timedelta(days=1)))
    db.commit()
    svc = ws.WinbackService(db)
    svc._load_history(NOW)
    assert svc._recently_messaged(u2.id, NOW) is True


def test_campaign_tick_persists_entry_reason_and_requeues_overdue(db):
    u = _user(db, "re")
    camp = cs.create_campaign(db, {"template_key": "first_question",
                                   "key": "re-camp", "holdout_percent": 0,
                                   "sms_enabled": True}, actor="owner")
    cs.activate_campaign(db, camp.id, "owner", now=NOW)
    cs.tick(db, now=NOW, queue=None)
    m = db.query(CampaignMembership).filter_by(campaign_id=camp.id, user_id=u.id).one()
    assert m.entry_reason == "signup_48h_no_question"

    # An overdue queued delivery is re-enqueued; a stale inbox claim is recovered.
    row = db.query(CampaignDelivery).one()
    row.status = "queued"
    row.scheduled_for = NOW - timedelta(minutes=5)
    db.commit()
    calls = []
    class Q:
        def enqueue_in(self, *a, **k):
            calls.append((a, k))
    summary = cs.tick(db, now=NOW, queue=Q())
    assert summary["requeued"] >= 1
    assert any("cmp-" in str(k.get("job_id")) for _, k in calls)


def test_http_sms_provider_is_independent_and_reconciles(db, monkeypatch):
    import backend.app.services.marketing.sms_provider as sp
    class FakeResp:
        status = 200
        def __init__(self, body): self._body = body
        def read(self): return self._body
        def __enter__(self): return self
        def __exit__(self, *a): return False
    seen = {}
    def fake_urlopen(req, timeout=15):
        seen["url"] = req.full_url
        seen["data"] = req.data.decode()
        return FakeResp(b'{"id":"m-1"}')
    monkeypatch.setattr(sp.urllib.request, "urlopen", fake_urlopen)
    provider = sp.HttpMarketingSmsProvider("https://sms.example.ir/send", "key", "sender")
    res = provider.send("+989120000001", "متن", "idem-1")
    assert res.status == "sent" and res.provider_message_id == "m-1"
    assert "idem-1" in seen["data"]
    def timeout_urlopen(req, timeout=15):
        raise TimeoutError()
    monkeypatch.setattr(sp.urllib.request, "urlopen", timeout_urlopen)
    assert provider.send("+989120000001", "متن", "idem-2").status == "timeout"
    assert provider.status("idem-2") == "unknown"


def test_marketing_role_edits_but_cannot_activate():
    assert can_read(Role.MARKETING, Tier.OPERATIONAL) is True
    assert can_write(Role.MARKETING, Tier.OPERATIONAL) is True
    assert can_write(Role.MARKETING, Tier.LEARNER_CONTENT) is False
    view = CampaignsView()
    mk = SimpleNamespace(state=SimpleNamespace(admin_role=Role.MARKETING))
    owner = SimpleNamespace(state=SimpleNamespace(admin_role=Role.OWNER))
    support = SimpleNamespace(state=SimpleNamespace(admin_role=Role.SUPPORT))
    assert view._can_write(mk) is True and view._can_activate(mk) is False
    assert view._can_write(owner) is True and view._can_activate(owner) is True
    assert view._can_write(support) is False and view._can_activate(support) is False
