#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A2 · turning the A1 funnel into hypotheses and next experiments.

For every non-empty group the report keeps *observable behaviour* apart from
its *interpretation* (an empty session is evidence of "no question asked", not
by itself evidence of confusion). The largest drop names the first experiment,
weighted by affected users, confidence in the cause and execution cost.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from backend.app.models.analytics import (
    FEEDBACK_REASONS, ActivationFeedback)
from backend.app.services.analytics.events import pseudonym

# Rank used to pick the first change: lower cost = easier to execute.
_EXECUTION_COST = {
    "no_session": "کم (پیام هدیه و دکمهٔ ورود به همدرس)",
    "session_no_question": "کم (نمونهٔ پیشنهادی قابل ویرایش در جلسهٔ خالی)",
    "question_no_answer": "متوسط (رفع خطا و نمایش وضعیت اعتبار)",
    "answered_no_continuation": "کم (خوانایی پاسخ و دکمهٔ ادامه)",
    "continued": "—",
    "unknown": "متوسط (تکمیل ثبت رویداد)",
}

_CONFIDENCE = {
    "no_session": "متوسط",
    "session_no_question": "متوسط",
    "question_no_answer": "بالا",
    "answered_no_continuation": "بالا",
    "continued": "بالا",
    "unknown": "پایین",
}

_TEMPLATES = {
    "no_session": {
        "observed": "کاربر ثبت‌نام کرده اما هیچ جلسه‌ای نساخته است.",
        "interpretation": "ورودی همدرس یا انتخاب درس دیده نشده یا پروفایل ناتمام مانع بوده است.",
        "hypothesis": "اگر ورودی روشن‌تر شود، اولین سؤال بیشتر خواهد شد.",
        "change": "پیام هدیهٔ ۳۰ بامبو و دکمهٔ «اولین سؤالم رو بپرسم» به انتخاب درس.",
        "reject": "اگر در گروه آزمایش نرخ رسیدن به اولین سؤال نسبت به شاهد افزایش معنادار نداشت، این فرضیه رد است.",
        "experiment": "B2 · معرفی هدیه و هدایت به سؤال اول",
    },
    "session_no_question": {
        "observed": "کاربر جلسه ساخته اما هیچ پیام درسی نفرستاده است.",
        "interpretation": "قدم بعدی، باکس ارسال، هزینهٔ پیام یا خطای آپلود روشن نبوده است؛ جلسهٔ خالی به‌تنهایی دلیل سردرگمی نیست.",
        "hypothesis": "با نمونهٔ پیشنهادی مرتبط با همان درس، ارسال اولین سؤال بیشتر می‌شود.",
        "change": "نمایش نمونهٔ قابل ویرایش مربوط به همان درس در جلسهٔ خالی.",
        "reject": "اگر نرخ ارسال اولین سؤال در جلسه‌های خالی آزمایشی افزایش نیافت، فرضیه رد است.",
        "experiment": "نمونهٔ درس در جلسهٔ خالی + نمایش هزینه قبل از ارسال",
    },
    "question_no_answer": {
        "observed": "کاربر سؤال درسی فرستاده اما پاسخ واقعی همدرس را نگرفته است.",
        "interpretation": "خطای سرویس، قطع ارتباط، مشکل اعتبار یا زمان پاسخ طولانی است.",
        "hypothesis": "رفع خطا و نمایش وضعیت کسر اعتبار، این افت را کم می‌کند.",
        "change": "حالت خطای قابل ادامه/تلاش دوباره و نمایش روشن وضعیت اعتبار؛ این کاربر پیام «اولین سؤال» نگیرد.",
        "reject": "اگر پس از رفع خطا نرخ دریافت پاسخ واقعی به سطح گروه پایدار نرسید، علت دیگری بررسی شود.",
        "experiment": "پایش خطای ارسال و زمان پاسخ + تلاش دوباره",
    },
    "answered_no_continuation": {
        "observed": "کاربر یک پاسخ واقعی گرفته اما پیام درسی بعدی در همان جلسه نداده است.",
        "interpretation": "حل کامل سؤال با یک پاسخ، سخت‌خوانی متن، کیفیت جواب یا هزینهٔ ادامه.",
        "hypothesis": "خواناتر کردن پاسخ و پیشنهاد «یه مثال دیگه بزن / ساده‌تر بگو» ادامه را بیشتر می‌کند.",
        "change": "اصلاح خوانایی پاسخ (U1) و دکمه‌های ادامه در کنار «جوابم رو گرفتم».",
        "reject": "اگر نرخ ادامهٔ معتبر در گروه آزمایش نسبت به شاهد بالا نرفت یا کیفیت/رضایت افت کرد، فرضیه رد است.",
        "experiment": "U1 · خوانایی پاسخ + پیشنهاد ادامه",
    },
    "continued": {
        "observed": "کاربر در همان جلسه گفت‌وگو را ادامه داده است.",
        "interpretation": "نوع سؤال یا رفتارهایی همراه ادامه بوده‌اند؛ این گروه مسیر موفق است.",
        "hypothesis": "الگوهای این گروه برای طراحی پیام‌ها و نمونه‌ها قابل استفاده‌اند.",
        "change": "ثبت نوع سؤال و رفتارهای همراه برای مقایسه با گروه‌های دیگر.",
        "reject": "—",
        "experiment": "مقایسهٔ بی‌نام نمونه‌های این گروه با گروه پاسخ‌بدون‌ادامه",
    },
    "unknown": {
        "observed": "پیام یا جلسه وجود دارد اما ترتیب یا نوع آن قابل تشخیص نیست.",
        "interpretation": "فقدان رویداد نوع‌دار یا دادهٔ ناقص/حذف‌شده.",
        "hypothesis": "تکمیل ثبت رویداد، سهم نامعلوم را به سهم قابل سنجش تبدیل می‌کند.",
        "change": "ثبت رویدادهای گمشده و افزایش پوشش رویداد.",
        "reject": "اگر سهم نامعلوم پس از تکمیل ثبت بالای ۵٪ ماند، علت دادهٔ قدیمی/حذف‌شده گزارش شود.",
        "experiment": "پایش پوشش رویداد در گزارش هفتگی",
    },
}


def record_feedback(db: Session, user_id: str, reason: str, *,
                    free_text: Optional[str] = None,
                    session_id: Optional[str] = None,
                    message_id: Optional[str] = None) -> Optional[ActivationFeedback]:
    """Store the optional post-first-answer answer (one per learner)."""
    if reason not in FEEDBACK_REASONS:
        raise ValueError(f"unknown feedback reason: {reason!r}")
    user_key = pseudonym(user_id)
    existing = db.query(ActivationFeedback).filter_by(user_key=user_key).one_or_none()
    if existing is not None:
        return None
    row = ActivationFeedback(
        user_key=user_key, reason=reason,
        free_text=(free_text or "").strip()[:1000] or None,
        session_id=session_id, message_id=message_id)
    db.add(row)
    db.commit()
    return row


def feedback_summary(db: Session, *, since: Optional[datetime] = None,
                     asked_count: Optional[int] = None) -> dict[str, Any]:
    """Aggregate counts (never free text, never identities)."""
    q = db.query(ActivationFeedback)
    if since is not None:
        q = q.filter(ActivationFeedback.created_at >= since)
    rows = q.all()
    counts = {reason: 0 for reason in FEEDBACK_REASONS}
    for row in rows:
        if row.reason in counts:
            counts[row.reason] += 1
    out: dict[str, Any] = {
        "responses": len(rows),
        "counts": counts,
        "free_text_responses": sum(1 for row in rows if row.free_text),
    }
    if asked_count is not None:
        out["asked_count"] = asked_count
        out["response_rate_pct"] = (round(len(rows) / asked_count * 100, 2)
                                    if asked_count else 0.0)
    return out


def build_cause_report(activation_report: dict[str, Any], *,
                       feedback: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """A2 rows: for every group, behaviour vs interpretation + hypothesis."""
    overall = activation_report["overall"]
    denominator = overall["denominator"] or 0
    funnel = overall.get("funnel") or []
    largest = None
    for row in funnel[1:]:
        if row.get("drop_from_prev_pp") is None:
            continue
        if largest is None or row["drop_from_prev_pp"] > largest["drop_from_prev_pp"]:
            largest = row
    group_for_drop = {
        "question_sent": "session_no_question",
        "real_answer": "question_no_answer",
        "continuation": "answered_no_continuation",
    }
    largest_group = group_for_drop.get(largest["step"]) if largest else None

    rows = []
    for name, group in overall["groups"].items():
        count = group["count"]
        template = _TEMPLATES[name]
        rows.append({
            "group": name,
            "group_fa": group["definition_fa"],
            "affected_users": count,
            "share_of_total_pct": round(count / denominator * 100, 2) if denominator else 0.0,
            "observed_behavior_fa": template["observed"],
            "interpretation_fa": template["interpretation"],
            "hypothesis_fa": template["hypothesis"],
            "evidence_for": [f"{count} کاربر در این گروه ثبت شده‌اند."]
                            + ([f"بیشترین افت قیف: {largest['step']}"] if largest else []),
            "evidence_against": [
                "رفتار مشاهده‌شده به‌تنهایی علت را اثبات نمی‌کند؛ نیاز به نمونهٔ بی‌نام و آزمایش دارد."
            ] if name in ("no_session", "session_no_question") else [],
            "proposed_change_fa": template["change"],
            "rejection_criterion_fa": template["reject"],
            "next_experiment_fa": template["experiment"],
            "confidence_fa": _CONFIDENCE[name],
            "execution_cost_fa": _EXECUTION_COST[name],
        })

    selected = None
    if largest_group:
        selected = next((row for row in rows if row["group"] == largest_group), None)
    elif rows:
        selected = max(rows, key=lambda r: r["affected_users"] if r["group"] != "unknown" else 0)

    return {
        "meta_fa": (
            "تحلیل علت ریزش بر اساس گزارش A1؛ هر فرضیه با شاهد، اقدام پیشنهادی و "
            "معیار رد ثبت شده است. متن کامل پرسش‌ها و شماره‌ها در این گزارش نیست."
        ),
        "largest_drop": largest,
        "largest_drop_group": largest_group,
        "hypotheses": rows,
        "selected_first_change": selected,
        "feedback_sample": feedback,
        "ablation_note_fa": (
            "بهبود خوانایی (U1) و هدیهٔ ورود (B1/B2) با نسخه و تاریخ جدا از "
            "کمپین‌ها گزارش می‌شوند تا اثرشان مخلوط نشود."
        ),
    }
