#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Campaign engine: templates, entry/exit rules, planning, delivery, lifecycle.

Every path has ONE shared entry/exit evaluator used by preview, the planner and
delivery (so they cannot drift). Membership is stored independently of sends;
one learner enters a campaign once (unique campaign+user) even across versions.
"""
from __future__ import annotations

import hashlib
import logging
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional
from zoneinfo import ZoneInfo
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models.account import UserSettings
from backend.app.models.analytics import AnalyticsEvent
from backend.app.models.auth import User
from backend.app.models.billing import Payment, Subscription
from backend.app.models.campaigns import (
    Campaign, CampaignAudit, CampaignDelivery, CampaignEvent, CampaignMembership,
    CampaignStep, CampaignVersion, SmsConsent)
from backend.app.models.final_exam import FinalExamAttempt
from backend.app.models.notification import Notification
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.models.tutor_attachment import TutorAttachment
from backend.app.models.tutor_voice import TutorVoice
from backend.app.services.analytics.events import pseudonym
from backend.app.services.analytics.activation_report import (
    NON_SUBJECT_TEXTS, normalize_text)
from backend.app.services.marketing import sms_provider as sms

log = logging.getLogger("campaigns")

CAMPAIGN_WORKER_PATH = "backend.app.workers.campaign_jobs.deliver_campaign_delivery"

TEMPLATES: dict[str, dict[str, Any]] = {
    "first_question": {
        "label_fa": "اولین سؤال",
        "goal": "ارسال اولین سؤال درسی در هفتهٔ اول ثبت‌نام",
        "exit_event": "first_question",
        "deadline_hours": 168,
        "entry_delay_hours": 48,
        "priority": 10,
        "steps": [
            {
                "step_index": 1, "channel": "inbox_push", "delay_hours": 48,
                "title": "اولین سؤالت رو بپرس",
                "body": "یه سؤال از درس امروزت رو بنویس یا عکسش رو بفرست.",
                "path": "/app/tutor",
            },
            {
                "step_index": 2, "channel": "sms", "delay_hours": 72,
                "sms_text": "پاندرابات | اولین سؤال درسیت رو اینجا بپرس. {لینک همدرس} {لغو}",
                "path": "/app/tutor",
            },
        ],
    },
    "lapsed_return": {
        "label_fa": "بازگشت",
        "goal": "بازگشت آموزشی پس از یک هفته بی‌فعالیتی",
        "exit_event": "return",
        "deadline_hours": 336,
        "entry_delay_hours": 168,
        "priority": 30,
        "steps": [
            {
                "step_index": 1, "channel": "inbox_push", "delay_hours": 168,
                "title": "اگه هنوز سؤالی مونده",
                "body": "اگه هنوز سؤالی مونده، می‌تونی گفت‌وگوی قبلیت رو ادامه بدی.",
                "path": "/app/tutor",
            },
        ],
    },
    "purchase": {
        "label_fa": "فروش",
        "goal": "خرید موفق یکتا در پنجرهٔ گزارش",
        "exit_event": "purchase",
        "deadline_hours": 168,
        "entry_delay_hours": 24,
        "priority": 20,
        "steps": [
            {
                "step_index": 1, "channel": "inbox_push", "delay_hours": 24,
                "title": "گزینه‌های اشتراک و بامبو",
                "body": "اگر هنوز به اعتبار بیشتری نیاز داری، می‌تونی گزینه‌ها رو دوباره ببینی.",
                "path": "/app/plans",
            },
            {
                "step_index": 2, "channel": "sms", "delay_hours": 72,
                "sms_text": "پاندرابات | برای دیدن گزینه‌های اشتراک و بامبو اینجا رو باز کن. {لینک طرح‌ها} {لغو}",
                "path": "/app/plans",
            },
        ],
    },
    "profile_incomplete": {
        "label_fa": "پروفایل ناقص",
        "goal": "تکمیل پروفایل",
        "exit_event": "profile_complete",
        "deadline_hours": 720,
        "entry_delay_hours": 24,
        "priority": 5,
        "steps": [
            {
                "step_index": 1, "channel": "inbox_push", "delay_hours": 24,
                "title": "پروفایلت یه قدم مونده",
                "body": "اسم و پایه‌ات رو کامل کن تا پاندرابات دقیق‌تر کمکت کنه.",
                "path": "/complete-profile",
            },
        ],
    },
}

EXIT_LABELS_FA = {
    "goal": "تحقق هدف",
    "optout": "انصراف",
    "deadline": "پایان مهلت",
    "pending_payment": "پرداخت نامشخص",
    "no_consent": "نبود رضایت پیامکی",
    "campaign_paused": "توقف کمپین",
    "version_replaced": "جایگزینی نسخه",
    "campaign_not_active": "کمپین فعال نیست",
}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _naive(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _parse_dt(value: Any) -> Optional[datetime]:
    """Accept a datetime or an ISO string (panel JSON); never crash a 500."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return _naive(value)
    if isinstance(value, str):
        try:
            return _naive(datetime.fromisoformat(value.strip().replace("Z", "+00:00")))
        except ValueError as exc:
            raise ValueError(f"invalid datetime: {value!r}") from exc
    raise ValueError(f"invalid datetime: {value!r}")


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.XP_TIMEZONE)


def _bucket(key: str, user_id: str, salt: str) -> int:
    digest = hashlib.sha256(f"{salt}:{key}:{user_id}".encode()).hexdigest()
    return int(digest, 16) % 100


LEGACY_TEMPLATE_MAP = {
    "never_chatted": "first_question",
    "lapsed": "lapsed_return",
    "profile_incomplete": "profile_incomplete",
    "expired_paid": "purchase",
}


def template_for_legacy_flow(flow_key: str) -> Optional[str]:
    return LEGACY_TEMPLATE_MAP.get(flow_key)


def template(key: str) -> dict[str, Any]:
    if key not in TEMPLATES:
        raise ValueError(f"unknown campaign template: {key!r}")
    return TEMPLATES[key]


def template_steps(key: str) -> list[dict[str, Any]]:
    return [dict(s) for s in template(key)["steps"]]


def _profile_complete(user: User) -> bool:
    return all(bool((v or "").strip()) for v in (user.display_name, user.grade, user.field))


def _active_subscription(db: Session, user_id: str, now: datetime) -> Optional[Subscription]:
    return db.execute(
        select(Subscription).where(
            Subscription.user_id == user_id, Subscription.status == "active",
            Subscription.ends_at > now)
        .order_by(Subscription.ends_at.desc())
    ).scalars().first()


def _pending_payment(db: Session, user_id: str) -> Optional[Payment]:
    return db.execute(
        select(Payment).where(Payment.user_id == user_id, Payment.status == "pending")
        .order_by(Payment.created_at.desc())
    ).scalars().first()


def _latest_failed_payment(db: Session, user_id: str) -> Optional[Payment]:
    return db.execute(
        select(Payment).where(Payment.user_id == user_id, Payment.status == "failed")
        .order_by(Payment.created_at.desc())
    ).scalars().first()


def _paid_payment_after(db: Session, user_id: str,
                        since: Optional[datetime] = None) -> Optional[Payment]:
    q = select(Payment).where(Payment.user_id == user_id, Payment.status == "paid")
    if since is not None:
        q = q.where(Payment.created_at >= since)
    return db.execute(q.order_by(Payment.created_at.desc())).scalars().first()


def has_real_question(db: Session, user_id: str,
                      since: Optional[datetime] = None,
                      until: Optional[datetime] = None) -> bool:
    q = (db.query(TutorMessage)
         .join(TutorSession, TutorMessage.session_id == TutorSession.id)
         .filter(TutorSession.user_id == user_id, TutorMessage.author == "user"))
    if since is not None:
        q = q.filter(TutorMessage.created_at >= since)
    if until is not None:
        q = q.filter(TutorMessage.created_at <= until)
    for msg in q.all():
        text = (msg.text or "").strip()
        if text:
            norm = normalize_text(text)
            if norm and norm not in NON_SUBJECT_TEXTS:
                return True
        if msg.id:
            if db.query(TutorAttachment.id).filter_by(message_id=msg.id).first():
                return True
            if db.query(TutorVoice.id).filter_by(message_id=msg.id).first():
                return True
    # Analytics events are a second, order-safe witness for newer data.
    eq = db.query(AnalyticsEvent).filter(
        AnalyticsEvent.user_key == pseudonym(user_id),
        AnalyticsEvent.event_type == "question_accepted")
    if since is not None:
        eq = eq.filter(AnalyticsEvent.occurred_at >= since)
    if until is not None:
        eq = eq.filter(AnalyticsEvent.occurred_at <= until)
    return eq.first() is not None


def _learning_after(db: Session, user: User, since: datetime) -> bool:
    if user.last_learning_at is not None and _naive(user.last_learning_at) >= since:
        return True
    if db.query(TutorSession.id).filter(
            TutorSession.user_id == user.id,
            TutorSession.created_at >= since).first():
        return True
    if db.query(FinalExamAttempt.id).filter(
            FinalExamAttempt.user_id == user.id,
            FinalExamAttempt.started_at >= since).first():
        return True
    return False


def _common_exclusion(db: Session, user: User, now: datetime) -> Optional[str]:
    if not user.is_active:
        return "inactive"
    if user.is_admin:
        return "admin"
    if not user.created_at:
        return "no_timestamp"
    settings_row = db.get(UserSettings, user.id)
    if settings_row is not None and settings_row.smart_reminders is False:
        return "opted_out"
    return None


def evaluate_entry(db: Session, template_key: str, user: User,
                   now: datetime, *, deadline_hours: Optional[int] = None) -> dict[str, Any]:
    """Shared entry evaluation for preview, planner and delivery."""
    now = _naive(now)
    common = _common_exclusion(db, user, now)
    if common:
        return {"eligible": False, "reason": common}
    created = _naive(user.created_at)
    tpl = TEMPLATES.get(template_key)
    if tpl is None:
        return {"eligible": False, "reason": "unknown_template"}
    deadline_h = deadline_hours or tpl.get("deadline_hours")

    if template_key == "first_question":
        if not _profile_complete(user):
            return {"eligible": False, "reason": "profile_incomplete"}
        if has_real_question(db, user.id):
            return {"eligible": False, "reason": "already_asked"}
        anchor = created
        entry_at = anchor + timedelta(hours=tpl["entry_delay_hours"])
        deadline = anchor + timedelta(hours=deadline_h)
        if now < entry_at:
            return {"eligible": False, "reason": "not_due", "anchor_at": anchor}
        if now >= deadline:
            return {"eligible": False, "reason": "deadline_passed", "anchor_at": anchor}
        return {"eligible": True, "reason": "signup_48h_no_question",
                "anchor_at": anchor, "entry_at": entry_at, "deadline_at": deadline}

    if template_key == "lapsed_return":
        last = _naive(user.last_learning_at)
        if last is None:
            return {"eligible": False, "reason": "no_learning_history"}
        if _active_subscription(db, user.id, now) is not None:
            return {"eligible": False, "reason": "active_subscription"}
        anchor = last
        entry_at = anchor + timedelta(hours=tpl["entry_delay_hours"])
        deadline = entry_at + timedelta(hours=deadline_h)
        if now < entry_at:
            return {"eligible": False, "reason": "not_due", "anchor_at": anchor}
        if now >= deadline:
            return {"eligible": False, "reason": "deadline_passed", "anchor_at": anchor}
        return {"eligible": True, "reason": "inactivity_7d",
                "anchor_at": anchor, "entry_at": entry_at, "deadline_at": deadline}

    if template_key == "purchase":
        if _active_subscription(db, user.id, now) is not None:
            return {"eligible": False, "reason": "active_subscription"}
        if _pending_payment(db, user.id) is not None:
            return {"eligible": False, "reason": "pending_payment"}
        if _paid_payment_after(db, user.id, now - timedelta(days=30)) is not None:
            return {"eligible": False, "reason": "recent_payment"}
        failed = _latest_failed_payment(db, user.id)
        if failed is None:
            return {"eligible": False, "reason": "no_purchase_signal"}
        if _paid_payment_after(db, user.id, _naive(failed.created_at)) is not None:
            return {"eligible": False, "reason": "purchased"}
        anchor = _naive(failed.created_at)
        entry_at = anchor + timedelta(hours=tpl["entry_delay_hours"])
        deadline = anchor + timedelta(hours=deadline_h)
        if now < entry_at:
            return {"eligible": False, "reason": "not_due", "anchor_at": anchor}
        if now >= deadline:
            return {"eligible": False, "reason": "deadline_passed", "anchor_at": anchor}
        return {"eligible": True, "reason": "failed_payment_24h",
                "anchor_at": anchor, "entry_at": entry_at, "deadline_at": deadline}

    if template_key == "profile_incomplete":
        if _profile_complete(user):
            return {"eligible": False, "reason": "profile_complete"}
        anchor = created
        entry_at = anchor + timedelta(hours=tpl["entry_delay_hours"])
        deadline = entry_at + timedelta(hours=deadline_h)
        if now < entry_at:
            return {"eligible": False, "reason": "not_due", "anchor_at": anchor}
        if now >= deadline:
            return {"eligible": False, "reason": "deadline_passed", "anchor_at": anchor}
        return {"eligible": True, "reason": "profile_incomplete_24h",
                "anchor_at": anchor, "entry_at": entry_at, "deadline_at": deadline}

    return {"eligible": False, "reason": "unknown_template"}


def evaluate_member_state(db: Session, campaign: Campaign, membership: CampaignMembership,
                          now: datetime) -> dict[str, Any]:
    """Shared exit/goal check for a stored membership, used before planning and
    again right before delivery."""
    now = _naive(now)
    user = db.get(User, membership.user_id)
    if user is None:
        return {"state": "exit", "reason": "missing_user"}
    common = _common_exclusion(db, user, now)
    if common == "opted_out":
        return {"state": "exit", "reason": "optout"}
    anchor = _naive(membership.anchor_at)
    entered = _naive(membership.entered_at)
    template_key = campaign.template_key
    deadline_h = campaign.deadline_hours or TEMPLATES.get(template_key, {}).get("deadline_hours", 168)

    if template_key == "first_question":
        if has_real_question(db, user.id, since=entered):
            return {"state": "goal", "reason": "goal", "goal_event": "first_question"}
        deadline = anchor + timedelta(hours=deadline_h)
        if now >= deadline:
            return {"state": "exit", "reason": "deadline"}
        if not _profile_complete(user):
            return {"state": "exit", "reason": "profile_incomplete"}

    elif template_key == "lapsed_return":
        if _learning_after(db, user, entered):
            return {"state": "goal", "reason": "goal", "goal_event": "return"}
        deadline = entered + timedelta(hours=deadline_h)
        if now >= deadline:
            return {"state": "exit", "reason": "deadline"}

    elif template_key == "purchase":
        if (_paid_payment_after(db, user.id, entered) is not None
                or _active_subscription(db, user.id, now) is not None):
            return {"state": "goal", "reason": "goal", "goal_event": "purchase"}
        if _pending_payment(db, user.id) is not None:
            return {"state": "exit", "reason": "pending_payment"}
        deadline = anchor + timedelta(hours=deadline_h)
        if now >= deadline:
            return {"state": "exit", "reason": "deadline"}

    elif template_key == "profile_incomplete":
        if _profile_complete(user):
            return {"state": "goal", "reason": "goal", "goal_event": "profile_complete"}
        deadline = entered + timedelta(hours=deadline_h)
        if now >= deadline:
            return {"state": "exit", "reason": "deadline"}
    else:
        return {"state": "exit", "reason": "unknown_template"}

    return {"state": "active"}


def _mask_phone(phone: str) -> str:
    p = phone or ""
    if len(p) <= 4:
        return "***"
    return p[:5] + "***" + p[-3:]


def _sms_consent_ok(db: Session, user_id: str) -> bool:
    row = db.get(SmsConsent, user_id)
    return row is not None and row.status is True


def set_sms_consent(db: Session, user_id: str, status: bool,
                    source: str = "settings", now: Optional[datetime] = None) -> SmsConsent:
    now = _naive(now) or _now()
    user = db.get(User, user_id)
    if user is None:
        raise ValueError("user not found")
    row = db.get(SmsConsent, user_id)
    if row is None:
        row = SmsConsent(user_id=user_id, phone=user.phone, status=status,
                         source=source)
        db.add(row)
    row.phone = user.phone
    row.status = bool(status)
    row.source = source
    if status:
        row.consented_at = now
    else:
        row.revoked_at = now
    db.commit()
    return row


def sms_opt_out(db: Session, token: str, now: Optional[datetime] = None) -> Optional[str]:
    user_id = sms.verify_cancel_token(token or "")
    if not user_id:
        return None
    if db.get(User, user_id) is not None:
        set_sms_consent(db, user_id, False, source="sms_link", now=now)
    return user_id


# ---- audience preview ------------------------------------------------------

def preview_audience(db: Session, template_key: str, *, key: str = "preview",
                     holdout_percent: int = 10, rollout_percent: int = 100,
                     now: Optional[datetime] = None,
                     deadline_hours: Optional[int] = None) -> dict[str, Any]:
    now = _naive(now) or _now()
    exclusions: Counter = Counter()
    eligible: list[User] = []
    for user in db.execute(select(User).order_by(User.id)).scalars():
        res = evaluate_entry(db, template_key, user, now,
                             deadline_hours=deadline_hours)
        if not res["eligible"]:
            exclusions[res["reason"]] += 1
            continue
        if _bucket(key, user.id, "rollout") >= rollout_percent:
            exclusions["rollout"] += 1
            continue
        eligible.append(user)
    holdout = [u for u in eligible if _bucket(key, u.id, "holdout") < holdout_percent]
    treatment = [u for u in eligible if u not in holdout]
    sms_ok = sms.sms_available()
    sms_consented = [u for u in treatment if _sms_consent_ok(db, u.id)]
    samples = [{"user_key": pseudonym(u.id), "phone": _mask_phone(u.phone)}
               for u in eligible[:5]]
    return {
        "computed_at": now.isoformat(),
        "initial_count": sum(exclusions.values()) + len(eligible),
        "eligible_now": len(eligible),
        "treatment": len(treatment),
        "holdout": len(holdout),
        "excluded": dict(exclusions),
        "channels": {
            "inbox_push": len(treatment),
            "sms": len(sms_consented) if sms_ok else 0,
            "sms_consent_ok": len(sms_consented),
            "sms_provider_available": sms_ok,
        },
        "samples": samples,
    }


# ---- validation -------------------------------------------------------------

def get_steps(db: Session, campaign: Campaign, version: Optional[int] = None) -> list[CampaignStep]:
    v = version if version is not None else campaign.draft_version
    return list(db.execute(
        select(CampaignStep).where(CampaignStep.campaign_id == campaign.id,
                                   CampaignStep.version == v)
        .order_by(CampaignStep.step_index)).scalars())


def validate_campaign(db: Session, campaign: Campaign,
                      steps: Optional[list[CampaignStep]] = None,
                      now: Optional[datetime] = None,
                      include_audience: bool = False) -> list[str]:
    errors: list[str] = []
    if not (campaign.title_fa or "").strip():
        errors.append("نام کمپین لازم است.")
    if campaign.template_key not in TEMPLATES:
        errors.append("الگوی مخاطب نامعتبر است.")
    if not (campaign.goal or "").strip():
        errors.append("هدف قابل سنجش لازم است.")
    if not (campaign.exit_event or "").strip():
        errors.append("رویداد خروج لازم است.")
    if not (0 <= (campaign.holdout_percent or 0) <= 100):
        errors.append("سهم گروه شاهد باید بین ۰ تا ۱۰۰ باشد.")
    if not (0 < (campaign.rollout_percent or 0) <= 100):
        errors.append("سهم اجرا باید بین ۱ تا ۱۰۰ باشد.")
    if not (0 <= (campaign.window_start_hour or 0) < (campaign.window_end_hour or 0) <= 24):
        errors.append("بازهٔ ساعت تهران نامعتبر است.")
    if campaign.start_at and campaign.end_at and _naive(campaign.end_at) <= _naive(campaign.start_at):
        errors.append("پایان کمپین باید بعد از شروع باشد.")
    steps = steps if steps is not None else get_steps(db, campaign)
    if not steps:
        errors.append("کمپین حداقل یک مرحله لازم دارد.")
    seen_indexes = set()
    has_sms = False
    for step in steps:
        if step.step_index in seen_indexes:
            errors.append(f"شمارهٔ مرحلهٔ تکراری: {step.step_index}")
        seen_indexes.add(step.step_index)
        if step.channel not in ("inbox_push", "sms"):
            errors.append(f"کانال نامعتبر در مرحله {step.step_index}")
        if step.delay_hours < 0:
            errors.append(f"فاصلهٔ زمانی منفی در مرحله {step.step_index}")
        if step.channel == "sms":
            has_sms = True
            if step.step_index == 1:
                errors.append("پیامک در گام اول مجاز نیست.")
            if not sms.sms_available():
                errors.append("سرویس پیامک در دسترس نیست؛ فعال‌سازی مرحلهٔ پیامکی مسدود است.")
            for err in sms.template_errors(step.sms_text or "", sms=True):
                errors.append(f"مرحله {step.step_index}: {err}")
        else:
            if not (step.body or "").strip():
                errors.append(f"متن مرحله {step.step_index} خالی است.")
            if not (step.path or "").startswith("/"):
                errors.append(f"مقصد مرحله {step.step_index} نامعتبر است.")
            for err in sms.template_errors(step.body or "", sms=False):
                errors.append(f"مرحله {step.step_index}: {err}")
        if step.step_index > 1:
            prev = next((s for s in steps if s.step_index == step.step_index - 1), None)
            if prev is None:
                errors.append(f"مرحلهٔ قبل از {step.step_index} وجود ندارد.")
    if has_sms and campaign.sms_enabled is False:
        errors.append("مرحلهٔ پیامکی در این کمپین غیرفعال است.")
    if has_sms and not sms.signing_secret():
        errors.append("سازوکار رضایت/لغو پیامک پیکربندی نشده است.")
    if include_audience and campaign.template_key in TEMPLATES:
        preview = preview_audience(
            db, campaign.template_key, key=campaign.key,
            holdout_percent=campaign.holdout_percent or 0,
            rollout_percent=campaign.rollout_percent or 100,
            deadline_hours=campaign.deadline_hours, now=now)
        if preview["eligible_now"] == 0:
            errors.append("هیچ مخاطب واجد شرایطی وجود ندارد.")
    return errors


DRAFT_FIELDS = ("title_fa", "goal", "exit_event", "priority", "holdout_percent",
                "rollout_percent", "window_start_hour", "window_end_hour",
                "start_at", "end_at", "deadline_hours", "sms_enabled")


def _config_value(field: str, value: Any) -> Any:
    if field in ("start_at", "end_at"):
        return _parse_dt(value)
    if field in ("priority", "holdout_percent", "rollout_percent",
                 "window_start_hour", "window_end_hour"):
        return int(value)
    if field == "deadline_hours":
        return int(value) if value not in (None, "") else None
    if field == "sms_enabled":
        return bool(value)
    return value


def _effective_campaign(campaign: Campaign) -> SimpleNamespace:
    """The campaign as the NEXT draft sees it: live fields overlaid with the
    pending draft_config (which never touches the live row before publish)."""
    values: dict[str, Any] = {f: getattr(campaign, f) for f in DRAFT_FIELDS}
    for field, raw in (campaign.draft_config or {}).items():
        if field in DRAFT_FIELDS:
            if field in ("start_at", "end_at") and isinstance(raw, str):
                values[field] = _parse_dt(raw)
            else:
                values[field] = raw
    ns = SimpleNamespace(**values)
    ns.id = campaign.id
    ns.key = campaign.key
    ns.template_key = campaign.template_key
    return ns


def _snapshot(campaign: Any, steps: list[CampaignStep]) -> dict[str, Any]:
    return {
        "id": campaign.id, "key": campaign.key, "template_key": campaign.template_key,
        "title_fa": campaign.title_fa, "goal": campaign.goal,
        "exit_event": campaign.exit_event, "priority": campaign.priority,
        "holdout_percent": campaign.holdout_percent,
        "rollout_percent": campaign.rollout_percent,
        "window_start_hour": campaign.window_start_hour,
        "window_end_hour": campaign.window_end_hour,
        "start_at": campaign.start_at.isoformat() if campaign.start_at else None,
        "end_at": campaign.end_at.isoformat() if campaign.end_at else None,
        "deadline_hours": campaign.deadline_hours,
        "sms_enabled": campaign.sms_enabled,
        "steps": [
            {"step_index": s.step_index, "channel": s.channel,
             "delay_hours": s.delay_hours, "title": s.title, "body": s.body,
             "path": s.path, "sms_text": s.sms_text}
            for s in sorted(steps, key=lambda x: x.step_index)
        ],
    }


def _audit(db: Session, campaign_id: Optional[str], actor: str, action: str,
           detail: Optional[dict] = None) -> None:
    db.add(CampaignAudit(campaign_id=campaign_id, actor=actor, action=action,
                         detail=detail))


def _write_steps(db: Session, campaign: Campaign, version: int,
                 steps_data: list[dict]) -> list[CampaignStep]:
    db.query(CampaignStep).filter_by(campaign_id=campaign.id, version=version).delete()
    rows = []
    for raw in steps_data:
        row = CampaignStep(
            campaign_id=campaign.id, version=version,
            step_index=int(raw.get("step_index", len(rows) + 1)),
            channel=raw.get("channel", "inbox_push"),
            delay_hours=int(raw.get("delay_hours", 0) or 0),
            title=(raw.get("title") or "")[:160],
            body=raw.get("body") or "",
            path=raw.get("path") or "/app/tutor",
            sms_text=raw.get("sms_text"))
        db.add(row)
        rows.append(row)
    db.flush()
    return rows


def create_campaign(db: Session, data: dict, actor: str = "system",
                    now: Optional[datetime] = None) -> Campaign:
    template_key = data.get("template_key") or "first_question"
    tpl = template(template_key)
    key = (data.get("key") or "").strip() or f"cmp-{uuid4().hex[:12]}"
    if db.query(Campaign.id).filter_by(key=key).first():
        raise ValueError("campaign key already exists")
    campaign = Campaign(
        key=key, template_key=template_key,
        title_fa=data.get("title_fa") or f"کمپین {tpl['label_fa']}",
        goal=data.get("goal") or tpl["goal"],
        exit_event=data.get("exit_event") or tpl["exit_event"],
        priority=int(data.get("priority", tpl.get("priority", 100))),
        status="draft", version=1, draft_version=1,
        holdout_percent=int(data.get("holdout_percent", 10)),
        rollout_percent=int(data.get("rollout_percent", 100)),
        window_start_hour=int(data.get("window_start_hour", 17)),
        window_end_hour=int(data.get("window_end_hour", 21)),
        start_at=_parse_dt(data.get("start_at")),
        end_at=_parse_dt(data.get("end_at")),
        deadline_hours=int(data["deadline_hours"]) if data.get("deadline_hours") else tpl.get("deadline_hours"),
        sms_enabled=bool(data.get("sms_enabled", any(s["channel"] == "sms" for s in tpl["steps"]))),
        created_by=actor)
    db.add(campaign)
    db.flush()
    steps = data.get("steps") if data.get("steps") is not None else template_steps(template_key)
    _write_steps(db, campaign, 1, steps)
    _audit(db, campaign.id, actor, "created", {"template_key": template_key})
    db.commit()
    return campaign


def duplicate_campaign(db: Session, campaign_id: str, actor: str = "system") -> Campaign:
    source = db.get(Campaign, campaign_id)
    if source is None:
        raise ValueError("campaign not found")
    key = f"{source.key[:60]}-copy-{uuid4().hex[:6]}"
    data = {
        "key": key,
        "template_key": source.template_key,
        "title_fa": (source.title_fa + " (کپی)")[:160],
        "goal": source.goal, "exit_event": source.exit_event,
        "priority": source.priority,
        "holdout_percent": source.holdout_percent,
        "rollout_percent": source.rollout_percent,
        "window_start_hour": source.window_start_hour,
        "window_end_hour": source.window_end_hour,
        "deadline_hours": source.deadline_hours,
        "sms_enabled": bool(source.sms_enabled),
        "steps": [
            {"step_index": s.step_index, "channel": s.channel,
             "delay_hours": s.delay_hours, "title": s.title, "body": s.body,
             "path": s.path, "sms_text": s.sms_text}
            for s in get_steps(db, source, source.draft_version)
        ],
    }
    return create_campaign(db, data, actor=actor)


def update_campaign(db: Session, campaign_id: str, data: dict,
                    actor: str = "system") -> Campaign:
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise ValueError("campaign not found")
    editable = DRAFT_FIELDS
    normalized = {field: _config_value(field, data[field])
                  for field in editable if field in data}
    draft_only = campaign.status not in ("draft", "simulated")
    if not draft_only:
        for field, value in normalized.items():
            setattr(campaign, field, value)
    else:
        # Published versions stay immutable: scalar edits wait in draft_config
        # and only become live when the next version is published.
        cfg = dict(campaign.draft_config or {})
        for field, value in normalized.items():
            cfg[field] = value.isoformat() if isinstance(value, datetime) else value
        campaign.draft_config = cfg
    if not draft_only:
        version = campaign.draft_version
    else:
        next_version = campaign.version + 1
        if campaign.draft_version < next_version:
            old_steps = get_steps(db, campaign, campaign.version)
            _write_steps(db, campaign, next_version, [
                {"step_index": s.step_index, "channel": s.channel,
                 "delay_hours": s.delay_hours, "title": s.title, "body": s.body,
                 "path": s.path, "sms_text": s.sms_text}
                for s in old_steps])
            campaign.draft_version = next_version
        version = campaign.draft_version
    if data.get("steps") is not None:
        _write_steps(db, campaign, version, data["steps"])
    _audit(db, campaign.id, actor, "updated",
           {"draft_version": campaign.draft_version,
            "live_untouched": draft_only})
    db.commit()
    return campaign


def simulate_campaign(db: Session, campaign_id: str,
                      now: Optional[datetime] = None) -> dict[str, Any]:
    """Pure read-only simulation: no delivery, no grant, no quota change."""
    now = _naive(now) or _now()
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise ValueError("campaign not found")
    steps = get_steps(db, campaign, campaign.draft_version)
    effective = _effective_campaign(campaign)
    errors = validate_campaign(db, effective, steps, now=now, include_audience=True)
    preview = preview_audience(
        db, campaign.template_key, key=campaign.key,
        holdout_percent=effective.holdout_percent or 0,
        rollout_percent=effective.rollout_percent or 100,
        deadline_hours=effective.deadline_hours, now=now)
    sample_user = User(id="sample-user-id", phone="+989120000000")
    rendered = []
    for step in sorted(steps, key=lambda s: s.step_index):
        if step.channel == "sms":
            text = sms.render_campaign_text(step.sms_text or "", sample_user.id)
            segments = max(1, -(-len(text) // 70))
            rendered.append({"step_index": step.step_index, "channel": "sms",
                             "text": text, "segments": segments,
                             "sample_variables_rendered": True})
        else:
            rendered.append({"step_index": step.step_index, "channel": "inbox_push",
                             "title": step.title, "body": step.body,
                             "path": step.path, "sample_variables_rendered": True})
    sms_count = preview["channels"]["sms"] * sum(
        1 for s in steps if s.channel == "sms")
    other_active = list(db.execute(
        select(Campaign).where(Campaign.id != campaign.id,
                               Campaign.template_key == campaign.template_key,
                               Campaign.status.in_(("active", "scheduled", "paused")))
    ).scalars())
    return {
        "campaign_id": campaign.id, "version": campaign.draft_version,
        "errors": errors, "audience": preview,
        "preview": rendered,
        "estimated_cost_rials": sms_count * int(settings.CAMPAIGN_SMS_COST_RIALS),
        "estimated_sms_messages": sms_count,
        "overlaps_with": [{"id": c.id, "title_fa": c.title_fa, "status": c.status}
                          for c in other_active],
        "warnings": ([] if preview["eligible_now"] else ["مخاطب واجد شرایطی وجود ندارد."]),
    }


def publish_campaign(db: Session, campaign_id: str, actor: str,
                     now: Optional[datetime] = None) -> dict[str, Any]:
    now = _naive(now) or _now()
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise ValueError("campaign not found")
    if not _can_write_actor(actor):
        raise PermissionError("write permission required")
    steps = get_steps(db, campaign, campaign.draft_version)
    effective = _effective_campaign(campaign)
    errors = validate_campaign(db, effective, steps, now=now, include_audience=True)
    if errors:
        return {"ok": False, "errors": errors}
    new_version = campaign.draft_version
    snapshot = _snapshot(effective, steps)
    preview = preview_audience(
        db, campaign.template_key, key=campaign.key,
        holdout_percent=effective.holdout_percent or 0,
        rollout_percent=effective.rollout_percent or 100,
        deadline_hours=effective.deadline_hours, now=now)
    snapshot["audience_at_publish"] = {
        "eligible_now": preview["eligible_now"],
        "treatment": preview["treatment"], "holdout": preview["holdout"],
        "excluded": preview["excluded"],
    }
    version_row = db.execute(
        select(CampaignVersion).where(CampaignVersion.campaign_id == campaign.id,
                                      CampaignVersion.version == new_version)
    ).scalars().first()
    if version_row is None:
        version_row = CampaignVersion(
            campaign_id=campaign.id, version=new_version, snapshot=snapshot,
            created_by=actor, published_at=now)
        db.add(version_row)
    elif version_row.published_at is None:
        # Only an unpublished draft version may be filled in; a published
        # version's snapshot is immutable.
        version_row.snapshot = snapshot
        version_row.published_at = now
    elif version_row.snapshot != snapshot:
        return {"ok": False, "errors": ["نسخهٔ منتشرشده قابل تغییر نیست."]}
    old_version = campaign.version
    # Promote the draft scalar config onto the live row only now.
    if campaign.draft_config:
        for field in DRAFT_FIELDS:
            if field in campaign.draft_config:
                raw = campaign.draft_config[field]
                setattr(campaign, field, _parse_dt(raw)
                        if field in ("start_at", "end_at") and isinstance(raw, str) else raw)
        campaign.draft_config = None
    campaign.version = new_version
    campaign.draft_version = new_version
    campaign.published_at = now
    if new_version > 1:
        # Never run old and new work at once, but do not lose a queued step
        # that still exists in the new version: move that row onto the new
        # step/version and keep it scheduled.
        new_steps_by_key = {(s.step_index, s.channel): s for s in steps}
        queued_old = list(db.query(CampaignDelivery).filter(
            CampaignDelivery.campaign_id == campaign.id,
            CampaignDelivery.status == "queued",
            CampaignDelivery.version != new_version,
        ).all())
        for row in queued_old:
            replacement = new_steps_by_key.get((row.step_index, row.channel))
            if replacement is None:
                row.status = "skipped"
                row.error = "version_replaced"
                continue
            row.version = new_version
            row.step_id = replacement.id
            row.idempotency_key = (
                f"cmp:{campaign.id}:{row.membership_id}:{row.step_index}:"
                f"{row.channel}:{new_version}")
            row.error = None
        db.query(CampaignMembership).filter(
            CampaignMembership.campaign_id == campaign.id,
            CampaignMembership.status == "active",
        ).update({CampaignMembership.version: new_version}, synchronize_session=False)
    if effective.start_at and _naive(effective.start_at) > now:
        campaign.status = "scheduled"
    else:
        campaign.status = "active"
    campaign.paused_reason = None
    _audit(db, campaign.id, actor, "published",
           {"from_version": old_version, "to_version": new_version,
            "eligible": preview["eligible_now"],
            "excluded": preview["excluded"],
            "excluded_count": sum(preview["excluded"].values())})
    db.commit()
    return {"ok": True, "version": new_version, "status": campaign.status}


def _can_write_actor(actor: str) -> bool:
    """The service layer accepts a role marker from the panel; tests pass
    'owner'/'admin'. Read-only actors are refused by the panel before here; this
    is a last guard for explicit read-only markers."""
    return actor not in ("viewer", "readonly", "read_only")


def activate_campaign(db: Session, campaign_id: str, actor: str,
                      now: Optional[datetime] = None) -> dict[str, Any]:
    now = _naive(now) or _now()
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise ValueError("campaign not found")
    if not _can_write_actor(actor):
        raise PermissionError("write permission required")
    if campaign.status in ("draft", "simulated") or campaign.draft_version > campaign.version:
        result = publish_campaign(db, campaign_id, actor, now=now)
        if not result.get("ok"):
            return result
        campaign = db.get(Campaign, campaign_id)
    if campaign.status == "ended":
        return {"ok": False, "errors": ["کمپین پایان یافته است."]}
    if campaign.start_at and _naive(campaign.start_at) > now:
        campaign.status = "scheduled"
    else:
        campaign.status = "active"
    _audit(db, campaign.id, actor, "activated", {"version": campaign.version})
    db.commit()
    return {"ok": True, "status": campaign.status, "version": campaign.version}


def pause_campaign(db: Session, campaign_id: str, actor: str,
                   reason: str = "توقف دستی", now: Optional[datetime] = None) -> dict:
    now = _naive(now) or _now()
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise ValueError("campaign not found")
    campaign.status = "paused"
    campaign.paused_reason = reason
    campaign.paused_at = now
    cancelled = db.query(CampaignDelivery).filter(
        CampaignDelivery.campaign_id == campaign.id,
        CampaignDelivery.status.in_(("queued", "sending")),
    ).update({CampaignDelivery.status: "skipped",
              CampaignDelivery.error: "campaign_paused"}, synchronize_session=False)
    active_members = db.query(CampaignMembership).filter(
        CampaignMembership.campaign_id == campaign.id,
        CampaignMembership.status == "active").count()
    _audit(db, campaign.id, actor, "paused",
           {"reason": reason, "queued_cancelled": int(cancelled or 0),
            "active_members": int(active_members)})
    db.commit()
    return {"ok": True, "status": "paused", "reason": reason}


def resume_campaign(db: Session, campaign_id: str, actor: str,
                    now: Optional[datetime] = None) -> dict:
    now = _naive(now) or _now()
    campaign = db.get(Campaign, campaign_id)
    if campaign is None or campaign.status != "paused":
        return {"ok": False, "errors": ["کمپین در حالت توقف نیست."]}
    # Reset only deliveries cancelled by the pause itself, and only for still
    # active members; already-exited or superseded ones stay cancelled.
    rows = list(db.execute(
        select(CampaignDelivery).where(
            CampaignDelivery.campaign_id == campaign.id,
            CampaignDelivery.status == "skipped",
            CampaignDelivery.error == "campaign_paused")
    ).scalars())
    for row in rows:
        membership = db.get(CampaignMembership, row.membership_id)
        if membership is not None and membership.status == "active":
            row.status = "queued"
            row.error = None
            row.scheduled_for = now
        else:
            row.error = "membership_inactive"
    campaign.status = ("scheduled" if campaign.start_at and _naive(campaign.start_at) > now
                       else "active")
    campaign.paused_reason = None
    _audit(db, campaign.id, actor, "resumed", {"version": campaign.version})
    db.commit()
    return {"ok": True, "status": campaign.status}


def pause_all_campaigns(db: Session, actor: str, reason: str = "توقف سراسری",
                        now: Optional[datetime] = None) -> int:
    now = _naive(now) or _now()
    # Global emergency stop covers the legacy win-back flows too.
    try:
        from backend.app.models.marketing import MarketingFlow
        for flow in db.execute(select(MarketingFlow)).scalars():
            if flow.mode != "off":
                flow.mode = "off"
                flow.live_since = None
                flow.paused_reason = reason
    except Exception:  # noqa: BLE001 - legacy table may be absent in old DBs
        log.exception("campaigns: could not pause legacy flows")
    rows = list(db.execute(
        select(Campaign).where(Campaign.status.in_(("active", "scheduled")))
    ).scalars())
    for campaign in rows:
        campaign.status = "paused"
        campaign.paused_reason = reason
        campaign.paused_at = now
        db.query(CampaignDelivery).filter(
            CampaignDelivery.campaign_id == campaign.id,
            CampaignDelivery.status.in_(("queued", "sending")),
        ).update({CampaignDelivery.status: "skipped",
                  CampaignDelivery.error: "campaign_paused"}, synchronize_session=False)
        _audit(db, campaign.id, actor, "paused", {"reason": reason})
    db.commit()
    return len(rows)


# ---- global frequency cap --------------------------------------------------

def _cap_state(db: Session, user_id: str, now: datetime,
               exclude_membership_id: Optional[str] = None) -> tuple[bool, Optional[datetime]]:
    window_start = now - timedelta(days=int(settings.CAMPAIGN_FREQ_WINDOW_DAYS))
    spacing_start = now - timedelta(hours=int(settings.CAMPAIGN_FREQ_SPACING_HOURS))
    rows = list(db.execute(
        select(CampaignDelivery).where(
            CampaignDelivery.user_id == user_id,
            CampaignDelivery.status.in_(("queued", "sending", "sent")),
            CampaignDelivery.created_at >= window_start)
    ).scalars())
    attempts = []
    for row in rows:
        if exclude_membership_id and row.membership_id == exclude_membership_id:
            continue
        moment = row.sent_at or row.created_at
        if moment is not None and moment >= window_start:
            attempts.append(moment)
    try:
        from sqlalchemy import inspect as sa_inspect
        from backend.app.models.marketing import MarketingSend
        if db.get_bind().dialect.has_table(db.connection(), "marketing_sends"):
            legacy_rows = list(db.execute(
                select(MarketingSend).where(
                    MarketingSend.user_id == user_id,
                    MarketingSend.status.in_(("queued", "sending", "sent")),
                    MarketingSend.created_at >= window_start)
            ).scalars())
            for row in legacy_rows:
                moment = _naive(row.sent_at) or _naive(row.created_at)
                if moment is not None and moment >= window_start:
                    attempts.append(moment)
    except Exception:  # noqa: BLE001 - legacy tables may be absent in old DBs
        log.exception("campaigns: could not read legacy frequency history")
    max_attempts = int(settings.CAMPAIGN_FREQ_MAX)
    spacing = timedelta(hours=int(settings.CAMPAIGN_FREQ_SPACING_HOURS))
    window = timedelta(days=int(settings.CAMPAIGN_FREQ_WINDOW_DAYS))
    attempts = sorted(attempts)
    next_at: Optional[datetime] = None
    if len(attempts) >= max_attempts:
        # The oldest excess attempt must age out of the window.
        next_at = attempts[len(attempts) - max_attempts] + window
    recent = [m for m in attempts if m >= spacing_start]
    if recent:
        spacing_next = max(recent) + spacing
        next_at = spacing_next if next_at is None else max(next_at, spacing_next)
    allowed = len(attempts) < max_attempts and not recent
    return allowed, (None if allowed else max(next_at or now, now + timedelta(seconds=1)))


def _cap_allows(db: Session, user_id: str, now: datetime,
                exclude_membership_id: Optional[str] = None) -> bool:
    return _cap_state(db, user_id, now, exclude_membership_id)[0]


def _schedule_for(user_id: str, campaign: Campaign, now: datetime,
                  not_before: datetime) -> datetime:
    base = max(_naive(now), _naive(not_before)).replace(tzinfo=timezone.utc)
    tz = _tz()
    local = base.astimezone(tz)
    start_h = int(campaign.window_start_hour or 17)
    end_h = int(campaign.window_end_hour or 21)
    day = local.date()
    win_start = datetime.combine(day, time(start_h, 0), tzinfo=tz)
    win_end = datetime.combine(day, time(end_h, 0), tzinfo=tz)
    if local < win_start:
        candidate = win_start
    elif local >= win_end:
        next_day = day + timedelta(days=1)
        candidate = datetime.combine(next_day, time(start_h, 0), tzinfo=tz)
    else:
        candidate = local
    # Spread inside the window per user/day; never before `base`.
    span = max(1, int((win_end - win_start).total_seconds()))
    spread = candidate + timedelta(seconds=_bucket(user_id, str(candidate.date()), "campaign_delay") * 5)
    if spread > win_end - timedelta(minutes=1):
        spread = win_end - timedelta(minutes=1)
    if spread < base:
        next_day = candidate.date() + timedelta(days=1)
        spread = datetime.combine(next_day, time(start_h, 0), tzinfo=tz)
        spread += timedelta(seconds=_bucket(user_id, str(next_day), "campaign_delay") * 5)
    return _naive(spread.astimezone(timezone.utc))


def _enqueue(queue, delay: timedelta, delivery_id: str, summary: dict) -> None:
    if queue is None:
        summary["enqueue_errors"] += 1
        return
    try:
        queue.enqueue_in(max(timedelta(0), delay), CAMPAIGN_WORKER_PATH,
                         delivery_id, job_timeout=60,
                         job_id=f"cmp-{delivery_id}")
    except Exception:  # noqa: BLE001
        log.exception("campaigns: enqueue failed for %s", delivery_id)
        summary["enqueue_errors"] += 1


def _record_goal(db: Session, campaign: Campaign, membership: CampaignMembership,
                 goal_event: str, now: datetime) -> None:
    membership.status = "completed"
    membership.exit_reason = "goal"
    membership.exit_event = goal_event
    membership.exited_at = now
    existing = db.execute(select(CampaignEvent).where(
        CampaignEvent.membership_id == membership.id,
        CampaignEvent.event_name == "goal_achieved")).scalars().first()
    if existing is None:
        db.add(CampaignEvent(campaign_id=campaign.id, membership_id=membership.id,
                             user_id=membership.user_id, event_name="goal_achieved",
                             occurred_at=now, meta={"exit_event": goal_event}))


def _requeue_overdue(db: Session, now: datetime, queue, summary: dict) -> None:
    """Re-enqueue queued deliveries whose timer was lost and recover stale
    inbox+push claims (a crashed worker committed nothing but the claim)."""
    stale_cut = now - timedelta(minutes=15)
    stale = list(db.execute(
        select(CampaignDelivery).where(
            CampaignDelivery.channel == "inbox_push",
            CampaignDelivery.status == "sending",
            CampaignDelivery.notification_id.is_(None),
            CampaignDelivery.updated_at <= stale_cut)
    ).scalars())
    for row in stale:
        row.status = "queued"
        row.error = "recovered_stale_claim"
        row.updated_at = now
    overdue = list(db.execute(
        select(CampaignDelivery).where(
            CampaignDelivery.status == "queued",
            CampaignDelivery.scheduled_for.isnot(None),
            CampaignDelivery.scheduled_for <= now)
    ).scalars())
    for row in overdue:
        campaign = db.get(Campaign, row.campaign_id)
        if campaign is None or campaign.status not in ("active", "scheduled"):
            continue
        _enqueue(queue, timedelta(0), row.id, summary)
    if stale or overdue:
        summary["requeued"] = len(overdue) + len(stale)


def tick(db: Session, now: Optional[datetime] = None, queue=None) -> dict[str, Any]:
    now = _naive(now) or _now()
    summary: dict[str, Any] = {"campaigns": {}, "scheduled": 0, "goals": 0,
                               "exits": 0, "skipped_cap": 0, "enqueue_errors": 0,
                               "requeued": 0}
    _requeue_overdue(db, now, queue, summary)
    campaigns = list(db.execute(
        select(Campaign).where(Campaign.status.in_(("active", "scheduled")))
        .order_by(Campaign.priority, Campaign.key)
    ).scalars())
    for campaign in campaigns:
        if campaign.start_at and _naive(campaign.start_at) > now:
            continue
        if campaign.end_at and _naive(campaign.end_at) <= now:
            campaign.status = "ended"
            continue
        if campaign.status == "scheduled":
            campaign.status = "active"
        steps = get_steps(db, campaign, campaign.version)
        if not steps:
            continue
        step_by_index = {s.step_index: s for s in steps}
        c_summary = {"eligible": 0, "scheduled": 0, "goals": 0, "exits": 0,
                     "no_consent": 0}
        users = list(db.execute(select(User).order_by(User.id)).scalars())
        for user in users:
            membership = db.execute(select(CampaignMembership).where(
                CampaignMembership.campaign_id == campaign.id,
                CampaignMembership.user_id == user.id)).scalars().first()
            if membership is None:
                entry = evaluate_entry(db, campaign.template_key, user, now,
                                       deadline_hours=campaign.deadline_hours)
                if not entry["eligible"]:
                    continue
                if _bucket(campaign.key, user.id, "rollout") >= (campaign.rollout_percent or 100):
                    continue
                cohort = ("holdout"
                          if _bucket(campaign.key, user.id, "holdout") < (campaign.holdout_percent or 0)
                          else "treatment")
                membership = CampaignMembership(
                    campaign_id=campaign.id, user_id=user.id,
                    version=campaign.version, cohort=cohort,
                    anchor_at=entry["anchor_at"],
                    entry_reason=entry.get("reason"),
                    entered_at=now, status="active")
                db.add(membership)
                try:
                    with db.begin_nested():
                        db.flush()
                except IntegrityError:
                    continue
                c_summary["eligible"] += 1
            state = evaluate_member_state(db, campaign, membership, now)
            if state["state"] == "goal":
                _record_goal(db, campaign, membership, state.get("goal_event", "goal"), now)
                c_summary["goals"] += 1
                summary["goals"] += 1
                continue
            if state["state"] in ("exit", "skip"):
                if membership.status == "active":
                    membership.status = "exited" if state["reason"] != "deadline" else "expired"
                    membership.exit_reason = state["reason"]
                    membership.exited_at = now
                c_summary["exits"] += 1
                summary["exits"] += 1
                continue
            if membership.cohort == "holdout" or membership.status != "active":
                continue
            for step in sorted(steps, key=lambda s: s.step_index):
                exists = db.execute(select(CampaignDelivery.id).where(
                    CampaignDelivery.membership_id == membership.id,
                    CampaignDelivery.step_index == step.step_index,
                    CampaignDelivery.channel == step.channel)).first()
                if exists:
                    continue
                if step.step_index > 1:
                    prev = db.execute(select(CampaignDelivery).where(
                        CampaignDelivery.membership_id == membership.id,
                        CampaignDelivery.step_index == step.step_index - 1)).scalars().first()
                    if prev is None or prev.status != "sent" or prev.sent_at is None:
                        continue
                if step.channel == "inbox_push":
                    due_at = _naive(membership.anchor_at) + timedelta(hours=step.delay_hours)
                else:
                    prev = db.execute(select(CampaignDelivery).where(
                        CampaignDelivery.membership_id == membership.id,
                        CampaignDelivery.step_index == step.step_index - 1)).scalars().first()
                    if prev is None or prev.status != "sent" or prev.sent_at is None:
                        continue
                    due_at = _naive(prev.sent_at) + timedelta(hours=step.delay_hours)
                if now < due_at:
                    continue
                if not _cap_allows(db, user.id, now):
                    summary["skipped_cap"] += 1
                    continue
                if step.channel == "sms":
                    if not _sms_consent_ok(db, user.id):
                        delivery = CampaignDelivery(
                            campaign_id=campaign.id, membership_id=membership.id,
                            user_id=user.id, version=campaign.version,
                            step_id=step.id, step_index=step.step_index,
                            channel="sms",
                            idempotency_key=f"cmp:{campaign.id}:{membership.id}:{step.step_index}:sms:{now.timestamp()}",
                            status="skipped", error="no_consent",
                            created_at=now)
                        db.add(delivery)
                        c_summary["no_consent"] += 1
                        continue
                    if not sms.sms_available():
                        delivery = CampaignDelivery(
                            campaign_id=campaign.id, membership_id=membership.id,
                            user_id=user.id, version=campaign.version,
                            step_id=step.id, step_index=step.step_index,
                            channel="sms",
                            idempotency_key=f"cmp:{campaign.id}:{membership.id}:{step.step_index}:sms:{now.timestamp()}",
                            status="skipped", error="provider_unavailable",
                            created_at=now)
                        db.add(delivery)
                        continue
                scheduled = _schedule_for(user.id, campaign, now, due_at)
                idem = f"cmp:{campaign.id}:{membership.id}:{step.step_index}:{step.channel}:{campaign.version}"
                delivery = CampaignDelivery(
                    campaign_id=campaign.id, membership_id=membership.id,
                    user_id=user.id, version=campaign.version,
                    step_id=step.id, step_index=step.step_index,
                    channel=step.channel, idempotency_key=idem,
                    status="queued", scheduled_for=scheduled, created_at=now)
                db.add(delivery)
                try:
                    with db.begin_nested():
                        db.flush()
                except IntegrityError:
                    continue
                c_summary["scheduled"] += 1
                summary["scheduled"] += 1
                _enqueue(queue, scheduled - now, delivery.id, summary)
        summary["campaigns"][campaign.id] = c_summary
    db.commit()
    reconcile_sms_deliveries(db, now=now)
    return summary


# ---- delivery & reconciliation ---------------------------------------------

def _skip_delivery(db: Session, delivery: CampaignDelivery, reason: str,
                   now: Optional[datetime] = None) -> None:
    delivery.status = "skipped"
    delivery.error = reason
    delivery.updated_at = _naive(now) or _now()
    db.commit()
    log.info("campaigns: delivery %s skipped (%s)", delivery.id, reason)


def deliver_delivery(db: Session, delivery_id: str,
                     now: Optional[datetime] = None) -> None:
    now = _naive(now) or _now()
    claimed = db.query(CampaignDelivery).filter(
        CampaignDelivery.id == delivery_id,
        CampaignDelivery.status == "queued",
    ).update({CampaignDelivery.status: "sending",
              CampaignDelivery.updated_at: now}, synchronize_session=False)
    db.commit()
    if not claimed:
        return
    delivery = db.get(CampaignDelivery, delivery_id)
    campaign = db.get(Campaign, delivery.campaign_id)
    step = db.get(CampaignStep, delivery.step_id)
    membership = db.get(CampaignMembership, delivery.membership_id)
    user = db.get(User, delivery.user_id)
    if campaign is None or step is None or membership is None or user is None:
        return _skip_delivery(db, delivery, "missing_entities", now)
    if campaign.status != "active":
        return _skip_delivery(db, delivery, "campaign_not_active", now)
    if delivery.version != campaign.version or membership.version != campaign.version:
        # Delivery belongs to a replaced version; never run old and new at once.
        if delivery.version != campaign.version:
            return _skip_delivery(db, delivery, "version_replaced", now)
    if membership.cohort != "treatment" or membership.status != "active":
        return _skip_delivery(db, delivery, "membership_inactive", now)
    state = evaluate_member_state(db, campaign, membership, now)
    if state["state"] == "goal":
        _record_goal(db, campaign, membership, state.get("goal_event", "goal"), now)
        db.commit()
        return _skip_delivery(db, delivery, "goal_already_reached", now)
    if state["state"] in ("exit", "skip"):
        membership.status = "exited" if state["reason"] != "deadline" else "expired"
        membership.exit_reason = state["reason"]
        membership.exited_at = now
        db.commit()
        return _skip_delivery(db, delivery, state["reason"], now)
    allowed, next_allowed = _cap_state(db, user.id, now,
                                       exclude_membership_id=membership.id)
    if not allowed:
        # The learner hit the shared cap after this job was queued: never send;
        # return it to the queue at the first allowed instant for a later tick.
        delivery.status = "queued"
        delivery.scheduled_for = next_allowed or now + timedelta(hours=1)
        delivery.error = "frequency_cap"
        delivery.updated_at = now
        db.commit()
        return
    if step.channel == "sms":
        if not _sms_consent_ok(db, user.id):
            return _skip_delivery(db, delivery, "no_consent", now)
        provider = sms.get_sms_provider()
        if provider is None:
            return _skip_delivery(db, delivery, "provider_unavailable", now)
        text = sms.render_campaign_text(step.sms_text or "", user.id)
        delivery.provider_name = (settings.CAMPAIGN_SMS_PROVIDER or "unknown").strip().lower()
        try:
            result = provider.send(user.phone, text, delivery.idempotency_key)
        except Exception as exc:  # noqa: BLE001 - timeout/connection: reconcile later
            log.warning("campaigns: sms send uncertain for %s: %s", delivery.id, exc)
            delivery.error = "timeout"
            delivery.updated_at = now
            db.commit()
            return
        if result.status == "sent":
            delivery.status = "sent"
            delivery.sent_at = now
            delivery.provider_message_id = result.provider_message_id
            delivery.error = None
        elif result.status == "timeout":
            # Keep `sending` + timeout marker; reconcile before any retry.
            delivery.error = "timeout"
        else:
            delivery.status = "failed"
            delivery.error = result.error or "provider_failed"
        delivery.updated_at = now
        db.commit()
        return
    # inbox+push: the inbox row is the primary proof; push is best-effort/separate.
    note = Notification(user_id=user.id, type="campaign", title=step.title,
                        payload={"body": step.body, "path": step.path,
                                 "campaign_id": campaign.id,
                                 "delivery_id": delivery.id,
                                 "version": delivery.version})
    db.add(note)
    db.flush()
    delivery.notification_id = note.id
    delivery.status = "sent"
    delivery.sent_at = now
    delivery.updated_at = now
    db.commit()
    # Push result is stored separately from inbox delivery and never gates it.
    try:
        from backend.app.services.push.push_service import PushService
        separator = "&" if "?" in step.path else "?"
        pushed_path = f"{step.path}{separator}cmp={delivery.id}"
        sent, failed = PushService(db).send_to_user(
            user.id, title=step.title, body=step.body, path=pushed_path)
        delivery.push_status = ("sent" if sent > 0 else ("failed" if failed > 0 else "no_device"))
        delivery.push_error = None
    except Exception as exc:  # noqa: BLE001
        delivery.push_status = "failed"
        delivery.push_error = str(exc)[:300]
    db.commit()


def reconcile_sms_deliveries(db: Session, *, now: Optional[datetime] = None,
                             stale_minutes: int = 15) -> dict[str, int]:
    """Before any retry, ask the provider what happened to uncertain sends.
    Unknown is NEVER counted as delivered and never triggers a second send."""
    now = _naive(now) or _now()
    provider = sms.get_sms_provider()
    summary = {"checked": 0, "sent": 0, "failed": 0}
    if provider is None:
        return summary
    cutoff = now - timedelta(minutes=stale_minutes)
    rows = list(db.execute(
        select(CampaignDelivery).where(
            CampaignDelivery.channel == "sms",
            CampaignDelivery.status == "sending",
            CampaignDelivery.updated_at <= cutoff)
    ).scalars())
    for row in rows:
        summary["checked"] += 1
        try:
            status = provider.status(row.idempotency_key)
        except Exception:  # noqa: BLE001 - leave unknown/sending
            continue
        if status == "sent":
            row.status = "sent"
            row.sent_at = row.sent_at or now
            row.provider_message_id = row.provider_message_id or row.idempotency_key
            row.error = None
            summary["sent"] += 1
        elif status in ("not_found", "failed"):
            row.status = "failed"
            row.error = "provider_not_found" if status == "not_found" else "provider_failed"
            summary["failed"] += 1
        # Anything else stays `sending` (unknown) — not delivered, not retried.
    db.commit()
    return summary


def record_click(db: Session, user_id: str, delivery_id: str,
                 now: Optional[datetime] = None) -> bool:
    delivery = db.get(CampaignDelivery, delivery_id)
    if delivery is None or delivery.user_id != user_id:
        return False
    try:
        with db.begin_nested():
            db.add(CampaignEvent(campaign_id=delivery.campaign_id,
                                 delivery_id=delivery.id, user_id=user_id,
                                 event_name="clicked",
                                 occurred_at=_naive(now) or _now()))
            db.flush()
    except IntegrityError:
        return True
    db.commit()
    return True
