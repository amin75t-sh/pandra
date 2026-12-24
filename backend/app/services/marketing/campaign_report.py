#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""C2 performance report, version history and R1 holdout comparison."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models.account import UserSettings
from backend.app.models.auth import User
from backend.app.models.analytics import ActivationFeedback
from backend.app.models.billing import Payment, Subscription
from backend.app.models.campaigns import (
    Campaign, CampaignAudit, CampaignDelivery, CampaignEvent, CampaignMembership,
    CampaignStep, CampaignVersion, SmsConsent)
from backend.app.models.final_exam import FinalExamAttempt
from backend.app.models.tutor import TutorSession
from backend.app.services.analytics.events import pseudonym
from backend.app.services.marketing import campaign_service as cs


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _naive(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def campaign_report(db: Session, campaign_id: str,
                    now: Optional[datetime] = None) -> dict[str, Any]:
    now = _naive(now) or _now()
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise ValueError("campaign not found")
    memberships = list(db.execute(
        select(CampaignMembership).where(
            CampaignMembership.campaign_id == campaign.id)).scalars())
    cohort_counts = {"treatment": 0, "holdout": 0}
    status_counts = {"active": 0, "exited": 0, "completed": 0, "expired": 0}
    exit_reasons: dict[str, int] = defaultdict(int)
    entry_reasons: dict[str, int] = defaultdict(int)
    for m in memberships:
        cohort_counts[m.cohort] = cohort_counts.get(m.cohort, 0) + 1
        status_counts[m.status] = status_counts.get(m.status, 0) + 1
        entry_reasons[m.entry_reason or "unknown"] += 1
        if m.exit_reason:
            exit_reasons[m.exit_reason] += 1

    deliveries = list(db.execute(
        select(CampaignDelivery).where(
            CampaignDelivery.campaign_id == campaign.id)).scalars())
    clicks: set[str] = set()
    events = list(db.execute(
        select(CampaignEvent).where(CampaignEvent.campaign_id == campaign.id)).scalars())
    for event in events:
        if event.event_name == "clicked" and event.delivery_id:
            clicks.add(event.delivery_id)

    by_step: dict[tuple[int, str], dict[str, Any]] = {}
    for d in deliveries:
        key = (d.step_index, d.channel)
        entry = by_step.setdefault(key, {
            "step_index": d.step_index, "channel": d.channel,
            "unique_users": set(), "accepted_by_service": set(),
            "delivered_proven": set(), "unknown": set(), "failed": set(),
            "skipped": set(), "simulated": set(), "clicked": set(),
            "errors": defaultdict(int), "cost_rials": 0,
        })
        entry["unique_users"].add(d.user_id)
        if d.channel == "inbox_push":
            if d.notification_id:
                entry["accepted_by_service"].add(d.user_id)
            if d.status == "sent":
                entry["delivered_proven"].add(d.user_id)
        else:
            provider = (getattr(d, "provider_name", None) or "").strip().lower()
            if d.provider_message_id:
                entry["accepted_by_service"].add(d.user_id)
            if d.status == "sent" and d.provider_message_id:
                if provider in ("simulated", "sim"):
                    # Simulated sends are NEVER real delivery proof.
                    entry["simulated"].add(d.user_id)
                else:
                    entry["delivered_proven"].add(d.user_id)
        if d.status in ("sending", "queued"):
            entry["unknown"].add(d.user_id)
        elif d.status == "failed":
            entry["failed"].add(d.user_id)
            entry["errors"][d.error or "failed"] += 1
        elif d.status == "skipped":
            entry["skipped"].add(d.user_id)
            entry["errors"][d.error or "skipped"] += 1
        if d.id in clicks:
            entry["clicked"].add(d.user_id)
        if d.channel == "sms" and d.status == "sent":
            entry["cost_rials"] += int(settings.CAMPAIGN_SMS_COST_RIALS)

    # Attribute membership goal/optout outcomes to each membership's last
    # sent delivery step/channel (so the performance tab shows per-step goals).
    last_sent: dict[str, tuple[int, str]] = {}
    by_membership: dict[str, list[CampaignDelivery]] = defaultdict(list)
    for d in deliveries:
        by_membership[d.membership_id].append(d)
    for mid, rows in by_membership.items():
        sent = [r for r in rows if r.status == "sent"]
        if sent:
            last = max(sent, key=lambda r: (_naive(r.sent_at) or _naive(r.created_at)
                                             or datetime.min, r.step_index))
            last_sent[mid] = (last.step_index, last.channel)
    goal_by_step: dict[tuple[int, str], set[str]] = defaultdict(set)
    optout_by_step: dict[tuple[int, str], set[str]] = defaultdict(set)
    for m in memberships:
        key = last_sent.get(m.id)
        if key is None:
            continue
        if m.status == "completed":
            goal_by_step[key].add(m.user_id)
        if m.exit_reason == "optout":
            optout_by_step[key].add(m.user_id)

    steps_payload = []
    for (step_index, channel), entry in sorted(by_step.items()):
        steps_payload.append({
            "step_index": step_index, "channel": channel,
            "unique_users": len(entry["unique_users"]),
            "accepted_by_service": len(entry["accepted_by_service"]),
            "delivered_proven": len(entry["delivered_proven"]),
            "simulated_sent": len(entry["simulated"]),
            "unknown": len(entry["unknown"]),
            "failed": len(entry["failed"]),
            "skipped": len(entry["skipped"]),
            "clicked": len(entry["clicked"]),
            "goal_achieved_users": len(goal_by_step.get((step_index, channel), set())),
            "optouts": len(optout_by_step.get((step_index, channel), set())),
            "errors": dict(entry["errors"]),
            "cost_rials": entry["cost_rials"],
        })
    total_cost = sum(row["cost_rials"] for row in steps_payload)

    versions = []
    for v in db.execute(
            select(CampaignVersion).where(CampaignVersion.campaign_id == campaign.id)
            .order_by(CampaignVersion.version)).scalars():
        versions.append({
            "version": v.version, "published_at": v.published_at.isoformat() if v.published_at else None,
            "created_by": v.created_by, "immutable": v.published_at is not None,
            "steps": v.snapshot.get("steps", []) if isinstance(v.snapshot, dict) else [],
            "audience_at_publish": (v.snapshot.get("audience_at_publish")
                                     if isinstance(v.snapshot, dict) else None),
        })
    audits = [{
        "at": a.created_at.isoformat() if a.created_at else None,
        "actor": a.actor, "action": a.action, "detail": a.detail,
    } for a in db.execute(
        select(CampaignAudit).where(CampaignAudit.campaign_id == campaign.id)
        .order_by(CampaignAudit.created_at)).scalars()]

    return {
        "campaign": {
            "id": campaign.id, "key": campaign.key, "title_fa": campaign.title_fa,
            "template_key": campaign.template_key, "goal": campaign.goal,
            "status": campaign.status, "version": campaign.version,
            "draft_version": campaign.draft_version,
            "holdout_percent": campaign.holdout_percent,
            "rollout_percent": campaign.rollout_percent,
            "paused_reason": campaign.paused_reason,
        },
        "audience": {
            "assigned": len(memberships),
            "treatment": cohort_counts["treatment"],
            "holdout": cohort_counts["holdout"],
            "statuses": status_counts,
            "entry_reasons": dict(entry_reasons),
            "exit_reasons": dict(exit_reasons),
        },
        "steps": steps_payload,
        "goal_achieved_users": status_counts["completed"],
        "cost_rials": total_cost,
        "versions": versions,
        "audit": audits,
    }


# ---- R1 holdout comparison --------------------------------------------------

MIN_TREATMENT = 30
MIN_HOLDOUT = 10


def _membership_outcome(db: Session, campaign: Campaign,
                        membership: CampaignMembership,
                        window_end: datetime) -> bool:
    entered = _naive(membership.entered_at)
    if membership.status == "completed":
        exited = _naive(membership.exited_at) if membership.exited_at else entered
        if exited is None or exited <= window_end:
            return True
    if db.execute(select(CampaignEvent.id).where(
            CampaignEvent.membership_id == membership.id,
            CampaignEvent.event_name == "goal_achieved")).first():
        return True
    if entered > window_end:
        return False
    user_id = membership.user_id
    template = campaign.template_key
    if template == "first_question":
        return cs.has_real_question(db, user_id, since=entered, until=window_end)
    if template == "lapsed_return":
        row = db.execute(select(User).where(User.id == user_id)).scalars().first()
        if row is not None and row.last_learning_at is not None \
                and entered <= _naive(row.last_learning_at) <= window_end:
            return True
        if db.execute(select(TutorSession.id).where(
                TutorSession.user_id == user_id,
                TutorSession.created_at >= entered,
                TutorSession.created_at <= window_end)).first():
            return True
        return db.execute(select(FinalExamAttempt.id).where(
            FinalExamAttempt.user_id == user_id,
            FinalExamAttempt.started_at >= entered,
            FinalExamAttempt.started_at <= window_end)).first() is not None
    if template == "purchase":
        if db.execute(select(Payment.id).where(
                Payment.user_id == user_id, Payment.status == "paid",
                Payment.created_at >= entered,
                Payment.created_at <= window_end)).first():
            return True
        sub = db.execute(select(Subscription).where(
            Subscription.user_id == user_id,
            Subscription.starts_at >= entered,
            Subscription.starts_at <= window_end)).scalars().first()
        return sub is not None
    if template == "profile_incomplete":
        user = db.get(User, user_id)
        return bool(user and all((v or "").strip() for v in
                                  (user.display_name, user.grade, user.field)))
    return membership.status == "completed"


def r1_report(db: Session, campaign_id: str,
              now: Optional[datetime] = None) -> dict[str, Any]:
    """Separate treatment/holdout outcome with all assigned members in the
    denominator, 7-day window from allocation, and a decision per experiment."""
    now = _naive(now) or _now()
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise ValueError("campaign not found")
    memberships = list(db.execute(
        select(CampaignMembership).where(
            CampaignMembership.campaign_id == campaign.id)).scalars())
    buckets = {"treatment": {"assigned": 0, "mature": 0, "outcomes": 0,
                             "immature": 0, "early_outcomes": 0},
               "holdout": {"assigned": 0, "mature": 0, "outcomes": 0,
                           "immature": 0, "early_outcomes": 0}}
    optouts = {"treatment": 0, "holdout": 0}
    for m in memberships:
        cohort = "holdout" if m.cohort == "holdout" else "treatment"
        buckets[cohort]["assigned"] += 1
        entered = _naive(m.entered_at)
        window_end = entered + timedelta(days=7)
        healthy_window_end = min(window_end, _naive(m.anchor_at) + timedelta(
            hours=campaign.deadline_hours or 336))
        if now >= healthy_window_end:
            buckets[cohort]["mature"] += 1
            if _membership_outcome(db, campaign, m, healthy_window_end):
                buckets[cohort]["outcomes"] += 1
        else:
            buckets[cohort]["immature"] += 1
            # Not counted in the 7-day rate yet; expose separately so early
            # activity never biases a comparison before the window closes.
            if _membership_outcome(db, campaign, m, min(now, healthy_window_end)):
                buckets[cohort]["early_outcomes"] += 1
        if m.exit_reason == "optout":
            optouts[cohort] += 1

    def pct(num: int, den: int) -> float:
        return round(num / den * 100, 2) if den else 0.0

    t, h = buckets["treatment"], buckets["holdout"]
    # Rates use MATURE windows only (7 days from allocation, or the campaign
    # deadline if shorter); all assigned members remain visible in `assigned`.
    t_rate = pct(t["outcomes"], t["mature"])
    h_rate = pct(h["outcomes"], h["mature"])
    # Dissatisfaction / one-answer feedback by cohort (pseudonymous join).
    cohort_keys = {"treatment": set(), "holdout": set()}
    for m in memberships:
        cohort = "holdout" if m.cohort == "holdout" else "treatment"
        cohort_keys[cohort].add(pseudonym(m.user_id))
    feedback_rows = list(db.execute(select(ActivationFeedback)).scalars())
    fb = {"treatment": {"responses": 0, "not_helpful": 0, "text_hard": 0,
                        "got_answer": 0, "not_enough_bamboo": 0, "saw_error": 0},
          "holdout": {"responses": 0, "not_helpful": 0, "text_hard": 0,
                      "got_answer": 0, "not_enough_bamboo": 0, "saw_error": 0}}
    for row in feedback_rows:
        for cohort, keys in cohort_keys.items():
            if row.user_key in keys:
                bucket = fb[cohort]
                bucket["responses"] += 1
                if row.reason in bucket:
                    bucket[row.reason] += 1
                break
    t_dissat = fb["treatment"]["not_helpful"] + fb["treatment"]["text_hard"]
    h_dissat = fb["holdout"]["not_helpful"] + fb["holdout"]["text_hard"]
    t_dissat_pct = pct(t_dissat, max(t["assigned"], 1))
    h_dissat_pct = pct(h_dissat, max(h["assigned"], 1))
    quality_drop = (t_dissat_pct - h_dissat_pct) > 5.0
    uplift_pp = round(t_rate - h_rate, 2)
    deliveries = list(db.execute(
        select(CampaignDelivery).where(
            CampaignDelivery.campaign_id == campaign.id)).scalars())
    cost = sum(int(settings.CAMPAIGN_SMS_COST_RIALS)
               for d in deliveries if d.channel == "sms" and d.status == "sent")
    errors = sum(1 for d in deliveries if d.status == "failed")
    incremental = (t["mature"] * (t_rate - h_rate) / 100.0)
    cost_per_incremental = (round(cost / incremental, 1)
                            if incremental > 0 else None)
    insufficient = (t["mature"] < MIN_TREATMENT or h["mature"] < MIN_HOLDOUT)
    optout_diff_pp = pct(optouts["treatment"], max(t["assigned"], 1)) - pct(
        optouts["holdout"], max(h["assigned"], 1))
    if insufficient or h["mature"] == 0:
        decision = "collect_more_data"
        decision_fa = "نمونهٔ ناکافی — نتیجه نامطمئن است؛ نمونه را تکمیل کنید."
    elif uplift_pp > 0 and optout_diff_pp <= 0.5 and not quality_drop:
        decision = "limited_expand"
        decision_fa = "بهبود قابل اتکا؛ گسترش محدود با پایش کیفیت."
    else:
        decision = "stop_or_review"
        decision_fa = ("افت کیفیت (نارضایتی/لغو) در گروه آزمایش؛ متوقف و بررسی شود."
                       if quality_drop else
                       "بدون بهبود کافی یا با افت کیفیت؛ متوقف و علت بررسی شود.")
    return {
        "campaign_id": campaign.id, "template_key": campaign.template_key,
        "title_fa": campaign.title_fa, "window_days": 7,
        "treatment": {"assigned": t["assigned"], "mature": t["mature"],
                      "immature": t["immature"], "early_outcomes": t["early_outcomes"],
                      "outcomes": t["outcomes"], "rate_pct": t_rate},
        "holdout": {"assigned": h["assigned"], "mature": h["mature"],
                    "immature": h["immature"], "early_outcomes": h["early_outcomes"],
                    "outcomes": h["outcomes"], "rate_pct": h_rate},
        "uplift_pp": uplift_pp,
        "incremental_outcomes": round(incremental, 2),
        "cost_rials": cost,
        "cost_per_incremental_outcome": cost_per_incremental,
        "cost_per_incremental_label": ("قابل محاسبه نیست" if cost_per_incremental is None
                                       else None),
        "optouts": optouts,
        "optout_diff_pp": round(optout_diff_pp, 2),
        "dissatisfaction": {
            "treatment": t_dissat, "holdout": h_dissat,
            "treatment_pct": t_dissat_pct, "holdout_pct": h_dissat_pct,
        },
        "solved_with_one_answer": {
            "treatment": fb["treatment"]["got_answer"],
            "holdout": fb["holdout"]["got_answer"],
        },
        "feedback": fb,
        "quality_drop": quality_drop,
        "delivery_errors": errors,
        "insufficient_sample": insufficient,
        "uncertain": insufficient,
        "decision": decision,
        "decision_fa": decision_fa,
    }


def all_paths_r1_report(db: Session, now: Optional[datetime] = None) -> list[dict]:
    rows = []
    for campaign in db.execute(
            select(Campaign).where(Campaign.status.in_(
                ("active", "paused", "ended", "scheduled")))
            .order_by(Campaign.priority, Campaign.key)).scalars():
        rows.append(r1_report(db, campaign.id, now=now))
    return rows
