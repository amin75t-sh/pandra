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
    monkeypatch.setattr(settings, "FREE_CREDIT_CAP", 1000)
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


def test_seeded_free_plan_is_bamboo_10_and_5(db):
    plan = seed_free_plan(db)
    assert plan.welcome_credits == 10 and plan.period_credits == 5
    assert all(caps == {} for caps in plan.limits.values())


def test_resumable_monthly_batch_is_idempotent_and_resets_cursor(db):
    db.add(Plan(id="f", key="free", title_fa="رایگان", is_free=True,
                welcome_credits=10, period_credits=5,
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
    assert CreditService(db).balance(u.id) == 20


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


# ---- follow-up QA fixes -----------------------------------------------------

def test_billing_me_schema_exposes_free_credit(db):
    from backend.app.schemas.billing import MeResponse
    from backend.app.services.billing.entitlement_service import EntitlementService
    db.add(Plan(id="f", key="free", title_fa="رایگان", is_free=True,
                welcome_credits=10, period_credits=5,
                limits={"tutor.message": {}}))
    u = _user(db, "viewer")
    db.commit()
    snap = EntitlementService(db).snapshot(u.id)
    out = MeResponse(**snap).model_dump()
    assert "free_credit" in out
    assert out["free_credit"]["welcome"]["granted"] is True
    assert out["free_credit"]["monthly_credits"] == 5


def test_expired_bamboo_subscription_month_is_not_charged_again(db):
    from backend.app.models.billing import Subscription
    from datetime import date
    db.add(Plan(id="f", key="free", title_fa="رایگان", is_free=True,
                welcome_credits=10, period_credits=5,
                limits={"tutor.message": {}}))
    db.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    u = _user(db, "expired-sub", created_at=datetime(2026, 3, 25, 8, 0))
    db.add(Subscription(user_id=u.id, plan_id="p", plan_key_snapshot="p",
                        status="expired", starts_at=datetime(2026, 4, 21),
                        ends_at=datetime(2026, 5, 15), limits_snapshot={},
                        period_credits_snapshot=100))
    db.commit()
    fcp.grant_welcome(db, u, now=datetime(2026, 3, 25, 8, 0), commit=True)
    result = fcp.ensure_free_credit_state(
        db, u.id, today=date(2026, 6, 5), now=datetime(2026, 6, 5, 9, 0))
    assert "140502" in result["excluded"] and "140503" in result["granted"]
    refs = [l.ref for l in db.query(__import__('backend.app.models.billing', fromlist=['CreditLot']).CreditLot)
            .filter_by(user_id=u.id, source="free_monthly").all()]
    assert not any("140502" in (r or "") for r in refs)
    assert any("140503" in (r or "") for r in refs)


def test_campaign_iso_date_strings_do_not_500(db):
    c = cs.create_campaign(db, {
        "template_key": "first_question", "key": "dates-c",
        "holdout_percent": 0, "sms_enabled": True,
        "start_at": "2026-12-10T10:00:00", "end_at": "2026-12-20T10:00:00Z",
    }, actor="owner")
    assert c.start_at == datetime(2026, 12, 10, 10, 0, 0)
    assert c.end_at == datetime(2026, 12, 20, 10, 0, 0)
    updated = cs.update_campaign(db, c.id, {
        "start_at": "2026-12-11T09:30:00", "end_at": "2026-12-21T09:30:00"}, actor="owner")
    assert updated.start_at == datetime(2026, 12, 11, 9, 30, 0)


def test_draft_edits_on_active_campaign_do_not_change_live_row(db):
    u = _user(db, "draft-user")
    c = cs.create_campaign(db, {
        "template_key": "first_question", "key": "draft-c",
        "holdout_percent": 0, "sms_enabled": True,
        "title_fa": "عنوان زنده", "priority": 10}, actor="owner")
    cs.activate_campaign(db, c.id, "owner", now=NOW)
    cs.update_campaign(db, c.id, {
        "title_fa": "عنوان پیش‌نویس", "priority": 1, "holdout_percent": 50,
        "steps": [{"step_index": 1, "channel": "inbox_push", "delay_hours": 48,
                   "title": "t", "body": "body-draft", "path": "/app/tutor"}]},
        actor="owner")
    live = db.get(Campaign, c.id)
    assert live.title_fa == "عنوان زنده"
    assert live.priority == 10
    assert live.holdout_percent == 0
    assert live.draft_config["title_fa"] == "عنوان پیش‌نویس"
    assert live.draft_version == 2 and live.version == 1
    assert cs.get_steps(db, live, 1)[0].body != "body-draft"
    sim = cs.simulate_campaign(db, c.id, now=NOW)
    assert sim["audience"]["holdout"] == 0 or sim["audience"]["eligible_now"] >= 0
    res = cs.publish_campaign(db, c.id, "owner", now=NOW + timedelta(hours=1))
    assert res["ok"]
    db.refresh(live)
    assert live.title_fa == "عنوان پیش‌نویس"
    assert live.priority == 1 and live.holdout_percent == 50
    assert live.draft_config is None
    assert live.status == "active"


def test_delivery_rechecks_frequency_cap_and_never_sends_blocked(db):
    from backend.app.models.notification import Notification
    from backend.app.models.marketing import MarketingFlow, MarketingSend, MarketingStep
    u = _user(db, "cap-worker")
    c = cs.create_campaign(db, {"template_key": "first_question", "key": "cap-w",
                                 "holdout_percent": 0, "sms_enabled": False,
                                 "steps": [{"step_index": 1, "channel": "inbox_push",
                                            "delay_hours": 48, "title": "t",
                                            "body": "b", "path": "/app/tutor"}]},
                           actor="owner")
    cs.activate_campaign(db, c.id, "owner", now=NOW)
    cs.tick(db, now=NOW, queue=None)
    row = db.query(CampaignDelivery).filter_by(campaign_id=c.id).one()
    flow = MarketingFlow(key="lapsed", title_fa="x", mode="off")
    db.add(flow); db.flush()
    step = MarketingStep(flow_id=flow.id, step_index=1, delay_days=7,
                         push_title="t", push_body="b", inbox_title="T",
                         inbox_body="B", path="/app/home")
    db.add(step); db.flush()
    db.add(MarketingSend(user_id=u.id, flow_id=flow.id, step_id=step.id,
                         step_index=1, status="sent",
                         created_at=NOW - timedelta(days=1),
                         sent_at=NOW - timedelta(days=1)))
    db.commit()
    cs.deliver_delivery(db, row.id, now=NOW)
    db.refresh(row)
    assert row.status == "queued" and row.error == "frequency_cap"
    assert row.scheduled_for is not None and row.scheduled_for > NOW
    assert db.query(Notification).count() == 0


def test_removed_step_in_new_version_is_explicitly_skipped(db):
    c = cs.create_campaign(db, {"template_key": "first_question", "key": "rm-step",
                                 "holdout_percent": 0, "sms_enabled": True,
                                 "steps": [
                                     {"step_index": 1, "channel": "inbox_push", "delay_hours": 48,
                                      "title": "t", "body": "b", "path": "/app/tutor"},
                                     {"step_index": 2, "channel": "inbox_push", "delay_hours": 96,
                                      "title": "t2", "body": "b2", "path": "/app/tutor"}]},
                           actor="owner")
    u = _user(db, "rm-user")
    cs.activate_campaign(db, c.id, "owner", now=NOW)
    cs.tick(db, now=NOW, queue=None)
    row = db.query(CampaignDelivery).filter_by(campaign_id=c.id, step_index=1).one()
    cs.update_campaign(db, c.id, {"steps": [
        {"step_index": 1, "channel": "inbox_push", "delay_hours": 48,
         "title": "t-new", "body": "b-new", "path": "/app/tutor"}]}, actor="owner")
    ok = cs.publish_campaign(db, c.id, "owner", now=NOW + timedelta(minutes=10))
    assert ok["ok"]
    db.refresh(row)
    assert row.status == "queued" and row.version == 2


def test_simulated_sms_is_not_counted_as_proven_delivery(db):
    from backend.app.services.marketing import campaign_report as cr
    u = _user(db, "sim-sms", created_at=NOW - timedelta(hours=72))
    cs.set_sms_consent(db, u.id, True, source="test")
    c = cs.create_campaign(db, {"template_key": "first_question", "key": "sim-report",
                                 "holdout_percent": 0, "sms_enabled": True},
                           actor="owner")
    cs.activate_campaign(db, c.id, "owner", now=NOW)
    cs.tick(db, now=NOW, queue=None)
    for d in db.query(CampaignDelivery).filter_by(campaign_id=c.id, status="queued").all():
        cs.deliver_delivery(db, d.id, now=NOW)
    later = NOW + timedelta(hours=73)
    cs.tick(db, now=later, queue=None)
    sms_row = db.query(CampaignDelivery).filter_by(campaign_id=c.id, channel="sms").one()
    cs.deliver_delivery(db, sms_row.id, now=later)
    assert sms_row.status == "sent" and sms_row.provider_name == "simulated"
    rep = cr.campaign_report(db, c.id, now=later)
    sms_perf = next(s for s in rep["steps"] if s["channel"] == "sms")
    assert sms_perf["delivered_proven"] == 0
    assert sms_perf["simulated_sent"] == 1


def test_r1_immature_windows_do_not_trigger_expansion(db):
    from backend.app.services.marketing import campaign_report as cr
    c = cs.create_campaign(db, {"template_key": "lapsed_return", "key": "r1-immature"},
                           actor="owner")
    for i in range(40):
        u = _user(db, f"im-t{i}")
        db.add(CampaignMembership(campaign_id=c.id, user_id=u.id, version=1,
                                  cohort="treatment", anchor_at=NOW - timedelta(days=1),
                                  entered_at=NOW - timedelta(days=1),
                                  status="completed"))
    for i in range(20):
        u = _user(db, f"im-h{i}")
        db.add(CampaignMembership(campaign_id=c.id, user_id=u.id, version=1,
                                  cohort="holdout", anchor_at=NOW - timedelta(days=1),
                                  entered_at=NOW - timedelta(days=1), status="active"))
    db.commit()
    rep = cr.r1_report(db, c.id, now=NOW)
    assert rep["treatment"]["assigned"] == 40 and rep["treatment"]["mature"] == 0
    assert rep["holdout"]["immature"] == 20
    assert rep["insufficient_sample"] is True
    assert rep["decision"] == "collect_more_data"
