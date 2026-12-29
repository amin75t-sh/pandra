#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Recording and reading the A1 activation events.

Design rules (from docs/plans/activation-retention/02-implementation.md):

* every event has a unique id, a pseudonymous user key, session, time, version
  and action type;
* no full question text, phone number or attachment content is stored;
* client and server sightings of the same answer match by message id, and
  display witnesses dedupe so streaming chunks or history reloads cannot count
  an answer several times;
* a stored answer without a display witness is never called "seen".
"""
import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.models.analytics import AnalyticsEvent

log = logging.getLogger("analytics")

# The event vocabulary. Anything else is rejected rather than silently stored.
EVENT_TYPES = frozenset({
    "tutor_entered",          # entered the tutor page
    "subject_selected",       # picked a subject / opened a session
    "send_attempt",           # a send was attempted (client or server)
    "question_accepted",      # server accepted and saved a student question
    "send_error",             # a send failed (no educational answer delivered)
    "answer_completed",       # server persisted a real grounded answer
    "answer_display_started", # client began revealing that answer
    "answer_display_completed",  # client finished revealing that answer
    "valid_continuation",     # server accepted a follow-up in the same session
    "got_answer",             # student tapped «جوابم رو گرفتم»
    "welcome_gift_seen",      # the first-login 10-bamboo welcome message was shown
    "image_reading_corrected",  # student corrected an image reading, not a question
    "feedback_submitted",     # optional post-first-answer survey
    "otp_verified",           # server verified OTP login/signup
    "profile_completed",      # server confirmed profile became complete
    "grade_interest",         # server recorded unavailable-grade interest
    "profile_viewed",         # client opened profile completion step
    "grade_selected",         # client selected a grade option
    "upload_attempt",         # client initiated photo upload
    "upload_error",           # client photo upload failed
    "first_step_seen",        # client rendered first solved step of a new answer
    "step_opened",            # client expanded a teaching step
    "card_opened",            # client opened a question card
    "solution_opened",        # client revealed a full solution
})

# Only non-PII, bounded metadata is allowed into the table.
ALLOWED_META_KEYS = frozenset({
    "has_image", "has_voice", "error_code", "status", "channel",
    "entry", "source", "attempt", "grounding_status", "if_first_answer",
    "grade", "field", "subject", "input_kind", "request_id",
    "question_id", "step_id", "mode", "is_new_user", "app_version",
})

# Client-originated event types accepted by the public events endpoint.
CLIENT_EVENT_TYPES = frozenset({
    "tutor_entered", "send_attempt", "send_error",
    "answer_display_started", "answer_display_completed", "got_answer",
    "welcome_gift_seen",
    "profile_viewed", "grade_selected", "upload_attempt", "upload_error",
    "first_step_seen", "step_opened", "card_opened", "solution_opened",
})


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def pseudonym(user_id: str) -> str:
    """Stable pseudonymous key for one learner (never the raw id or phone)."""
    raw = f"{settings.ANALYTICS_PSEUDONYM_SALT}:{user_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _clean_meta(meta: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not meta:
        return None
    cleaned: dict[str, Any] = {}
    for key, value in meta.items():
        if key not in ALLOWED_META_KEYS:
            continue
        if value is None:
            continue
        if isinstance(value, bool):
            cleaned[key] = value
        elif isinstance(value, int):
            cleaned[key] = value
        elif isinstance(value, str):
            cleaned[key] = value[:64]
    return cleaned or None


def record_event(db: Session, user_id: str, event_type: str, *,
                 session_id: Optional[str] = None,
                 message_id: Optional[str] = None,
                 action_type: Optional[str] = None,
                 occurred_at: Optional[datetime] = None,
                 meta: Optional[dict[str, Any]] = None,
                 event_id: Optional[str] = None,
                 dedupe_key: Optional[str] = None,
                 version: Optional[str] = None,
                 commit: bool = False) -> Optional[AnalyticsEvent]:
    """Insert one event, idempotently.

    Returns the new row, or None when the event_id / dedupe_key was already
    recorded (a duplicate sighting is not an error). Callers own the outer
    transaction; pass `commit=True` only from a route that has nothing else
    pending.
    """
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown analytics event: {event_type!r}")
    moment = occurred_at or _utcnow()
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    event = AnalyticsEvent(
        event_id=event_id or str(uuid4()),
        user_key=pseudonym(user_id),
        session_id=session_id,
        message_id=message_id,
        event_type=event_type,
        action_type=action_type or event_type,
        dedupe_key=dedupe_key,
        occurred_at=moment,
        version=version or "1",
        meta=_clean_meta(meta),
    )
    try:
        with db.begin_nested():
            db.add(event)
            db.flush()
    except IntegrityError:
        return None
    if commit:
        db.commit()
    return event


def display_dedupe_key(user_id: str, message_id: str, phase: str) -> str:
    """One row per (answer, start|complete) sighting across all clients."""
    return f"display:{phase}:{pseudonym(user_id)}:{message_id}"


def record_display_witness(db: Session, user_id: str, message_id: str,
                           phase: str, *, commit: bool = True) -> Optional[AnalyticsEvent]:
    phase = phase if phase in ("started", "completed") else "completed"
    return record_event(
        db, user_id, f"answer_display_{phase}", message_id=message_id,
        dedupe_key=display_dedupe_key(user_id, message_id, phase),
        action_type="display_witness", commit=commit)


def event_count(db: Session, user_id: str, event_type: str,
                since: Optional[datetime] = None) -> int:
    q = db.query(AnalyticsEvent).filter(
        AnalyticsEvent.user_key == pseudonym(user_id),
        AnalyticsEvent.event_type == event_type)
    if since is not None:
        q = q.filter(AnalyticsEvent.occurred_at >= since)
    return q.count()


def welcome_gift_funnel(db: Session, since: Optional[datetime] = None) -> dict[str, Any]:
    """B2 funnel over accounts whose policy welcome grant was really recorded:
    gift shown -> entered tutor -> sent first question -> continued in the same
    session, plus the share whose next step stopped on insufficient bamboo."""
    from backend.app.models.billing import CreditLedgerEntry
    from backend.app.repositories.credit_repository import CreditRepository
    from backend.app.config import settings

    q = db.query(CreditLedgerEntry).filter(
        CreditLedgerEntry.kind == "welcome",
        CreditLedgerEntry.delta > 0)
    if since is not None:
        q = q.filter(CreditLedgerEntry.created_at >= since)
    entries = q.all()
    welcome_users = [e for e in entries
                     if e.ref == f"welcome:{e.user_id}"
                     and (e.note or "").startswith("policy:")]
    user_keys = {pseudonym(e.user_id) for e in welcome_users}
    events = []
    if user_keys:
        eq = db.query(AnalyticsEvent).filter(AnalyticsEvent.user_key.in_(user_keys))
        if since is not None:
            eq = eq.filter(AnalyticsEvent.occurred_at >= since)
        events = eq.all()

    by_user: dict[str, set[str]] = {}
    stalls: set[str] = set()
    for event in events:
        by_user.setdefault(event.user_key, set()).add(event.event_type)
        if event.event_type == "send_error":
            meta = event.meta or {}
            if meta.get("error_code") in ("INSUFFICIENT_CREDITS", "QUOTA_EXCEEDED"):
                stalls.add(event.user_key)

    def count(event_type: str, key: str) -> int:
        return sum(1 for k in user_keys if key in by_user.get(k, set()))

    total = len(user_keys)
    seen = sum(1 for k in user_keys if "welcome_gift_seen" in by_user.get(k, set()))
    entered = count("tutor_entered", "tutor_entered")
    asked = count("question_accepted", "question_accepted")
    continued = count("valid_continuation", "valid_continuation")
    stall_count = len(stalls & user_keys)
    price = CreditRepository(db).price("tutor.message")
    welcome_amount = int(settings.FREE_CREDIT_WELCOME)

    def pct(n: int) -> float:
        return round(n / total * 100, 2) if total else 0.0

    return {
        "gifts_recorded": total,
        "gift_seen": seen,
        "entered_tutor": entered,
        "question_sent": asked,
        "continued_in_same_session": continued,
        "gift_seen_pct": pct(seen),
        "entered_tutor_pct": pct(entered),
        "question_sent_pct": pct(asked),
        "continued_pct": pct(continued),
        "insufficient_credit_stalls": stall_count,
        "insufficient_credit_stall_pct": pct(stall_count),
        "value": {
            "welcome_amount": welcome_amount,
            "tutor_message_price": price,
            "questions_affordable": (welcome_amount // price) if price else None,
            "note_fa": (
                "تعداد سؤال تضمین‌شده نیست؛ هر سؤال با قیمت فعال همین جدول "
                "کسر می‌شود و ادامهٔ گفتگو تا زمانی که مانده کافی باشد ممکن است."
            ),
        },
    }


# Grounding statuses where the tutor delivered no real educational answer.
_NON_REAL = frozenset({"insufficient", "quiz_unavailable", "off_subject", "unrelated", "clarify"})


def _field(msg: Any, name: str, default: Any = None) -> Any:
    if isinstance(msg, dict):
        return msg.get(name, default)
    return getattr(msg, name, default)


def _grounding_of(ai: Any) -> str:
    meta = _field(ai, "answer_meta")
    if isinstance(meta, dict):
        return meta.get("grounding_status") or ""
    if meta is not None:
        return getattr(meta, "grounding_status", "") or ""
    return _field(ai, "grounding_status", "") or ""


def is_real_answer(ai: Any) -> bool:
    """True only for an actual educational answer (not a guard refusal, an
    empty reply, an all-blocked TeachingV1, or a pending image-reading confirmation)."""
    if ai is None:
        return False
    if not (_field(ai, "text", "") or "").strip():
        return False
    if _field(ai, "image_reading") is not None:
        return False
    if _field(ai, "image_reading_status") == "pending":
        return False
    meta = _field(ai, "answer_meta")
    if isinstance(meta, dict) and meta.get("error"):
        return False
    if _field(ai, "grounding_status") in _NON_REAL or _grounding_of(ai) in _NON_REAL:
        return False
    teaching = _field(ai, "teaching")
    if teaching is not None:
        from backend.app.services.teaching import has_solved_teaching_card
        return has_solved_teaching_card(teaching)
    return True


def previous_real_answer_exists(db: Session, session_id: str,
                                exclude_message_id: Optional[str] = None) -> bool:
    """Whether this session already holds a real AI answer other than the one
    just produced — i.e. the current user message is a follow-up."""
    from backend.app.models.tutor import TutorMessage  # avoid import cycle at module load
    q = db.query(TutorMessage).filter(
        TutorMessage.session_id == session_id,
        TutorMessage.author == "ai")
    if exclude_message_id:
        q = q.filter(TutorMessage.id != exclude_message_id)
    for msg in q.all():
        if msg.image_reading_status == "pending":
            continue
        if msg.grounding_status in _NON_REAL:
            continue
        if (msg.text or "").strip():
            return True
    return False


def note_turn(db: Session, user_id: str, session_id: str,
              user_msg: Any, ai_msg: Any, *,
              has_previous_answer: bool = False,
              record_question: bool = True,
              has_image: bool = False,
              has_voice: bool = False,
              meta_extra: Optional[dict[str, Any]] = None,
              commit: bool = True) -> None:
    """Record the server-side events of one completed tutor turn.

    One call per turn: `question_accepted`, then `answer_completed` only when
    the reply is a real answer, and `valid_continuation` when a real answer
    already existed in the same session. Never records display witnesses —
    those come from the client after it actually renders the answer.
    """
    extra = dict(meta_extra or {})
    if record_question:
        record_event(
            db, user_id, "question_accepted", session_id=session_id,
            message_id=_field(user_msg, "id"),
            meta={"has_image": bool(has_image), "has_voice": bool(has_voice), **extra},
            dedupe_key=f"question:{pseudonym(user_id)}:{_field(user_msg, 'id')}"
            if _field(user_msg, "id") else None,
            commit=False)
    if has_previous_answer:
        # A follow-up message (not the first question) that the server accepted.
        record_event(
            db, user_id, "valid_continuation", session_id=session_id,
            message_id=_field(user_msg, "id"),
            meta=extra or None,
            dedupe_key=f"continuation:{pseudonym(user_id)}:{_field(user_msg, 'id')}",
            commit=False)
    if is_real_answer(ai_msg):
        record_event(
            db, user_id, "answer_completed", session_id=session_id,
            message_id=_field(ai_msg, "id"),
            meta={"grounding_status": _grounding_of(ai_msg) or None, **extra},
            dedupe_key=f"answer:{pseudonym(user_id)}:{_field(ai_msg, 'id')}"
            if _field(ai_msg, "id") else None,
            commit=False)
    if commit:
        db.commit()
