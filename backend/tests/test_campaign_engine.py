#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""C1/L1/L2/R1 campaign engine acceptance scenarios (simulated SMS only)."""
from datetime import datetime, timedelta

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
from backend.app.models.account import UserSettings
from backend.app.models.analytics import AnalyticsEvent
from backend.app.models.billing import Payment, Plan, Subscription
from backend.app.models.campaigns import (
    Campaign, CampaignDelivery, CampaignEvent, CampaignMembership,
    CampaignVersion, SmsConsent)
from backend.app.models.notification import Notification
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.services.marketing import campaign_service as cs
from backend.app.services.marketing import campaign_report as cr
from backend.app.services.marketing import sms_provider as sms

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)
NOW = datetime(2026, 12, 10, 12, 0)   # 15:30 Tehran
_phone = iter(range(1, 9999))


@pytest.fixture(autouse=True)
def _reset_db(monkeypatch):
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.setattr(settings, "CAMPAIGN_SMS_PROVIDER", "simulated")
    monkeypatch.setattr(settings, "CAMPAIGN_SMS_SIGNING_SECRET", "test-secret")
    monkeypatch.setattr(settings, "CAMPAIGN_LINK_BASE_URL", "https://app.example.ir")
    monkeypatch.setattr(settings, "CAMPAIGN_SMS_COST_RIALS", 1000)
    sms.get_simulated_provider().sent.clear()
    sms.get_simulated_provider().timeout_keys.clear()
    sms.get_simulated_provider().fail_keys.clear()
    yield
    sms.get_simulated_provider().sent.clear()
    sms.get_simulated_provider().timeout_keys.clear()
    sms.get_simulated_provider().fail_keys.clear()


@pytest.fixture
def db():
    s = _Session()
    try:
        yield s
    finally:
        s.close()


def _user(db, uid, *, created_at=NOW - timedelta(days=4), complete=True,
          last_learning_at=None):
    u = User(id=uid, phone=f"+98912{next(_phone):07d}", created_at=created_at,
             last_learning_at=last_learning_at)
    if complete:
        u.display_name, u.grade, u.field = "دانش‌آموز", "11", "riazi"
    db.add(u)
    db.commit()
    return u


def _campaign(db, template="first_question", **overrides):
    data = {"template_key": template, "key": f"c-{next(_phone)}"}
    data.setdefault("holdout_percent", 0)
    data.update(overrides)
    if template == "first_question":
        data.setdefault("sms_enabled", True)
    return cs.create_campaign(db, data, actor="owner")


def _consent(db, uid, status=True):
    return cs.set_sms_consent(db, uid, status, source="test")


def _deliver_queued(db, campaign_id, now):
    rows = list(db.query(CampaignDelivery).filter_by(
        campaign_id=campaign_id, status="queued").all())
    for row in rows:
        cs.deliver_delivery(db, row.id, now=now)
    return rows


# ---- C1 data/audience/validation/simulation ---------------------------------

def test_preview_uses_shared_entry_and_excludes_asked_incomplete(db):
    _user(db, "no-session")                      # eligible (no session)
    _user(db, "empty-session")
    db.add(TutorSession(id="s-empty", user_id="empty-session", subject="ادبیات",
                        created_at=NOW - timedelta(days=1)))
    db.commit()
    asked = _user(db, "asked")
    db.add(TutorSession(id="s-asked", user_id=asked.id, subject="ادبیات",
                        created_at=NOW - timedelta(days=1)))
    db.add(TutorMessage(session_id="s-asked", author="user",
                        text="قرابت معنایی چیه؟", created_at=NOW - timedelta(hours=20)))
    db.commit()
    _user(db, "incomplete", complete=False)
    _user(db, "too-new", created_at=NOW - timedelta(hours=10))
    db.commit()
    campaign = _campaign(db)
    preview = cs.preview_audience(db, "first_question", key=campaign.key, now=NOW)
    # two users without a real question and past 48h, one old enough too-new no
    assert preview["eligible_now"] == 2
    assert preview["excluded"]["already_asked"] == 1
    assert preview["excluded"]["profile_incomplete"] == 1
    assert preview["excluded"]["not_due"] == 1
    assert all("phone" in s and "***" in s["phone"] for s in preview["samples"])


def test_simulation_is_read_only_and_reports_channels_and_cost(db):
    _user(db, "u1")
    _consent(db, "u1", True)
    campaign = _campaign(db)
    before_deliveries = db.query(CampaignDelivery).count()
    before_members = db.query(CampaignMembership).count()
    result = cs.simulate_campaign(db, campaign.id, now=NOW)
    assert result["errors"] == []
    assert result["audience"]["eligible_now"] == 1
    assert result["audience"]["channels"]["inbox_push"] == 1
    assert result["audience"]["channels"]["sms"] == 1
    assert result["estimated_sms_messages"] == 1
    assert result["estimated_cost_rials"] == 1000
    rendered = result["preview"][1]
    assert rendered["channel"] == "sms" and rendered["segments"] >= 1
    assert "https://app.example.ir/app/tutor" in rendered["text"]
    assert "/api/app/marketing/sms-opt-out?token=" in rendered["text"]
    assert db.query(CampaignDelivery).count() == before_deliveries
    assert db.query(CampaignMembership).count() == before_members
    assert db.query(Notification).count() == 0
    assert db.query(AnalyticsEvent).count() == 0


def test_validation_errors_clear_for_sms_first_unresolved_and_no_provider(db, monkeypatch):
    campaign = _campaign(db, template="first_question")
    cs.update_campaign(db, campaign.id, {"steps": [
        {"step_index": 1, "channel": "sms", "delay_hours": 10,
         "sms_text": "سلام {متغیر}", "path": "/app/tutor"}]}, actor="owner")
    errors = cs.validate_campaign(db, db.get(Campaign, campaign.id),
                                  get_steps_from(db, campaign))
    assert any("گام اول" in e for e in errors)
    assert any("نامعتبر" in e or "متغیر" in e for e in errors)
    cs.update_campaign(db, campaign.id, {"steps": [
        {"step_index": 1, "channel": "inbox_push", "delay_hours": 48,
         "title": "t", "body": "بدون لغو", "path": "/app/tutor"},
        {"step_index": 2, "channel": "sms", "delay_hours": 72,
         "sms_text": "متن بدون لینک لغو", "path": "/app/tutor"}]}, actor="owner")
    errors2 = cs.validate_campaign(db, db.get(Campaign, campaign.id),
                                   get_steps_from(db, campaign))
    assert any("لغو" in e for e in errors2)
    monkeypatch.setattr(settings, "CAMPAIGN_SMS_PROVIDER", "none")
    errors3 = cs.validate_campaign(db, db.get(Campaign, campaign.id),
                                   get_steps_from(db, campaign))
    assert any("سرویس پیامک" in e for e in errors3)


def get_steps_from(db, campaign):
    return cs.get_steps(db, campaign, campaign.draft_version)


# ---- L1 first question: step 1, exit on question, SMS only to consenting ---

def test_l1_only_the_still_silent_consenting_user_gets_sms(db):
    signup = NOW - timedelta(hours=72)
    lead1 = _user(db, "l1", created_at=signup)
    lead2 = _user(db, "l2", created_at=signup)
    lead3 = _user(db, "l3", created_at=signup)
    for u in (lead1, lead2, lead3):
        _consent(db, u.id, True)
    campaign = _campaign(db)
    assert cs.activate_campaign(db, campaign.id, "owner", now=NOW)["ok"]

    cs.tick(db, now=NOW, queue=None)
    delivery1 = _deliver_queued(db, campaign.id, NOW)
    assert len(delivery1) == 3
    assert db.query(Notification).count() == 3
    assert sms.get_simulated_provider().sent == {}   # no SMS at step 1

    # lead1 asks a real school question after step 1, before step 2.
    db.add(TutorSession(id="s-l1", user_id=lead1.id, subject="ادبیات",
                        created_at=NOW + timedelta(hours=1)))
    db.add(TutorMessage(session_id="s-l1", author="user", text="قرابت معنایی چیه؟",
                        created_at=NOW + timedelta(hours=1)))
    db.commit()
    # lead3 revokes consent after entering the queue.
    _consent(db, lead3.id, False)

    later = NOW + timedelta(hours=73)
    cs.tick(db, now=later, queue=None)
    sms_rows = db.query(CampaignDelivery).filter_by(channel="sms").all()
    assert len(sms_rows) == 2
    by_user = {r.user_id: r for r in sms_rows}
    assert lead3.id in by_user and by_user[lead3.id].status == "skipped"
    assert by_user[lead3.id].error == "no_consent"
    assert lead2.id in by_user and by_user[lead2.id].status == "queued"
    assert lead1.id not in by_user

    cs.deliver_delivery(db, by_user[lead2.id].id, now=later)
    assert by_user[lead2.id].status == "sent"
    assert len(sms.get_simulated_provider().sent) == 1
    sent_entry = next(iter(sms.get_simulated_provider().sent.values()))
    assert "اولین سؤال" in sent_entry["text"]
    # lead1's membership closed as goal without an SMS.
    m1 = db.query(CampaignMembership).filter_by(campaign_id=campaign.id,
                                                user_id=lead1.id).one()
    assert m1.status == "completed" and m1.exit_reason == "goal"
    assert db.query(CampaignEvent).filter_by(
        membership_id=m1.id, event_name="goal_achieved").count() == 1


# ---- L2 sales lead: purchase stops the sequence, pending is never a trigger --

def test_l2_purchase_stops_sequence_and_pending_payment_is_not_a_trigger(db):
    def pay(uid, status, hours_ago):
        db.add(Payment(user_id=uid, amount_rials=1000, gateway="mock",
                       status=status, plan_id="p1",
                       created_at=NOW - timedelta(hours=hours_ago)))
        db.commit()

    lead_a = _user(db, "lead-a")
    lead_b = _user(db, "lead-b")
    pending = _user(db, "lead-pending")
    no_signal = _user(db, "lead-none")
    subscribed = _user(db, "lead-sub")
    for u in (lead_a, lead_b, pending, no_signal, subscribed):
        _consent(db, u.id, True)
    pay(lead_a.id, "failed", 30)
    pay(lead_b.id, "failed", 30)
    pay(pending.id, "failed", 30)
    pay(pending.id, "pending", 2)
    pay(subscribed.id, "failed", 30)
    db.add(Subscription(user_id=subscribed.id, plan_id="p", plan_key_snapshot="p",
                        status="active", starts_at=NOW - timedelta(days=1),
                        ends_at=NOW + timedelta(days=20), limits_snapshot={}))
    db.commit()

    campaign = _campaign(db, template="purchase")
    assert cs.simulate_campaign(db, campaign.id, now=NOW)["audience"]["eligible_now"] == 2
    assert cs.activate_campaign(db, campaign.id, "owner", now=NOW)["ok"]
    cs.tick(db, now=NOW, queue=None)
    first = _deliver_queued(db, campaign.id, NOW)
    assert sorted(r.user_id for r in first) == sorted([lead_a.id, lead_b.id])
    assert db.query(Notification).count() == 2
    # No call-queue item exists anywhere in this engine.
    assert not hasattr(db.get(Campaign, campaign.id), "call_queue")

    # lead_b purchases before the SMS step is planned/delivered.
    later = NOW + timedelta(hours=73)
    db.add(Payment(user_id=lead_b.id, amount_rials=1000, gateway="mock",
                   status="paid", plan_id="p1",
                   created_at=NOW + timedelta(hours=72)))
    db.commit()
    cs.tick(db, now=later, queue=None)
    sms_rows = db.query(CampaignDelivery).filter_by(channel="sms").all()
    assert [r.user_id for r in sms_rows] == [lead_a.id]
    cs.deliver_delivery(db, sms_rows[0].id, now=later)
    assert sms_rows[0].status == "sent"
    assert len(sms.get_simulated_provider().sent) == 1
    mb = db.query(CampaignMembership).filter_by(campaign_id=campaign.id,
                                                user_id=lead_b.id).one()
    assert mb.status == "completed" and mb.exit_event == "purchase"


# ---- holdout, frequency cap, overlap, pause, duplicate ticks ---------------

def test_stable_holdout_gets_no_deliveries_and_counts_in_report(db):
    for uid in ("h1", "h2", "h3"):
        _user(db, uid)
    campaign = _campaign(db, holdout_percent=100)
    assert cs.activate_campaign(db, campaign.id, "owner", now=NOW)["ok"]
    cs.tick(db, now=NOW, queue=None)
    memberships = db.query(CampaignMembership).filter_by(campaign_id=campaign.id).all()
    assert len(memberships) == 3
    assert all(m.cohort == "holdout" for m in memberships)
    assert db.query(CampaignDelivery).count() == 0
    assert db.query(Notification).count() == 0
    rep = cr.r1_report(db, campaign.id, now=NOW + timedelta(days=8))
    assert rep["holdout"]["assigned"] == 3
    assert rep["treatment"]["assigned"] == 0
    assert rep["insufficient_sample"] is True
    assert rep["decision"] == "collect_more_data"


def test_global_frequency_cap_blocks_a_fourth_attempt_within_30_days(db):
    u = _user(db, "capped")
    other = _campaign(db, template="lapsed_return", title_fa="other")
    # Three recent deliveries from another campaign in the same window.
    step = cs.get_steps(db, other)[0]
    membership = CampaignMembership(campaign_id=other.id, user_id=u.id,
                                   version=1, cohort="treatment",
                                   anchor_at=NOW - timedelta(days=10),
                                   entered_at=NOW - timedelta(days=10))
    db.add(membership)
    db.flush()
    for i, days in enumerate((0, 5, 10)):
        db.add(CampaignDelivery(
            campaign_id=other.id, membership_id=membership.id, user_id=u.id,
            version=1, step_id=step.id, step_index=1 + i, channel="inbox_push",
            idempotency_key=f"old-{i}", status="sent",
            created_at=NOW - timedelta(days=days),
            sent_at=NOW - timedelta(days=days)))
    db.commit()
    campaign = _campaign(db)
    cs.activate_campaign(db, campaign.id, "owner", now=NOW)
    summary = cs.tick(db, now=NOW, queue=None)
    assert summary["skipped_cap"] >= 1
    assert db.query(CampaignDelivery).filter_by(campaign_id=campaign.id).count() == 0


def test_pause_cancels_queued_and_two_ticks_do_not_duplicate(db):
    _user(db, "p1")
    campaign = _campaign(db)
    cs.activate_campaign(db, campaign.id, "owner", now=NOW)
    cs.tick(db, now=NOW, queue=None)
    first_count = db.query(CampaignDelivery).count()
    assert first_count == 1
    cs.tick(db, now=NOW, queue=None)       # concurrent/duplicate tick
    assert db.query(CampaignDelivery).count() == first_count
    cs.pause_campaign(db, campaign.id, "owner", reason="test", now=NOW)
    row = db.query(CampaignDelivery).one()
    assert row.status == "skipped" and row.error == "campaign_paused"
    cs.deliver_delivery(db, row.id, now=NOW)
    assert db.query(Notification).count() == 0
    assert cs.pause_all_campaigns(db, "owner", now=NOW) == 0


def test_global_pause_cancels_queued_deliveries_of_all_campaigns(db):
    _user(db, "g1")
    c1 = _campaign(db)
    cs.activate_campaign(db, c1.id, "owner", now=NOW)
    cs.tick(db, now=NOW, queue=None)
    assert db.query(CampaignDelivery).filter_by(status="queued").count() == 1
    assert cs.pause_all_campaigns(db, "owner", now=NOW) == 1
    assert db.query(CampaignDelivery).filter_by(status="queued").count() == 0
    assert db.query(CampaignDelivery).one().error == "campaign_paused"
    cs.deliver_delivery(db, db.query(CampaignDelivery).one().id, now=NOW)
    assert db.query(Notification).count() == 0


# ---- versioning, queue replacement, read-only permission -------------------

def test_version_change_is_immutable_and_replaces_queued_work(db):
    _user(db, "v1")
    campaign = _campaign(db)
    step1 = cs.get_steps(db, campaign)[0]
    old_text = step1.body
    cs.activate_campaign(db, campaign.id, "owner", now=NOW)
    cs.tick(db, now=NOW, queue=None)
    queued = db.query(CampaignDelivery).one()
    # Edit the active campaign: creates draft v2, old published version intact.
    cs.update_campaign(db, campaign.id, {"steps": [
        {"step_index": 1, "channel": "inbox_push", "delay_hours": 48,
         "title": "عنوان جدید", "body": "متن تازه", "path": "/app/tutor"},
    ]}, actor="owner")
    c = db.get(Campaign, campaign.id)
    assert c.draft_version == 2 and c.version == 1
    assert cs.get_steps(db, c, 1)[0].body == old_text
    assert cs.get_steps(db, c, 2)[0].body == "متن تازه"
    # A read-only actor cannot publish.
    with pytest.raises(PermissionError):
        cs.publish_campaign(db, campaign.id, "viewer", now=NOW)
    result = cs.publish_campaign(db, campaign.id, "owner", now=NOW + timedelta(hours=1))
    assert result["ok"] and result["version"] == 2
    db.refresh(queued)
    # The queued step still exists in v2, so it is migrated (never dropped and
    # never duplicated).
    assert queued.status == "queued" and queued.version == 2
    assert queued.step_id == cs.get_steps(db, c, 2)[0].id
    assert queued.error is None
    # Old version snapshot still has the old text; new version has the new one.
    hist = cr.campaign_report(db, campaign.id)
    v1 = next(v for v in hist["versions"] if v["version"] == 1)
    v2 = next(v for v in hist["versions"] if v["version"] == 2)
    assert v1["steps"][0]["body"] == old_text
    assert v2["steps"][0]["body"] == "متن تازه"
    # No re-entry: same membership row, version updated.
    members = db.query(CampaignMembership).filter_by(campaign_id=campaign.id).all()
    assert len(members) == 1 and members[0].version == 2


# ---- late SMS response / unknown != delivered ------------------------------

def test_late_sms_response_is_reconciled_not_resent(db):
    _user(db, "late", created_at=NOW - timedelta(hours=72))
    _consent(db, "late", True)
    campaign = _campaign(db)
    cs.activate_campaign(db, campaign.id, "owner", now=NOW)
    cs.tick(db, now=NOW, queue=None)
    _deliver_queued(db, campaign.id, NOW)
    later = NOW + timedelta(hours=73)
    cs.tick(db, now=later, queue=None)
    sms_row = db.query(CampaignDelivery).filter_by(channel="sms").one()
    provider = sms.get_simulated_provider()
    provider.timeout_keys.add(sms_row.idempotency_key)
    cs.deliver_delivery(db, sms_row.id, now=later)
    assert sms_row.status == "sending" and sms_row.error == "timeout"
    rep = cr.campaign_report(db, campaign.id, now=later)
    sms_perf = next(s for s in rep["steps"] if s["channel"] == "sms")
    assert sms_perf["delivered_proven"] == 0 and sms_perf["unknown"] == 1
    reconcile = cs.reconcile_sms_deliveries(db, now=later + timedelta(minutes=20))
    assert reconcile["sent"] == 1
    assert sms_row.status == "sent"
    assert len(provider.sent) == 1
    # A second tick creates no extra SMS row/attempt.
    cs.tick(db, now=later + timedelta(hours=1), queue=None)
    assert db.query(CampaignDelivery).filter_by(channel="sms").count() == 1


def test_click_alone_is_not_a_goal(db):
    u = _user(db, "clicker")
    campaign = _campaign(db)
    cs.activate_campaign(db, campaign.id, "owner", now=NOW)
    cs.tick(db, now=NOW, queue=None)
    _deliver_queued(db, campaign.id, NOW)
    delivery = db.query(CampaignDelivery).one()
    assert cs.record_click(db, u.id, delivery.id, now=NOW) is True
    assert cs.record_click(db, u.id, delivery.id, now=NOW) is True  # idempotent
    assert db.query(CampaignEvent).filter_by(event_name="clicked").count() == 1
    membership = db.query(CampaignMembership).one()
    assert membership.status == "active"
    assert db.query(CampaignEvent).filter_by(event_name="goal_achieved").count() == 0
    assert not cs.record_click(db, "someone-else", delivery.id)


# ---- SMS opt-out link ------------------------------------------------------

def test_sms_opt_out_token_is_signed_and_independent(db):
    u = _user(db, "optout")
    _consent(db, u.id, True)
    token = sms.sms_cancel_token(u.id)
    assert sms.verify_cancel_token(token + "x") is None
    assert cs.sms_opt_out(db, "bad-token") is None
    assert cs.sms_opt_out(db, token) == u.id
    assert db.get(SmsConsent, u.id).status is False
    assert db.get(UserSettings, u.id) is None   # general app settings untouched


# ---- R1 holdout comparison -------------------------------------------------

def test_r1_reports_paths_separately_and_no_incremental_cost_when_no_uplift(db):
    campaign = _campaign(db, holdout_percent=50)
    # Deterministically craft memberships to test the math without hash luck.
    for i in range(40):
        u = _user(db, f"t{i}")
        db.add(CampaignMembership(
            campaign_id=campaign.id, user_id=u.id, version=1, cohort="treatment",
            anchor_at=NOW - timedelta(days=9), entered_at=NOW - timedelta(days=9),
            status="completed" if i < 20 else "active"))
    for i in range(20):
        u = _user(db, f"h{i}")
        db.add(CampaignMembership(
            campaign_id=campaign.id, user_id=u.id, version=1, cohort="holdout",
            anchor_at=NOW - timedelta(days=9), entered_at=NOW - timedelta(days=9),
            status="completed" if i < 10 else "active"))
    db.commit()
    rep = cr.r1_report(db, campaign.id, now=NOW)
    assert rep["treatment"]["assigned"] == 40 and rep["holdout"]["assigned"] == 20
    assert rep["treatment"]["rate_pct"] == 50.0 and rep["holdout"]["rate_pct"] == 50.0
    assert rep["uplift_pp"] == 0.0
    assert rep["cost_per_incremental_outcome"] is None
    assert rep["cost_per_incremental_label"] == "قابل محاسبه نیست"
    assert rep["decision"] == "stop_or_review"
    # A different path reports separately.
    other = _campaign(db, template="purchase")
    db.get(Campaign, campaign.id).status = "active"
    other.status = "active"
    db.commit()
    rows = cr.all_paths_r1_report(db, now=NOW)
    assert {r["template_key"] for r in rows} == {"first_question", "purchase"}
    assert cr.r1_report(db, other.id, now=NOW)["treatment"]["assigned"] == 0
