#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Orchestrates POST/GET /api/app/tutor/turns with idempotency, routing, grounding & billing."""
import logging
from typing import Callable, Optional, Tuple
from uuid import UUID

from sqlalchemy.orm import Session

from backend.app.errors import APIError, bad_request, not_found
from backend.app.models.auth import User
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.schemas.tutor_turn import TurnRequest
from backend.app.services.analytics import events as analytics_events
from backend.app.services.analytics.visits import visit_belongs_to_user
from backend.app.services.auth_service import profile_complete
from backend.app.services.billing import features as billing_features
from backend.app.services.billing.entitlement_service import Charge, EntitlementService
from backend.app.services.image_reading_service import ImageReadingService, ImageUnreadable
from backend.app.services.photo_questions import (
    PhotoReading,
    parse_photo_reading,
    read_for_routing,
    select_questions,
)
from backend.app.services.teaching import (
    decode_teaching,
    encode_teaching,
    fallback_text,
    has_solved_teaching_card,
)
from backend.app.services.teaching_generator import (
    generate_teaching_bundle,
    question_from_text,
)
from backend.app.services.tutor_scope import (
    UNASSIGNED_SUBJECT, memory_scope_key, session_revision, switch_subject,
)
from backend.app.services.tutor_service import TutorService
from backend.app.services.tutor_turns import (
    claim_turn,
    complete_turn,
    fail_turn,
    get_turn_for_owner,
    mark_waiting,
    next_charge_ref,
    payload_hash_for,
    reconcile_abandoned_turn,
    record_charge,
)

log = logging.getLogger("tutor.dispatch")


def _default_classify_fn(svc, user, session, text, history, notes):
    """Model-classified turn routing for the chat-first text path.

    Mirrors the legacy TutorService routers (`_primary_decision` for primary
    learners, `ai.rag.intent_router.classify` for high school): a greeting,
    chit-chat, follow-up, off-subject question or quiz/roadmap request must be
    handled WITHOUT searching the textbook. With history, a router outage is
    reported as busy (``service_busy``) instead of silently searching a
    follow-up's literal words.
    """
    from backend.app.errors import service_busy
    from backend.app.services.tutor_scope import UNASSIGNED_SUBJECT
    from ai.rag.intent_router import (
        PlannerUnavailable, classify as classify_intent,
    )

    if session is not None and getattr(session, "primary_scope", None):
        scope = svc._primary_scope_for_session(user, session)
        return svc._primary_decision(text, history, notes, scope)

    subject = None
    if session is not None and session.subject_en != UNASSIGNED_SUBJECT:
        subject = session.subject

    if subject is None:
        # New chat: no book chosen yet. A primary learner's own router still
        # knows their grade, so use the class 3-6 prompt for a child.
        from backend.app.services.primary.access import GRADE_LABELS, primary_grade_of
        grade = primary_grade_of(user)
        if grade is not None:
            from ai.primary.intent import (
                PlannerUnavailable as PrimaryUnavailable,
                classify as classify_primary_intent,
            )
            try:
                return classify_primary_intent(
                    text, history=history,
                    grade=GRADE_LABELS.get(str(grade), str(grade)),
                    book="", notes=notes)
            except PrimaryUnavailable as exc:
                raise service_busy(exc.user_message) from exc

    try:
        return classify_intent(text, history=history, subject=subject, notes=notes)
    except PlannerUnavailable as exc:
        raise service_busy(exc.user_message) from exc


def _classify_text_turn(svc, user, session, text, active_rev, classify_fn=None):
    history, notes = [], []
    if session is not None and session.subject_en != UNASSIGNED_SUBJECT:
        scope_key = memory_scope_key(session.id, active_rev or 0)
        history = svc.memory.recent(scope_key, 8)
        notes = svc.memory.recall(scope_key, text, 8) if text else []
    return (classify_fn or _default_classify_fn)(svc, user, session, text,
                                                 history, notes)


def _primary_guard_reply(svc, scope, kind, text):
    tutor = svc._make_primary_tutor(scope, learning_enabled=False)
    ans = tutor.guard_answer(scope, kind, question=text)
    return {
        "text": ans.text, "grounding_status": ans.grounding_status,
        "answer_meta": ans.answer_meta, "evidence": ans.evidence,
        "next_actions": ans.next_actions,
    }


def _roadmap_ack_reply(svc, subject, plan, text):
    """V1 roadmap acknowledgement plus the pending suggestion the learner
    confirms (and pays for) through the accept route."""
    topic = (str((plan or {}).get("topic") or "").strip() or text).strip()
    res = dict(svc.rag.roadmap_reply(subject, topic))
    reason = str(((plan or {}).get("roadmap") or {}).get("reason") or "").strip()
    res["roadmap_suggestion"] = {
        "title": topic, "subject": subject, "closing_line": "",
        "reason_code": "user_request", "reason": reason,
    }
    res["roadmap_suggestion_status"] = "pending"
    return res


def _reply_without_retrieval(svc, user, session, plan, text):
    """Reply for an intent that must NOT search the textbook, or None when
    this turn still belongs on the grounded path.

    Same contract as legacy `TutorService.post_message`: unrelated and
    off-subject messages get a warm guard reply, an explicit roadmap request
    an acknowledgement + pending suggestion. On a new chat (no subject yet) an
    off-subject verdict is not a redirect — the subject router is about to pick
    the right book for it — and a roadmap request waits for that subject.
    """
    intent = (plan or {}).get("intent")
    if intent not in ("unrelated", "off_subject", "roadmap_request"):
        return None
    bound = session is not None and session.subject_en != UNASSIGNED_SUBJECT
    is_primary = bool(session is not None and getattr(session, "primary_scope", None))
    if is_primary and bound:
        if intent == "roadmap_request":
            # Same pending-suggestion lifecycle the primary roadmap builder
            # supports (RoadmapSuggestionService attaches the primary scope).
            return _roadmap_ack_reply(svc, session.subject, plan, text)
        scope = svc._primary_scope_for_session(user, session)
        return _primary_guard_reply(svc, scope, intent, text)
    if not bound:
        if intent != "unrelated":
            return None
        from backend.app.services.primary.access import primary_grade_of
        grade = primary_grade_of(user)
        if grade is not None:
            from ai.primary.scope import Scope
            scope = Scope(grade=str(grade), book_id="", subject_id="", release_id="")
            return _primary_guard_reply(svc, scope, "unrelated", text)
        return svc.rag.unrelated_reply("", question=text)
    subject = session.subject
    if intent == "unrelated":
        return svc.rag.unrelated_reply(subject, question=text)
    if intent == "off_subject":
        return svc.rag.off_subject_reply(subject, plan.get("detected_subject"))
    return _roadmap_ack_reply(svc, subject, plan, text)


def _followup_reply(svc, user, session, plan, text, history, notes):
    """Answer a follow-up / chit-chat from the chat history — no textbook lookup."""
    if getattr(session, "primary_scope", None):
        scope = svc._primary_scope_for_session(user, session)
        tutor = svc._make_primary_tutor(scope, learning_enabled=False)
        ans = tutor.direct_answer(scope, {"text": text, "history": history,
                                          "notes": notes})
        return {"text": ans.text, "grounding_status": ans.grounding_status,
                "answer_meta": ans.answer_meta, "evidence": ans.evidence,
                "next_actions": ans.next_actions}
    res = svc.rag.direct_reply(session.subject, text, history=history,
                               plan=plan, notes=notes)
    res = svc._decorate_result(res, plan)
    res["next_actions"] = res.get("next_actions") or []
    if not (res.get("evidence") or {}).get("sources"):
        res["evidence"] = svc._latest_evidence(session.id)
    return res


def _primary_chat_answer_reply(svc, user, session, plan, text, history, notes):
    """Plain grounded chat answer (no TeachingCard) for a simple conceptual ask."""
    scope = svc._primary_scope_for_session(user, session)
    tutor = svc._make_primary_tutor(scope, learning_enabled=False)
    query = (str((plan or {}).get("standalone_query") or "").strip() or text)
    turn = {"text": query, "query": query, "history": history, "notes": notes}
    ans = tutor.answer(scope, turn)
    return {"text": ans.text, "grounding_status": ans.grounding_status,
            "answer_meta": ans.answer_meta, "evidence": ans.evidence,
            "next_actions": ans.next_actions}


def _quiz_answer_reply(svc, pending, index):
    """Grade one student answer against the open quiz (pure compute, no LLM)."""
    quiz = dict(pending.quiz or {})
    reply_text = svc.rag.grade_quiz(quiz, index)
    quiz["selected_index"] = index
    quiz["status"] = "answered"
    svc.repo.set_quiz_status(pending.id, "answered")
    return {
        "text": reply_text,
        "grounding_status": "quiz_result",
        "answer_meta": {"question_type": "quick_check", "depth": "brief",
                        "grounding_status": "quiz_result"},
        "evidence": {"sources": []},
        "next_actions": [
            {"type": "quick_check", "label": "یک سؤال دیگر",
             "prompt": "یک سؤال کوتاه از همین موضوع از من بپرس"},
            {"type": "harder_question", "label": "سؤال سخت‌تر",
             "prompt": "یک سؤال کمی سخت‌تر از همین موضوع مطرح کن"},
        ],
        "quiz": quiz,
        "quiz_status": "answered",
    }


def _quiz_reply(svc, user, session, plan):
    """One MCQ from the last grounded answer's sources (or a fresh book search
    for the router's topic) — never stale evidence."""
    if getattr(session, "primary_scope", None):
        plan = plan or {}
        scope = svc._primary_scope_for_session(user, session)
        tutor = svc._make_primary_tutor(scope, learning_enabled=False)
        count = max(1, int(plan.get("count") or 1))
        topic = str(plan.get("topic") or "").strip()
        sources = tutor.quiz_sources(scope, plan)
        if not sources:
            # No structured lesson/chapter slot: the last grounded answer or
            # a fresh topic search feeds the quiz (legacy behaviour).
            sources, fallback_topic = svc._quiz_context(session.id)
            topic = topic or fallback_topic
        if count > 1:
            if not sources and topic:
                result = tutor._search(scope, topic)
                if (result is not None
                        and getattr(result, "action", None) == "answer"
                        and getattr(result, "hits", None)):
                    sources = tutor._sources_from_result(
                        result, scope, release=tutor.release)
            ans = tutor.comprehension_questions_reply(
                scope, sources, count, topic=topic)
            return {"text": ans.text, "grounding_status": ans.grounding_status,
                    "answer_meta": ans.answer_meta, "evidence": ans.evidence,
                    "next_actions": ans.next_actions}
        ans = tutor.quiz_reply(scope, sources,
                               difficulty=plan.get("difficulty") or "medium",
                               topic=topic)
        return {"text": ans.text, "grounding_status": ans.grounding_status,
                "answer_meta": ans.answer_meta, "evidence": ans.evidence,
                "next_actions": ans.next_actions, "quiz": ans.quiz}
    res = dict(svc._quiz_reply(user, session, plan, session.id))
    return svc._decorate_result(res, plan)


def _book_overview_reply(svc, user, session, plan):
    """Outline-based overview text for a primary `book_overview` plan."""
    if not getattr(session, "primary_scope", None):
        return None
    scope = svc._primary_scope_for_session(user, session)
    tutor = svc._make_primary_tutor(scope, learning_enabled=False)
    ans = tutor.book_overview_reply(scope, plan or {})
    if ans is None:
        return None
    return {"text": ans.text, "grounding_status": ans.grounding_status,
            "answer_meta": ans.answer_meta, "evidence": ans.evidence,
            "next_actions": ans.next_actions}


# Grounding statuses that delivered no real educational answer: the turn is
# not billable (see routes/tutor.py `_NON_BILLABLE_GROUNDING_STATUSES`).
_NON_BILLABLE_STATUSES = frozenset({
    "insufficient", "quiz_unavailable", "off_subject", "unrelated", "clarify",
})


def _persist_plain_turn(db, repo, user, session, turn, user_text, reply, voice):
    """Persist a reply that is not a TeachingV1 card (guard / direct / quiz)."""
    if session is None:
        session = TutorSession(user_id=user.id, subject="انتخاب درس",
                               subject_en=UNASSIGNED_SUBJECT)
        db.add(session)
        db.flush()
    user_msg = repo.add_message(session_id=session.id, author="user",
                                text=user_text, commit=False)
    if voice is not None and not repo.claim_voice(voice.id, user.id, user_msg.id,
                                                  commit=False):
        raise APIError(409, "VOICE_ALREADY_USED", "این فایل صوتی قبلاً ارسال شده است.")
    quiz = reply.get("quiz")
    ai_msg = repo.add_message(
        session_id=session.id, author="ai", text=reply["text"],
        grounding_status=reply.get("grounding_status"),
        answer_meta=reply.get("answer_meta"),
        evidence=reply.get("evidence") or {"sources": []},
        next_actions=reply.get("next_actions") or [],
        roadmap_suggestion=reply.get("roadmap_suggestion"),
        roadmap_suggestion_status=reply.get("roadmap_suggestion_status"),
        quiz=quiz,
        quiz_status=reply.get("quiz_status") or ("asked" if quiz else None),
        commit=False,
    )
    complete_turn(db, turn.id, user_msg, ai_msg)
    return 200, _done_payload(repo, session, user_msg, ai_msg)


def _default_reading_service() -> ImageReadingService:
    return ImageReadingService()


def _default_decide_fn(state: dict, questions: dict) -> dict:
    from ai.rag.clients import decide
    return decide(state, questions)


def _default_teaching_fn(**kwargs):
    return generate_teaching_bundle(**kwargs)


def _payload_dict(req: TurnRequest) -> dict:
    return {
        "request_id": str(req.request_id),
        "session_id": req.session_id,
        "expected_revision": req.expected_revision,
        "text": (req.text or "").strip(),
        "attachment_id": req.attachment_id,
        "voice_id": req.voice_id,
        "manual_subject": (req.manual_subject or "").strip() or None,
        "focus": req.focus.model_dump() if req.focus else None,
        "correction_of": req.correction_of,
    }


def _done_payload(repo: TutorRepository, session: TutorSession, user_msg: TutorMessage, ai_msg: TutorMessage) -> dict:
    return {
        "status": "done",
        "session": TutorService.session_out(session).model_dump(),
        "user": repo.to_chat_message(user_msg).model_dump(),
        "ai": repo.to_chat_message(ai_msg).model_dump(),
    }


def _validate_request_basics(user: User, req: TurnRequest) -> None:
    if not profile_complete(user):
        raise APIError(
            403,
            "PROFILE_INCOMPLETE",
            "برای ارسال سؤال ابتدا پروفایل خود را کامل کن.",
        )
    if req.attachment_id and req.voice_id:
        raise bad_request("ارسال هم‌زمان عکس و ویس مجاز نیست.")
    if req.voice_id and not (req.text or "").strip():
        raise bad_request("برای پیام صوتی، متن رونویسی‌شده لازم است.")
    if req.correction_of and (req.attachment_id or req.voice_id):
        raise bad_request("اصلاح متن خوانده‌شده فقط با متن انجام می‌شود.")
    if not (req.text or "").strip() and not req.attachment_id:
        raise bad_request("پیام خالی است.")
    if req.session_id and req.expected_revision is None:
        raise bad_request("برای ادامهٔ گفتگو ارسال expected_revision الزامی است.")


def _validate_session_and_refs(
    repo: TutorRepository,
    svc: TutorService,
    user: User,
    req: TurnRequest,
) -> tuple[Optional[TutorSession], Optional[TutorMessage], Optional[int]]:
    session = None
    correction_msg = None
    active_rev = None
    if req.session_id:
        session, _scope = svc.validate_session_access(user, req.session_id, allow_unassigned=True)
        active_rev = session_revision(session)
        if req.expected_revision != active_rev:
            raise APIError(
                409,
                "REVISION_CONFLICT",
                "درس این گفتگو تغییر کرده است. صفحه را تازه کن.",
            )
    if req.focus is not None:
        f_msg = repo.get_message(req.focus.message_id)
        if f_msg is None or f_msg.author != "ai":
            raise not_found("MESSAGE_NOT_FOUND", "پیام مرجع پیدا نشد.")
        f_sess = repo.get_session(f_msg.session_id)
        if f_sess is None or f_sess.user_id != user.id:
            raise not_found("MESSAGE_NOT_FOUND", "پیام مرجع پیدا نشد.")
        if session is not None and f_sess.id != session.id:
            raise APIError(409, "STEP_REF_MISMATCH", "پیام مرجع متعلق به این گفتگو نیست.")
        if session is not None and int(getattr(f_msg, "subject_revision", 0) or 0) != active_rev:
            raise APIError(409, "STEP_REF_MISMATCH", "این مرحله متعلق به درس قبلی گفتگو است.")
    if req.correction_of:
        c_msg = repo.get_message(req.correction_of)
        if c_msg is None or c_msg.author != "ai":
            raise not_found("MESSAGE_NOT_FOUND", "پاسخ موردنظر برای اصلاح پیدا نشد.")
        c_sess = repo.get_session(c_msg.session_id)
        if c_sess is None or c_sess.user_id != user.id:
            raise not_found("MESSAGE_NOT_FOUND", "پاسخ موردنظر برای اصلاح پیدا نشد.")
        if session is not None and c_sess.id != session.id:
            raise APIError(409, "CORRECTION_MISMATCH", "پاسخ موردنظر متعلق به این گفتگو نیست.")
        if session is not None and int(getattr(c_msg, "subject_revision", 0) or 0) != active_rev:
            raise APIError(409, "CORRECTION_MISMATCH", "اصلاح فقط روی بخش فعال درس مجاز است.")
        correction_msg = c_msg
        if session is None:
            session = c_sess
            active_rev = session_revision(session)
    return session, correction_msg, active_rev


def _validate_media_ownership(repo: TutorRepository, user: User, req: TurnRequest) -> tuple[Optional[object], Optional[object]]:
    attachment = None
    voice = None
    if req.attachment_id:
        attachment = repo.get_attachment(req.attachment_id)
        if attachment is None or attachment.user_id != user.id:
            raise not_found("ATTACHMENT_NOT_FOUND", "فایل تصویر یافت نشد.")
        if attachment.message_id is not None:
            raise APIError(409, "ATTACHMENT_ALREADY_USED", "این تصویر قبلاً ارسال شده است.")
    if req.voice_id:
        voice = repo.get_voice(req.voice_id)
        if voice is None or voice.user_id != user.id:
            raise not_found("VOICE_NOT_FOUND", "فایل صوتی یافت نشد.")
        if voice.message_id is not None:
            raise APIError(409, "VOICE_ALREADY_USED", "این فایل صوتی قبلاً ارسال شده است.")
    return attachment, voice


def read_turn_status(db: Session, user: User, request_id: UUID) -> Tuple[int, dict]:
    """Owner-only receipt poll (GET /api/app/tutor/turns/{request_id})."""
    turn = get_turn_for_owner(db, user.id, request_id)
    if turn is None:
        raise not_found("TURN_NOT_FOUND", "رسید درخواست پیدا نشد.")
    if turn.status == "processing":
        return 202, {"status": "processing", "request_id": turn.request_id}
    if turn.status == "waiting" and turn.waiting_payload:
        return 200, dict(turn.waiting_payload)
    if turn.status == "done":
        repo = TutorRepository(db)
        session = repo.get_session(turn.session_id) if turn.session_id else None
        u_msg = repo.get_message(turn.user_message_id) if turn.user_message_id else None
        a_msg = repo.get_message(turn.ai_message_id) if turn.ai_message_id else None
        if (
            session is None
            or session.user_id != user.id
            or u_msg is None
            or a_msg is None
        ):
            raise not_found("TURN_DELETED", "این گفتگو دیگر در دسترس نیست.")
        return 200, _done_payload(repo, session, u_msg, a_msg)
    return 200, {
        "status": "failed",
        "request_id": turn.request_id,
        "error_code": turn.error_code or "SEND_ERROR",
    }


def _record_turn_analytics(
    db: Session,
    user_id: str,
    session_id: str,
    user_msg: TutorMessage,
    ai_msg: TutorMessage,
    *,
    request_id: str,
    input_kind: str,
    has_image: bool,
    has_voice: bool,
    visit_id: Optional[str],
    solved_real: bool,
) -> None:
    try:
        valid_visit = visit_id if (visit_id and visit_belongs_to_user(db, visit_id, user_id)) else None
        has_prev = False
        if solved_real:
            has_prev = analytics_events.previous_real_answer_exists(
                db, session_id, exclude_message_id=ai_msg.id
            )
        analytics_events.note_turn(
            db,
            user_id,
            session_id,
            user_msg,
            ai_msg,
            has_previous_answer=has_prev,
            record_question=True,
            has_image=has_image,
            has_voice=has_voice,
            meta_extra={
                "request_id": request_id,
                "input_kind": input_kind,
                **({"source": f"visit:{valid_visit[:24]}"} if valid_visit else {}),
            },
            commit=True,
        )
    except Exception:  # noqa: BLE001 - analytics must never fail a committed turn
        log.exception("tutor_dispatch: analytics failed request_id=%s", request_id)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass


def dispatch_turn(
    db: Session,
    user: User,
    req: TurnRequest,
    *,
    background_tasks=None,
    decide_fn: Optional[Callable] = None,
    reading_service=None,
    teaching_fn: Optional[Callable] = None,
    classify_fn: Optional[Callable] = None,
) -> Tuple[int, dict]:
    """Execute or replay one idempotent tutor turn and return ``(http_status, body)``."""
    _validate_request_basics(user, req)

    repo = TutorRepository(db)
    svc = TutorService(repo)
    ent = EntitlementService(db)
    p_hash = payload_hash_for(_payload_dict(req))

    # Detect controlled resume from waiting (manual_subject or switched expected_revision).
    existing = get_turn_for_owner(db, user.id, req.request_id)
    allow_waiting_update = bool(
        existing is not None
        and existing.status == "waiting"
        and (req.manual_subject or req.expected_revision is not None)
    )

    claim = claim_turn(
        db,
        user.id,
        req.request_id,
        p_hash,
        attachment_id=req.attachment_id,
        voice_id=req.voice_id,
        session_id=req.session_id,
        allow_waiting_update=allow_waiting_update,
    )
    if claim.outcome == "done":
        return 200, _done_payload(repo, claim.session, claim.user, claim.ai)
    if claim.outcome == "deleted":
        raise not_found("TURN_DELETED", "این گفتگو حذف شده است.")
    if claim.outcome == "processing":
        return 202, {"status": "processing", "request_id": claim.turn.request_id}
    if claim.outcome == "waiting":
        return 200, dict(claim.turn.waiting_payload or {"status": "needs_subject", "choices": []})

    turn = claim.turn
    charge: Optional[Charge] = None
    try:
        # Validate session/refs & media ownership (AFTER replay check so used media never blocks replay).
        session, correction_msg, active_rev = _validate_session_and_refs(repo, svc, user, req)
        attachment, voice = _validate_media_ownership(repo, user, req)

        clean_text = (req.text or "").strip()
        is_correction = bool(req.correction_of and correction_msg is not None)
        has_image = bool(attachment is not None and not is_correction)
        input_kind = "photo" if has_image else ("voice" if voice is not None else "text")

        # An open quiz claims the next text turn BEFORE greeting/router: the
        # student is answering, and routing the option through intent
        # classification or retrieval is exactly what must not happen. A
        # non-answer closes the quiz as skipped and continues as a normal turn
        # (same contract as the legacy message route).
        quiz_answer: Optional[dict] = None
        if not (has_image or is_correction or req.focus) and clean_text:
            if session is not None and session.subject_en != UNASSIGNED_SUBJECT:
                pending_quiz = svc._pending_quiz(session.id, revision=active_rev)
                if pending_quiz is not None:
                    index = svc._resolve_quiz_answer(pending_quiz, clean_text)
                    if index is None:
                        repo.set_quiz_status(pending_quiz.id, "skipped")
                    else:
                        quiz_answer = _quiz_answer_reply(svc, pending_quiz, index)

        # Model-classified turn routing for plain text. Runs BEFORE subject
        # routing and retrieval so chit-chat / follow-ups / off-subject asks
        # are handled by the LLM without touching the textbook corpus.
        intent_plan = None
        if quiz_answer is None and not (has_image or is_correction or req.focus):
            intent_plan = _classify_text_turn(
                svc, user, session, clean_text, active_rev, classify_fn)
            reply = _reply_without_retrieval(svc, user, session, intent_plan,
                                             clean_text)
            if reply is not None:
                return _persist_plain_turn(db, repo, user, session, turn,
                                           clean_text, reply, voice)

        # 1) Neutral photo read (or reuse cached reading from an earlier waiting state).
        photo_reading: Optional[PhotoReading] = None
        if has_image:
            if isinstance(turn.cached_reading, dict) and turn.cached_reading:
                photo_reading = parse_photo_reading(turn.cached_reading)
            else:
                reader = reading_service or _default_reading_service()
                try:
                    photo_reading = read_for_routing(
                        user, attachment, clean_text, reading_service=reader
                    )
                except ImageUnreadable as exc:
                    fail_turn(db, turn.id, "IMAGE_UNREADABLE")
                    raise APIError(422, "IMAGE_UNREADABLE", exc.message)

        # 2) Subject routing (session subject wins; otherwise manual override / Jev).
        routing_text = clean_text
        if photo_reading is not None:
            parts = [clean_text, photo_reading.reading] + [q.text for q in photo_reading.questions[:5]]
            routing_text = " ".join(p for p in parts if p).strip()

        if session is not None and session.subject_en != UNASSIGNED_SUBJECT:
            chosen_subject = session.subject
        else:
            decision = svc.choose_subject(
                user,
                routing_text,
                manual=req.manual_subject,
                current=None,
                decide_fn=decide_fn or _default_decide_fn,
            )
            if decision.kind != "selected" or not decision.subject:
                wait_payload = {
                    "status": decision.kind if decision.kind in ("needs_subject", "mismatch") else "needs_subject",
                    "choices": decision.choices,
                }
                mark_waiting(
                    db,
                    turn.id,
                    waiting_payload=wait_payload,
                    cached_reading=photo_reading.raw if photo_reading is not None else None,
                )
                return 200, wait_payload
            chosen_subject = decision.subject

        # A roadmap request on a new chat waited for the subject router to pick
        # the book it belongs to; acknowledge it now (no retrieval, no charge).
        if (intent_plan is not None
                and intent_plan.get("intent") == "roadmap_request"
                and (session is None or session.subject_en == UNASSIGNED_SUBJECT)):
            if session is None:
                session = svc.open_session(user, chosen_subject)
                active_rev = session_revision(session)
            else:
                switch_subject(db, user, session.id, chosen_subject, active_rev)
                active_rev = session_revision(session)
            if getattr(session, "primary_scope", None):
                scope = svc._primary_scope_for_session(user, session)
                reply = _primary_guard_reply(svc, scope, "roadmap_request", clean_text)
            else:
                reply = _roadmap_ack_reply(svc, chosen_subject, intent_plan, clean_text)
            return _persist_plain_turn(db, repo, user, session, turn,
                                       clean_text, reply, voice)

        # 3) For photos, strictly filter same-subject questions & respect explicit numbers.
        if has_image and photo_reading is not None:
            selected_questions = select_questions(photo_reading, clean_text, chosen_subject)
            if not selected_questions:
                choices = [s.subject for s in svc.subjects(user) if s.available and s.for_learner is not False]
                wait_payload = {
                    "status": "mismatch",
                    "choices": choices,
                    "current": chosen_subject,
                }
                mark_waiting(
                    db,
                    turn.id,
                    waiting_payload=wait_payload,
                    cached_reading=photo_reading.raw,
                )
                return 200, wait_payload
            questions = selected_questions
            reading_text = photo_reading.reading or None
        elif is_correction:
            prev_teaching = decode_teaching(getattr(correction_msg, "teaching", None))
            prev_reading = prev_teaching.reading if prev_teaching else ""
            reading_text = clean_text if clean_text else prev_reading
            questions = [question_from_text(clean_text, chosen_subject)]
        else:
            reading_text = None
            question_text = clean_text
            if (intent_plan is not None
                    and intent_plan.get("intent") in ("rag_question", "book_overview")):
                # the router's standalone rewrite resolves «ساده‌ترش کن» /
                # «یک مثال دیگه» into a self-contained textbook query; a
                # book_overview whose outline has no descriptive titles falls
                # through to this grounded path with the same rewrite
                question_text = (str(intent_plan.get("standalone_query") or "").strip()
                                 or clean_text)
            questions = [question_from_text(question_text, chosen_subject)]

        # 4) Upfront credit reservation BEFORE session creation or LLM generation.
        feature_key = billing_features.TUTOR_IMAGE_READ if has_image else billing_features.TUTOR_MESSAGE
        charge_ref = next_charge_ref(turn)
        charge = ent.acquire_charge(user.id, feature_key, ref=charge_ref)
        record_charge(db, turn.id, feature_key, charge.ref, charge.day)

        # 5) Open/create session ONLY after routing + credit reserve succeed.
        if session is None:
            session = svc.open_session(user, chosen_subject)
            active_rev = session_revision(session)
        elif session.subject_en == UNASSIGNED_SUBJECT:
            switch_subject(db, user, session.id, chosen_subject, active_rev)
            active_rev = session_revision(session)

        scope_key = memory_scope_key(session.id, active_rev or 0)
        history = svc.memory.recent(scope_key, 8)
        notes = svc.memory.recall(scope_key, clean_text, 8) if clean_text else []

        # 6) Direction by the router's intent: follow-ups answer from history
        # (no retrieval), quiz requests build one MCQ; only a real textbook
        # question reaches the strictly grounded TeachingV1 generator.
        intent = (intent_plan or {}).get("intent")
        plain = quiz_answer
        if plain is None and intent == "book_overview":
            plain = _book_overview_reply(svc, user, session, intent_plan)
        if (plain is None and intent == "rag_question"
                and getattr(session, "primary_scope", None)
                and (intent_plan or {}).get("answer_style") == "chat"):
            plain = _primary_chat_answer_reply(
                svc, user, session, intent_plan, clean_text, history, notes)
        if plain is None and intent == "followup":
            plain = _followup_reply(svc, user, session, intent_plan, clean_text,
                                    history, notes)
        elif plain is None and intent == "quiz_request":
            plain = _quiz_reply(svc, user, session, intent_plan)

        if plain is not None:
            ai_text = plain.get("text") or "پاسخی در کتاب درسی یافت نشد."
            grounding_status = plain.get("grounding_status")
            answer_meta = plain.get("answer_meta")
            evidence = plain.get("evidence") or {"sources": []}
            next_actions = plain.get("next_actions") or []
            teaching_payload = None
            quiz_payload = plain.get("quiz")
            solved_real = (grounding_status not in _NON_BILLABLE_STATUSES
                           and bool(str(ai_text).strip()))
        else:
            # Strictly grounded TeachingV1 generation (no ungrounded direct fallback).
            gen_fn = teaching_fn or _default_teaching_fn
            mode = "correction" if is_correction else ("photo_teaching" if has_image else "teaching_v1")
            bundle = gen_fn(
                user=user,
                session=session,
                questions=questions,
                focus=req.focus,
                reading_text=reading_text,
                history=history,
                notes=notes,
                rag=svc.rag,
                mode=mode,
            )
            solved_real = has_solved_teaching_card(bundle.teaching)
            ai_text = fallback_text(bundle.teaching) or "پاسخی در کتاب درسی یافت نشد."
            grounding_status = bundle.grounding_status
            answer_meta = bundle.answer_meta
            evidence = bundle.evidence
            next_actions = bundle.next_actions
            teaching_payload = encode_teaching(bundle.teaching)
            quiz_payload = None

        # 7) Atomic commit: user_msg + ai_msg + media claim + turn receipt done.
        user_msg = repo.add_message(
            session_id=session.id,
            author="user",
            text=clean_text,
            subject_at_send=session.subject,
            subject_revision=active_rev,
            commit=False,
        )
        if has_image and attachment is not None:
            if not repo.claim_attachment(attachment.id, user.id, user_msg.id, commit=False):
                db.rollback()
                raise APIError(409, "ATTACHMENT_ALREADY_USED", "این تصویر قبلاً ارسال شده است.")
        if voice is not None:
            if not repo.claim_voice(voice.id, user.id, user_msg.id, commit=False):
                db.rollback()
                raise APIError(409, "VOICE_ALREADY_USED", "این فایل صوتی قبلاً ارسال شده است.")
        ai_msg = repo.add_message(
            session_id=session.id,
            author="ai",
            text=ai_text,
            grounding_status=grounding_status,
            answer_meta=answer_meta,
            evidence=evidence,
            next_actions=next_actions,
            teaching=teaching_payload,
            quiz=quiz_payload,
            quiz_status=(
                (plain.get("quiz_status") if plain is not None else None)
                or ("asked" if quiz_payload else None)
            ),
            subject_at_send=session.subject,
            subject_revision=active_rev,
            commit=False,
        )
        complete_turn(db, turn.id, user_msg, ai_msg, session_id=session.id, commit=True)

        # 8) If answer is completely ungrounded/blocked, release the reserved charge.
        if not solved_real and charge is not None:
            ent.release(user.id, charge)

        # 9) Best-effort idempotent post-commit hooks.
        try:
            svc._ensure_title(session, clean_text or reading_text or session.subject, background_tasks)
        except Exception:  # noqa: BLE001
            log.exception("tutor_dispatch: title hook failed")
        try:
            svc._remember_pair(session.id, clean_text, ai_text, revision=active_rev)
        except Exception:  # noqa: BLE001
            log.exception("tutor_dispatch: memory hook failed")

        _record_turn_analytics(
            db,
            user.id,
            session.id,
            user_msg,
            ai_msg,
            request_id=turn.request_id,
            input_kind=input_kind,
            has_image=has_image,
            has_voice=bool(voice is not None),
            visit_id=req.visit_id,
            solved_real=solved_real,
        )
        return 200, _done_payload(repo, session, user_msg, ai_msg)
    except APIError as exc:
        db.rollback()
        if charge is not None:
            ent.release(user.id, charge)
        if exc.code != "IMAGE_UNREADABLE":
            fail_turn(db, turn.id, exc.code)
        raise
    except Exception:
        db.rollback()
        if charge is not None:
            ent.release(user.id, charge)
        fail_turn(db, turn.id, "TURN_FAILED")
        raise
