#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A1 · the read-only activation funnel report.

Definition (docs/plans/activation-retention/README.md, A1):

    The main index is the number of unique users who, within 168 hours of
    signup, have — in one session and in real order —
    «student subject question -> real Pandrabot answer -> next student school
    message», divided by every real signup in the same cohort that has had the
    full 168-hour opportunity.

Details that matter and are enforced here:

* start inclusive, end exclusive; each user's own 168h window is anchored at
  their signup; a message exactly at signup+168h is outside the window;
* admins and documented test accounts are excluded; incomplete profiles and
  users who never wrote are NOT excluded from the denominator;
* no session / empty session / question without answer / answer without
  continuation / continued / unknown are non-overlapping and sum to the
  denominator; a user is counted once at their highest stage in ONE session
  (a message in session B is never glued onto an answer from session A);
* duplicate messages, retries after an error, image-reading corrections and
  automatic/acknowledgement messages do not count as a school question or a
  continuation; text, image and voice messages (and answers to exercises) do;
* a saved answer without a display witness is not called "seen" — the index
  uses the server's real-answer status, and display sighting lives in separate
  analytics events;
* the report is read-only: it issues SELECTs only and never commits.

This module is deliberately separate from `winback_service.report` (the older
learning-activity return report): the main index here is the signup-window
continuation index and must not be confused with that return rate.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models.analytics import AnalyticsEvent
from backend.app.models.auth import User
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.models.tutor_attachment import TutorAttachment
from backend.app.models.tutor_voice import TutorVoice
from backend.app.services.analytics.events import pseudonym

OPPORTUNITY_HOURS = 168
OPPORTUNITY = timedelta(hours=OPPORTUNITY_HOURS)
REPORT_NAME = "activation_funnel_v1"

GROUPS = (
    "no_session",
    "session_no_question",
    "question_no_answer",
    "answered_no_continuation",
    "continued",
    "unknown",
)

GROUP_DEFINITIONS_FA = {
    "no_session": "هیچ جلسه‌ای ندارد",
    "session_no_question": "جلسه ساخته، سؤال درسی نداده",
    "question_no_answer": "سؤال داده، پاسخ واقعی نگرفته",
    "answered_no_continuation": "پاسخ واقعی گرفته، ادامه نداده",
    "continued": "گفت‌وگو را در همان جلسه ادامه داده",
    "unknown": "مسیر قابل تشخیص نیست (دادهٔ ناقص یا زمان نامعتبر)",
}

# Grounding statuses where the tutor delivered no real educational answer.
NON_REAL_GROUNDING = frozenset({
    "insufficient", "quiz_unavailable", "off_subject", "unrelated", "clarify",
})

# Pure greetings / acknowledgements / satisfaction taps: never a school
# question and never a valid continuation. Answers like «بله» or «2» are NOT
# here on purpose — an answer to an exercise is a valid school message.
NON_SUBJECT_TEXTS = frozenset({
    "سلام", "سلام علیکم", "سلام خوبی", "خوبی", "خوبم", "ممنون", "ممنونم",
    "مرسی", "تشکر", "متشکرم", "باشه", "باشه ممنون", "باشه مرسی",
    "فهمیدم", "متوجه شدم", "اوکی", "ok", "thanks", "thank you",
    "جوابم رو گرفتم", "جوابمو گرفتم", "جوابم را گرفتم", "جوابمو گرفتم ممنون",
    "دریافت کردم", "دیدم ممنون", "باشه فهمیدم",
})

_AUTO_PREFIXES = ("[auto]", "auto:", "system:", "[system]")
_PUNCT_RE = re.compile(r"[\.!؟?،,؛;:…\-\"'«»()\[\]{}]+")


def _naive(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _parse_dt(value: Optional[Any]) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return _naive(value)
    if isinstance(value, str):
        text = value.strip().replace("Z", "+00:00")
        return _naive(datetime.fromisoformat(text))
    raise TypeError(f"unsupported datetime input: {value!r}")


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def normalize_text(text: Optional[str]) -> str:
    value = (text or "").strip().lower()
    value = (value.replace("ي", "ی").replace("ك", "ک")
             .replace("\u200c", " ").replace("\u200f", "")
             .replace("\u200e", ""))
    value = _PUNCT_RE.sub(" ", value)
    return re.sub(r"\s+", " ", value).strip()


def _test_phones() -> set[str]:
    raw = settings.ANALYTICS_TEST_PHONES or ""
    return {part.strip() for part in raw.split(",") if part.strip()}


def _is_real_ai_answer(msg: TutorMessage) -> bool:
    if msg.author != "ai":
        return False
    if not (msg.text or "").strip():
        return False
    # A pending image-reading confirmation is a question back to the student,
    # not an answer.
    if getattr(msg, "image_reading_status", None) == "pending":
        return False
    if getattr(msg, "grounding_status", None) in NON_REAL_GROUNDING:
        return False
    meta = getattr(msg, "answer_meta", None)
    if isinstance(meta, dict):
        if meta.get("grounding_status") in NON_REAL_GROUNDING:
            return False
        if meta.get("error"):
            return False
    teaching = getattr(msg, "teaching", None)
    if teaching is not None:
        from backend.app.services.teaching import has_solved_teaching_card
        return has_solved_teaching_card(teaching)
    return True


def _has_user_content(msg: TutorMessage, attachment_ids: set[str],
                      voice_ids: set[str]) -> bool:
    if (msg.text or "").strip():
        return True
    return bool(msg.id and (msg.id in attachment_ids or msg.id in voice_ids))


def _is_educational_user_message(msg: TutorMessage, attachment_ids: set[str],
                                 voice_ids: set[str],
                                 seen_texts: set[str]) -> tuple[bool, Optional[str]]:
    """(valid, reason_if_not_valid) for one user message."""
    if msg.author != "user":
        return False, "not_user"
    if not _has_user_content(msg, attachment_ids, voice_ids):
        return False, "empty"
    text = (msg.text or "").strip()
    lowered = text.lower()
    if any(lowered.startswith(prefix) for prefix in _AUTO_PREFIXES):
        return False, "automated"
    norm = normalize_text(text)
    # A textless image/voice message is always real content; text-only checks
    # below only apply when there is text.
    if not text:
        return True, None
    if norm in NON_SUBJECT_TEXTS:
        return False, "ack_or_greeting"
    # A message identical to an earlier student message in the same session is
    # a duplicate or a retry after an error — it is not new content.
    if norm in seen_texts:
        return False, "duplicate"
    return True, None


def _sort_key(msg: TutorMessage):
    stamp = _naive(msg.created_at)
    # Deterministic fallback only; ambiguous sessions are flagged separately.
    return (stamp or datetime.min, 0 if msg.author == "user" else 1, msg.id or "")


def _analyze_session(messages: list[TutorMessage],
                     attachment_ids: set[str], voice_ids: set[str],
                     events: list[AnalyticsEvent], signup: datetime,
                     cutoff: datetime) -> tuple[Optional[int], Optional[str], dict]:
    """Return (stage 0..3 or None, unknown_reason, debug).

    stage 0 = session exists, no school question
    stage 1 = school question asked, no real answer
    stage 2 = real answer received, no valid continuation
    stage 3 = valid continuation in the same session
    """
    window_end = signup + OPPORTUNITY
    if any(_naive(m.created_at) is None for m in messages):
        return None, "message_without_timestamp", {}
    stamps = [_naive(m.created_at) for m in messages]
    # Two messages sharing the exact same instant cannot be ordered reliably
    # (question vs answer), so the session is classified as undeterminable
    # rather than guessed.
    if len(stamps) != len(set(stamps)):
        return None, "ambiguous_order_same_timestamp", {}
    ordered = sorted(messages, key=_sort_key)

    correction_times = sorted(
        (_naive(e.occurred_at) for e in events
         if e.event_type == "image_reading_corrected" and _naive(e.occurred_at)))
    send_error_times = sorted(
        (_naive(e.occurred_at) for e in events
         if e.event_type == "send_error" and _naive(e.occurred_at)))

    state = 0
    seen_texts: set[str] = set()
    prev_pending_reading = False
    previous_moment: Optional[datetime] = None
    debug = {"question_at": None, "answer_at": None, "continuation_at": None}

    for msg in ordered:
        moment = _naive(msg.created_at)
        if moment is None:
            return None, "message_without_timestamp", debug
        if moment < signup or moment >= window_end or moment > cutoff:
            # Outside this learner's own 168h window (or after data cutoff):
            # invisible to the funnel. A message exactly on the boundary is out.
            continue
        if msg.author == "user":
            if prev_pending_reading:
                # Correcting a pending image reading is not a new question nor
                # a continuation of an answer (none was delivered yet).
                prev_pending_reading = False
                previous_moment = moment
                continue
            if any(moment >= t and (previous_moment is None or t > previous_moment)
                   for t in correction_times):
                previous_moment = moment
                continue
            valid, reason = _is_educational_user_message(
                msg, attachment_ids, voice_ids, seen_texts)
            norm = normalize_text(msg.text)
            if norm and reason in (None, "ack_or_greeting"):
                seen_texts.add(norm)
            if not valid:
                previous_moment = moment
                continue
            # an explicit send_error before an identical retry is already
            # handled as a duplicate; a different message after an error is a
            # fresh attempt and stays valid.
            _ = send_error_times
            if state == 0:
                state = 1
                debug["question_at"] = moment
            elif state == 2:
                state = 3
                debug["continuation_at"] = moment
        else:
            if prev_pending_reading is False and msg.author == "ai" \
                    and getattr(msg, "image_reading_status", None) == "pending":
                prev_pending_reading = True
                previous_moment = moment
                continue
            prev_pending_reading = False
            if state == 1 and _is_real_ai_answer(msg):
                state = 2
                debug["answer_at"] = moment
        previous_moment = moment
    return state, None, debug


def _group_for_user(session_stages: list[Optional[int]],
                    session_unknown_reasons: list[str]) -> tuple[str, Optional[str]]:
    if not session_stages and not session_unknown_reasons:
        return "no_session", None
    known = [s for s in session_stages if s is not None]
    if not known:
        return "unknown", (session_unknown_reasons[0] if session_unknown_reasons
                           else "undeterminable")
    highest = max(known)
    return ("session_no_question", "question_no_answer",
            "answered_no_continuation", "continued")[highest], None


def _profile_complete(user: User) -> bool:
    return all(bool((value or "").strip())
               for value in (user.display_name, user.grade, user.field))


def _funnel(groups: dict[str, int], denominator: int) -> list[dict]:
    def count(*names: str) -> int:
        return sum(groups.get(name, 0) for name in names)

    stages = [
        ("session_created", count("session_no_question", "question_no_answer",
                                  "answered_no_continuation", "continued")),
        ("question_sent", count("question_no_answer", "answered_no_continuation",
                                "continued")),
        ("real_answer", count("answered_no_continuation", "continued")),
        ("continuation", count("continued")),
    ]
    rows = []
    previous: Optional[int] = None
    for step, users in stages:
        from_total = round(users / denominator * 100, 2) if denominator else 0.0
        drop_pp = None
        drop_pct = None
        if previous is not None:
            drop_pp = round((previous - users) / denominator * 100, 2) \
                if denominator else 0.0
            drop_pct = round((previous - users) / previous * 100, 1) \
                if previous else 0.0
        rows.append({
            "step": step,
            "users": users,
            "from_total_pct": from_total,
            "drop_from_prev_pp": drop_pp,
            "drop_from_prev_pct": drop_pct,
        })
        previous = users
    return rows


def _stages_from_groups(groups: dict[str, int]) -> dict[str, int]:
    return {row["step"]: row["users"] for row in _funnel(groups, sum(groups.values()))}


def _cohort_slice(users: list[User], start: datetime, end: datetime) -> dict[str, list[User]]:
    admins: list[User] = []
    tests: list[User] = []
    real: list[User] = []
    test_phones = _test_phones()
    for user in users:
        if bool(user.is_admin):
            admins.append(user)
        elif (user.phone or "") in test_phones:
            tests.append(user)
        else:
            real.append(user)
    return {"real": real, "admins": admins, "tests": tests}


def _analyze_users(db: Session, users: list[User], cutoff: datetime) -> dict[str, Any]:
    """Classify `users` inside their own signup windows, reading messages and
    events in batches (no per-user queries)."""
    if not users:
        return {"rows": {}, "event_coverage_pct": 0.0, "unknown_samples": []}
    user_ids = [u.id for u in users]
    user_by_id = {u.id: u for u in users}

    sessions = list(db.execute(
        select(TutorSession).where(TutorSession.user_id.in_(user_ids))
    ).scalars())
    session_ids = [s.id for s in sessions]
    messages_by_session: dict[str, list[TutorMessage]] = defaultdict(list)
    attachment_ids: set[str] = set()
    voice_ids: set[str] = set()
    if session_ids:
        for msg in db.execute(
                select(TutorMessage).where(TutorMessage.session_id.in_(session_ids))
        ).scalars():
            messages_by_session[msg.session_id].append(msg)
            if msg.id:
                msg_ids = [msg.id]
                # existence checks are done in bulk below
                _ = msg_ids
        attachment_ids = set(
            mid for (mid,) in db.execute(
                select(TutorAttachment.message_id)
                .where(TutorAttachment.message_id.in_(
                    [m.id for m in sum(messages_by_session.values(), []) if m.id]))
            ).all() if mid)
        voice_ids = set(
            mid for (mid,) in db.execute(
                select(TutorVoice.message_id)
                .where(TutorVoice.message_id.in_(
                    [m.id for m in sum(messages_by_session.values(), []) if m.id]))
            ).all() if mid)

    events_by_session: dict[str, list[AnalyticsEvent]] = defaultdict(list)
    event_session_ids: set[str] = set()
    has_event_table = db.get_bind().dialect.has_table(
        db.connection(), "analytics_events")
    if session_ids and has_event_table:
        for event in db.execute(
                select(AnalyticsEvent).where(AnalyticsEvent.session_id.in_(session_ids))
        ).scalars():
            events_by_session[event.session_id].append(event)
            event_session_ids.add(event.session_id)

    sessions_by_user: dict[str, list[TutorSession]] = defaultdict(list)
    for session in sessions:
        sessions_by_user[session.user_id].append(session)

    rows: dict[str, dict[str, Any]] = {}
    unknown_samples: list[dict[str, str]] = []
    for user in users:
        signup = _naive(user.created_at)
        user_sessions = sessions_by_user.get(user.id, [])
        if signup is None:
            rows[user.id] = {"group": "unknown", "reason": "signup_without_timestamp"}
            unknown_samples.append({"user_key": pseudonym(user.id),
                                    "reason": "signup_without_timestamp"})
            continue
        stages: list[Optional[int]] = []
        unknowns: list[str] = []
        for session in user_sessions:
            msgs = messages_by_session.get(session.id, [])
            stage, reason, _ = _analyze_session(
                msgs, attachment_ids, voice_ids,
                events_by_session.get(session.id, []), signup, cutoff)
            if stage is None:
                unknowns.append(reason or "unknown")
            else:
                stages.append(stage)
        group, reason = _group_for_user(stages, unknowns)
        rows[user.id] = {"group": group, "reason": reason}
        if group == "unknown" and len(unknown_samples) < 10:
            unknown_samples.append({"user_key": pseudonym(user.id),
                                    "reason": reason or "unknown"})

    has_events = len(event_session_ids)
    coverage = round(has_events / len(session_ids) * 100, 1) if session_ids else 0.0
    return {"rows": rows, "event_coverage_pct": coverage,
            "unknown_samples": unknown_samples}


def _groups_payload(rows: dict[str, dict[str, Any]],
                    users: list[User]) -> tuple[dict[str, int], dict]:
    groups = {name: 0 for name in GROUPS}
    for user in users:
        group = rows.get(user.id, {}).get("group", "unknown")
        groups[group] = groups.get(group, 0) + 1
    denominator = len(users)
    group_rows = {}
    for name in GROUPS:
        count = groups.get(name, 0)
        group_rows[name] = {
            "count": count,
            "pct": round(count / denominator * 100, 2) if denominator else 0.0,
            "definition_fa": GROUP_DEFINITIONS_FA[name],
        }
    return groups, group_rows


def _summary(db: Session, users: list[User], cutoff: datetime) -> dict[str, Any]:
    analysis = _analyze_users(db, users, cutoff)
    rows = analysis["rows"]
    groups, group_rows = _groups_payload(rows, users)
    denominator = len(users)
    continued = groups.get("continued", 0)
    funnel = _funnel(groups, denominator)
    # Profile and signup-source breakdowns.
    profile_buckets: dict[str, dict[str, int]] = {
        "complete": {name: 0 for name in GROUPS},
        "incomplete": {name: 0 for name in GROUPS},
    }
    for user in users:
        bucket = "complete" if _profile_complete(user) else "incomplete"
        group = rows.get(user.id, {}).get("group", "unknown")
        profile_buckets[bucket][group] += 1
    profile_breakdown = {}
    for bucket, counts in profile_buckets.items():
        total = sum(counts.values())
        profile_breakdown[bucket] = {
            "denominator": total,
            "groups": counts,
            "main_rate_pct": round(counts["continued"] / total * 100, 2) if total else 0.0,
        }
    unknown_count = groups.get("unknown", 0)
    return {
        "denominator": denominator,
        "continued": continued,
        "main_rate_pct": round(continued / denominator * 100, 2) if denominator else 0.0,
        "stages": _stages_from_groups(groups),
        "funnel": funnel,
        "groups": group_rows,
        "breakdowns": {
            "profile": profile_breakdown,
            "signup_source": {
                "unknown": {
                    "denominator": denominator,
                    "note_fa": "منبع ورود در مدل کاربر ثبت نمی‌شود؛ ستون در صورت افزودن داده در دسترس خواهد بود.",
                }
            },
        },
        "unknown_share_pct": round(unknown_count / denominator * 100, 2) if denominator else 0.0,
        "unknown_samples": analysis["unknown_samples"],
        "event_coverage_pct": analysis["event_coverage_pct"],
    }


def build_activation_report(db: Session, start: str | datetime,
                            end: str | datetime,
                            data_cutoff: Optional[str | datetime] = None,
                            generated_at: Optional[datetime] = None) -> dict[str, Any]:
    """Build the A1 report. Read-only: only SELECTs, never commit."""
    start_dt = _parse_dt(start)
    end_dt = _parse_dt(end)
    if start_dt is None or end_dt is None or end_dt <= start_dt:
        raise ValueError("start and end are required, both UTC, and start < end")
    cutoff = _parse_dt(data_cutoff) or _naive(datetime.now(timezone.utc))
    generated = _parse_dt(generated_at) or _naive(datetime.now(timezone.utc))
    cutoff = min(cutoff, generated)  # never read past the declared cutoff

    cohort = list(db.execute(
        select(User).where(User.created_at >= start_dt,
                           User.created_at < end_dt)
        .order_by(User.created_at, User.id)
    ).scalars())
    sliced = _cohort_slice(cohort, start_dt, end_dt)
    real = sliced["real"]
    full = [u for u in real
            if _naive(u.created_at) is not None
            and _naive(u.created_at) + OPPORTUNITY <= cutoff]
    pending = [u for u in real if u not in full]

    overall = _summary(db, full, cutoff)

    # Weekly complete cohorts: group by the Tehran Monday of signup.
    tz = ZoneInfo(settings.XP_TIMEZONE)
    by_week: dict[date, list[User]] = defaultdict(list)
    for user in full:
        local_day = _naive(user.created_at).replace(tzinfo=timezone.utc) \
            .astimezone(tz).date()
        monday = local_day - timedelta(days=local_day.weekday())
        by_week[monday].append(user)
    weekly = []
    for monday in sorted(by_week):
        users = by_week[monday]
        summary = _summary(db, users, cutoff)
        weekly.append({
            "week_start": monday.isoformat(),
            "week_end": (monday + timedelta(days=7)).isoformat(),
            "denominator": summary["denominator"],
            "continued": summary["continued"],
            "main_rate_pct": summary["main_rate_pct"],
            "stages": summary["stages"],
            "groups": {name: row["count"]
                       for name, row in summary["groups"].items()},
        })

    pending_summary = _summary(db, pending, cutoff) if pending else {
        "denominator": 0, "continued": 0, "main_rate_pct": 0.0, "stages": {},
    }
    pending_out = {
        "label_fa": "گزارش مقدماتی ثبت‌نام‌های تازه (فرصت کامل ۱۶۸ ساعته هنوز تمام نشده)",
        "denominator": pending_summary["denominator"],
        "continued": pending_summary["continued"],
        "main_rate_pct_preliminary": pending_summary["main_rate_pct"],
        "stages": pending_summary["stages"],
    }

    return {
        "meta": {
            "report": REPORT_NAME,
            "generated_at": _iso(generated),
            "start": _iso(start_dt),
            "end": _iso(end_dt),
            "data_cutoff": _iso(cutoff),
            "opportunity_hours": OPPORTUNITY_HOURS,
            "definition_fa": (
                "کاربر یکتایی که ظرف ۱۶۸ ساعت از ثبت‌نام در یک جلسه به ترتیب "
                "«سؤال درسی کاربر ← پاسخ واقعی همدرس ← پیام درسی بعدی کاربر» "
                "دارد، تقسیم بر تمام ثبت‌نام‌های واقعی همان گروه که فرصت کامل "
                "۱۶۸ ساعته داشته‌اند؛ ضرب در ۱۰۰. شروع بازه شامل، پایان خارج، "
                "حساب مدیر و تست مستند حذف، پروفایل ناقص حذف نمی‌شود."
            ),
            "sixty_percent_claim": "گزارش‌شده و تأییدنشده",
            "denominator": overall["denominator"],
            "excluded_admins": len(sliced["admins"]),
            "excluded_test_accounts": len(sliced["tests"]),
            "pending_cohort": pending_out["denominator"],
            "unknown_count": overall["groups"]["unknown"]["count"],
            "unknown_share_pct": overall["unknown_share_pct"],
            "event_coverage_pct": overall["event_coverage_pct"],
            "limitations_fa": [
                "گزارش اصلی ۶۰٪ پیدا نشد؛ عدد ۶۰٪ گزارش‌شده و تأییدنشده است.",
                "داده‌های قدیمی فاقد نوع رویداد هستند؛ ترتیب و نوع پیام از زمان "
                "پیام‌ها و وضعیت grounding تخمین زده می‌شود.",
                "جلسهٔ حذف‌شده یا پیام ناقص قابل بازیابی نیست و در گروه نامعلوم ثبت می‌شود.",
                "منبع ورود در مدل کاربر ذخیره نمی‌شود.",
            ],
        },
        "overall": overall,
        "weekly": weekly,
        "pending": pending_out,
    }


def render_text(report: dict[str, Any]) -> str:
    """A short human-readable summary (Persian) for the CLI."""
    overall = report["overall"]
    meta = report["meta"]
    lines = [
        f"گزارش فعال‌سازی {meta['start']} تا {meta['end']} (قطع داده: {meta['data_cutoff']})",
        f"مخرج: {overall['denominator']} · ادامه‌داده: {overall['continued']} · "
        f"نرخ اصلی: {overall['main_rate_pct']}٪",
        f"نامعلوم: {overall['groups']['unknown']['count']} "
        f"({overall['unknown_share_pct']}٪) · پوشش رویداد: {overall['event_coverage_pct']}٪",
        "گروه‌ها:",
    ]
    for name, row in overall["groups"].items():
        lines.append(f"  - {name}: {row['count']} ({row['pct']}٪) — {row['definition_fa']}")
    lines.append("قیف:")
    for step in overall["funnel"]:
        lines.append(
            f"  - {step['step']}: {step['users']} ({step['from_total_pct']}٪ از کل)"
            + (f" · افت {step['drop_from_prev_pp']} واحد درصد" if step['drop_from_prev_pp'] is not None else ""))
    lines.append(f"ثبت‌نام‌های در انتظار: {report['pending']['denominator']} "
                 f"(نرخ مقدماتی {report['pending']['main_rate_pct_preliminary']}٪)")
    for week in report["weekly"]:
        lines.append(f"  هفتهٔ {week['week_start']}: {week['continued']}/{week['denominator']} "
                     f"= {week['main_rate_pct']}٪")
    return "\n".join(lines)
