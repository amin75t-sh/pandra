#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the subject-scoped AI Tutor: /api/app/tutor.

Every endpoint is authenticated (get_current_user) and ownership-scoped: a
session and its messages are only reachable by the user who owns them. The route
layer never calls the AI provider directly — it delegates to TutorService, which
delegates grounded answering to the TutorRagService boundary.
"""
import json
import logging
import os
from typing import Optional
from uuid import UUID, uuid4
from urllib.error import URLError

from fastapi import (APIRouter, BackgroundTasks, Depends, File, Form, HTTPException,
                     Query, Request, Response, UploadFile)
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from backend.app.database import SessionLocal, get_db
from backend.app.errors import (USER_MESSAGES, bad_request, llm_error, retriever_error,
                                rate_limited, APIError)
from backend.app.api.routes.auth import get_current_user
from backend.app.api.routes.billing_gate import entitlements, gate
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.billing import features as billing_features
from backend.app.services.billing import windows as billing_windows
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.services.progress_service import ProgressService
from backend.app.services import attachment_store, voice_store
from backend.app.services.image_reading_service import ImageUnreadable
from backend.app.services.roadmap_suggestion_service import RoadmapSuggestionService
from backend.app.services.tutor_service import TutorService
from backend.app.services.analytics import events as analytics_events
from backend.app.schemas.tutor import (
    SubjectsResponse, SessionsResponse, ChatSession, CreateSessionRequest,
    SwitchSubjectRequest, MessagesResponse, PostMessageRequest, PostMessageResponse,
    UploadResponse, VoiceUploadResponse)
from backend.app.schemas.tutor_turn import TurnRequest
from backend.app.services.tutor_dispatch import dispatch_turn, read_turn_status
from backend.app.services.tutor_scope import switch_subject
from ai.rag.clients import AnswerIncomplete, RateLimitError
from ai.rag.vision import VisionError

log = logging.getLogger("tutor")
router = APIRouter(prefix="/api/app/tutor", tags=["tutor"])

_RATE_LIMIT_MSG = ("سرویس هوش مصنوعی موقتاً شلوغ است (خطای ۴۲۹). چند لحظه صبر کنید و "
                   "دوباره تلاش کنید.")


def _incomplete(e: AnswerIncomplete) -> APIError:
    """A cut answer (RAG-005) on the plain routes: 502 with fixed copy, nothing
    persisted (the service raises before saving) and nothing charged (these
    routes consume only after a successful call)."""
    log.warning("tutor answer incomplete: %s", e)
    return APIError(502, "INCOMPLETE_ANSWER", e.user_message)


def _service(db: Session) -> TutorService:
    return TutorService(TutorRepository(db))


def _analytics_error(db: Session, user_id: str, session_id: str | None,
                     code: str) -> None:
    """Record a failed send. Analytics must never change the learner's response."""
    try:
        analytics_events.record_event(
            db, user_id, "send_error", session_id=session_id,
            meta={"error_code": code}, commit=True)
    except Exception:  # noqa: BLE001
        log.exception("analytics: send_error did not record")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass


def _analytics_attempt(db: Session, user_id: str, session_id: str | None) -> None:
    try:
        analytics_events.record_event(
            db, user_id, "send_attempt", session_id=session_id,
            meta={"channel": "api"}, commit=True)
    except Exception:  # noqa: BLE001
        log.exception("analytics: send_attempt did not record")


def _analytics_turn(db: Session, user_id: str, session_id: str, user_msg,
                    ai_msg, *, has_image: bool = False, has_voice: bool = False,
                    record_question: bool = True) -> None:
    try:
        ai_id = getattr(ai_msg, "id", None) if not isinstance(ai_msg, dict) \
            else ai_msg.get("id")
        has_prev = analytics_events.previous_real_answer_exists(
            db, session_id, exclude_message_id=ai_id)
        analytics_events.note_turn(
            db, user_id, session_id, user_msg, ai_msg,
            has_previous_answer=has_prev, record_question=record_question,
            has_image=has_image, has_voice=has_voice, commit=True)
    except Exception:  # noqa: BLE001
        log.exception("analytics: turn events did not record")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass


# ---- 1. subjects ------------------------------------------------------------
@router.get("/subjects", response_model=SubjectsResponse)
def list_subjects(user=Depends(get_current_user), db: Session = Depends(get_db)):
    return SubjectsResponse(subjects=_service(db).subjects(user))


# ---- 2. list sessions (history) ---------------------------------------------
@router.get("/sessions", response_model=SessionsResponse)
def list_sessions(subject: str | None = None, q: str | None = None,
                  limit: int = 50, offset: int = 0,
                  user=Depends(get_current_user), db: Session = Depends(get_db)):
    """The user's conversations, newest-used first. `subject` filters to one
    subject, `q` searches titles and message text."""
    return SessionsResponse(sessions=_service(db).list_sessions(
        user, subject=subject, q=q, limit=max(1, min(limit, 100)),
        offset=max(offset, 0)))


# ---- 3. open a conversation (reuse the newest empty one, else create) --------
@router.post("/sessions", response_model=ChatSession)
def create_session(req: CreateSessionRequest, user=Depends(get_current_user),
                   db: Session = Depends(get_db)):
    svc = _service(db)
    session = svc.open_session(user, req.subject)
    try:
        analytics_events.record_event(
            db, user.id, "subject_selected", session_id=session.id,
            meta={"source": "api"}, commit=True)
    except Exception:  # noqa: BLE001
        log.exception("analytics: subject_selected did not record")
    return svc.session_out(session)


# ---- 3b. delete a conversation (204 is safe for the client: apiFetch reads
#          res.text(), and parseBody returns null for an empty body) ---------
@router.patch("/sessions/{session_id}/subject", response_model=ChatSession)
def patch_session_subject(
    session_id: str,
    req: SwitchSubjectRequest,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Explicitly switch a conversation's subject at a revision boundary."""
    return switch_subject(
        db,
        user,
        session_id,
        req.subject,
        req.expected_revision,
    )


@router.post("/turns")
def post_turn(
    req: TurnRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Idempotent chat-first turn endpoint.

    Returns JSON by default. When ``Accept: text/event-stream`` is sent for a
    text turn, streams validated ``status`` + ``done`` frames ONLY after
    grounding validation finishes (never raw unvalidated tokens).
    """
    from fastapi.responses import JSONResponse
    accept = (request.headers.get("accept") or "").lower()
    wants_sse = "text/event-stream" in accept and not req.attachment_id
    status_code, body = dispatch_turn(
        db,
        user,
        req,
        background_tasks=background_tasks,
    )
    if wants_sse and status_code == 200 and body.get("status") == "done":
        def _sse():
            yield f"event: status\ndata: {json.dumps({'phase': 'validated'}, ensure_ascii=False)}\n\n"
            yield f"event: done\ndata: {json.dumps(body, ensure_ascii=False)}\n\n"

        return StreamingResponse(_sse(), media_type="text/event-stream")
    return JSONResponse(status_code=status_code, content=body)


@router.get("/turns/{request_id}")
def get_turn(
    request_id: UUID,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Owner-only receipt status/replay endpoint."""
    from fastapi.responses import JSONResponse
    status_code, body = read_turn_status(db, user, request_id)
    return JSONResponse(status_code=status_code, content=body)


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: str, user=Depends(get_current_user),
                   db: Session = Depends(get_db)):
    _service(db).delete_session(user, session_id)
    return Response(status_code=204)


# ---- 4. session messages ----------------------------------------------------
@router.get("/sessions/{session_id}/messages", response_model=MessagesResponse)
def get_messages(session_id: str, user=Depends(get_current_user),
                 db: Session = Depends(get_db)):
    return MessagesResponse(messages=_service(db).list_messages(user, session_id))


# Guard/refusal statuses where the tutor delivered no real educational answer:
# the upfront bamboo reservation is released so a learner is never charged for
# «در کتاب پیدا نشد», a wrong-subject redirect, or a greeting/unrelated reply.
_NON_BILLABLE_GROUNDING_STATUSES = frozenset({
    "insufficient", "quiz_unavailable", "off_subject", "unrelated", "clarify",
})


def _grounding_status_of(ai_msg) -> str:
    meta = getattr(ai_msg, "answer_meta", None)
    if meta is not None:
        return getattr(meta, "grounding_status", "") or ""
    if isinstance(ai_msg, dict):
        meta_dict = ai_msg.get("answer_meta") or {}
        if isinstance(meta_dict, dict):
            return meta_dict.get("grounding_status") or ""
    return ""


# ---- 5. send a message ------------------------------------------------------
@router.post("/sessions/{session_id}/messages", response_model=PostMessageResponse)
def post_message(session_id: str, req: PostMessageRequest,
                 background_tasks: BackgroundTasks,
                 user=Depends(get_current_user), db: Session = Depends(get_db),
                 billing: EntitlementService = Depends(entitlements)):
    # HANDLER_RESOLVED: an attachment makes this an image read, not a chat
    # turn — the key depends on the request body, so it cannot live in the
    # static ROUTE_GATING map and gate() cannot be used here (it only takes a
    # static key). Resolve once, reuse for both the check and the charge.
    feature = (billing_features.TUTOR_IMAGE_READ if req.attachment_id
              else billing_features.TUTOR_MESSAGE)
    svc = _service(db)
    # Ownership + primary scope are validated BEFORE reserving credit, so a
    # disabled/mismatched scope never charges the learner.
    svc.validate_session_access(user, session_id)
    _analytics_attempt(db, user.id, session_id)
    # Charged before the answer is generated (and saved), refunded if it
    # fails: checking first and charging after let concurrent requests all
    # get an answer for one unit.
    with billing.reserve(user.id, feature) as charge:
        try:
            user_msg, ai_msg = svc.post_message(
                user, session_id, req.text, attachment_id=req.attachment_id,
                voice_id=req.voice_id, background_tasks=background_tasks)
        except RateLimitError:
            _analytics_error(db, user.id, session_id, "RATE_LIMITED")
            raise rate_limited(_RATE_LIMIT_MSG)
        except AnswerIncomplete as e:
            _analytics_error(db, user.id, session_id, "INCOMPLETE_ANSWER")
            raise _incomplete(e)
        except URLError as e:
            _analytics_error(db, user.id, session_id, "RETRIEVER_UNAVAILABLE")
            raise retriever_error(f"retriever/LLM provider unreachable: {e}")
        except ImageUnreadable as e:
            _analytics_error(db, user.id, session_id, "IMAGE_UNREADABLE")
            raise HTTPException(status_code=422,
                                detail={"code": "IMAGE_UNREADABLE", "message": e.message})
        except VisionError as e:
            _analytics_error(db, user.id, session_id, "VISION_ERROR")
            raise llm_error(f"vision read failed: {e}",
                            user_message="خواندن تصویر ناموفق بود. لطفاً دوباره تلاش کنید.")
        except (ValueError, TypeError) as e:
            _analytics_error(db, user.id, session_id, "GENERATION_FAILED")
            raise llm_error(f"tutor answer generation failed: {e}")
        if (feature == billing_features.TUTOR_MESSAGE
                and _grounding_status_of(ai_msg) in _NON_BILLABLE_GROUNDING_STATUSES):
            billing.release(user.id, charge)
    _analytics_turn(db, user.id, session_id, user_msg, ai_msg,
                    has_image=bool(req.attachment_id),
                    has_voice=bool(req.voice_id))
    _record_learning_day(db, user.id)
    return PostMessageResponse(user=user_msg, ai=ai_msg)


# ---- 6b. confirm / correct an image reading ----------------------------------
@router.post("/sessions/{session_id}/messages/{message_id}/confirm-reading",
             response_model=PostMessageResponse)
def confirm_reading(session_id: str, message_id: str,
                    background_tasks: BackgroundTasks,
                    user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Confirm an image reading and get the grounded answer built from it.

    NOT streamed — it mirrors `post_message`, not `post_message_stream`.
    Images stay off the streaming path deliberately.
    """
    svc = _service(db)
    try:
        user_msg, ai_msg = svc.confirm_reading(
            user, session_id, message_id, background_tasks=background_tasks)
    except RateLimitError:
        _analytics_error(db, user.id, session_id, "RATE_LIMITED")
        raise rate_limited(_RATE_LIMIT_MSG)
    except AnswerIncomplete as e:
        _analytics_error(db, user.id, session_id, "INCOMPLETE_ANSWER")
        raise _incomplete(e)
    except URLError as e:
        _analytics_error(db, user.id, session_id, "RETRIEVER_UNAVAILABLE")
        raise retriever_error(f"retriever/LLM provider unreachable: {e}")
    except (ValueError, TypeError) as e:
        _analytics_error(db, user.id, session_id, "GENERATION_FAILED")
        raise llm_error(f"tutor answer generation failed: {e}")
    _analytics_turn(db, user.id, session_id, user_msg, ai_msg,
                    has_image=True, record_question=False)
    return PostMessageResponse(user=user_msg, ai=ai_msg)


@router.post("/sessions/{session_id}/messages/{message_id}/skip-reading")
def skip_reading(session_id: str, message_id: str,
                 user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Drop a pending image reading without answering from it."""
    try:
        _service(db).skip_reading(user, session_id, message_id)
    except (ValueError, TypeError) as e:
        # Same mapping confirm_reading uses for the identical "reading not
        # found" failure — a bad or foreign message_id must not 500.
        raise llm_error(f"tutor answer generation failed: {e}")
    return {"status": "skipped"}


# ---- 7. roadmap suggestion accept / decline -------------------------------
def _build_roadmap_and_refund_on_failure(build_svc: RoadmapSuggestionService,
                                         message_id: str, user_id: str,
                                         title: str, subject: str,
                                         charge_day, charge_ref: Optional[str] = None) -> None:
    """BackgroundTasks entry point for the accepted-roadmap build.

    The unit was charged when the build was queued (see `accept_roadmap`
    below), not when it completes, so a build that later fails must give it
    back. `_build_roadmap` swallows its own exception — it marks the message
    'failed' rather than raising — so the only way to know whether to refund
    is to re-read the persisted status afterward, in a fresh session: the
    request's session (and the `EntitlementService` bound to it) is long gone
    by the time a background task runs, the same reason the worker's refund
    lives in the worker and not in the route. Wrapped the same way: a refund
    must never turn a failed build into a crashed background task.

    `charge_day` is captured by the caller at `consume` time, in the request
    handler, and closed over here — not recomputed as "today" once this
    background task finally runs. `_build_roadmap` makes an LLM call with no
    visible timeout, so a build straddling local midnight is entirely
    plausible; re-deriving the day here would under-refund the day that was
    actually charged and could decrement a new day's counter the learner has
    already earned legitimate usage on.

    `charge_ref` is the ref `accept_roadmap` charged with; it is what sends a
    bamboo charge back to bamboo."""
    build_svc._build_roadmap(message_id, user_id, title, subject)
    db = SessionLocal()
    try:
        message = TutorRepository(db).get_message(message_id)
        if message is not None and message.roadmap_suggestion_status == "failed":
            EntitlementService(db).refund(user_id, billing_features.ROADMAP_GENERATE,
                                          day=charge_day, ref=charge_ref)
            db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("billing: refund failed for roadmap build message=%s", message_id)
    finally:
        db.close()


@router.post("/sessions/{session_id}/messages/{message_id}/accept-roadmap")
def accept_roadmap(session_id: str, message_id: str,
                   background_tasks: BackgroundTasks, request: Request,
                   user=Depends(gate(billing_features.ROADMAP_GENERATE)),
                   db: Session = Depends(get_db),
                   billing: EntitlementService = Depends(entitlements)):
    """Accept a roadmap suggestion: flip status to accepted and kick off the
    background two-phase build. Returns 200 immediately."""
    svc = _service(db)
    # Charged before the status flips to "accepted", and given back if the
    # flip is refused (another accept won, or it is no longer acceptable).
    # Charging after the flip left a refused charge with the message stuck
    # in "accepted", which can never be accepted again. Per attempt, not per
    # message: a suggestion whose build failed can be accepted again, and a
    # message-derived ref would then collide.
    with billing.reserve(user.id, billing_features.ROADMAP_GENERATE,
                         ref=f"accept-roadmap:{uuid4()}") as charge:
        title, subject, mid = svc.accept_roadmap_suggestion(user, session_id, message_id)
    # The delayed-push queue rides into the background build so it can arm the
    # "roadmap ready" nudge once the notification row is committed.
    build_svc = RoadmapSuggestionService(
        TutorRepository(db),
        rq_queue=getattr(request.app.state, "notification_queue", None))
    # The charge's own day and ref are closed over by the background task
    # rather than recomputed once it finally runs — see
    # _build_roadmap_and_refund_on_failure's docstring. A build that later
    # fails is refunded there once it's done.
    background_tasks.add_task(
        _build_roadmap_and_refund_on_failure, build_svc, mid, user.id, title, subject,
        charge.day, charge.ref)
    return {"status": "accepted"}


@router.post("/sessions/{session_id}/messages/{message_id}/decline-roadmap")
def decline_roadmap(session_id: str, message_id: str,
                    user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Decline a roadmap suggestion (terminal)."""
    svc = _service(db)
    svc.decline_roadmap_suggestion(user, session_id, message_id)
    return {"status": "declined"}


# ---- 6. send a message (streamed, SSE) --------------------------------------
def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _record_learning_day(db: Session, user_id: str) -> None:
    """Asking the tutor counts as a day of study for the streak (no XP: a
    product ruling). Uses the request's session, which the stream keeps
    using until it ends. Never allowed to break the answer that triggered it."""
    try:
        ProgressService(ProgressRepository(db)).record_activity(user_id)
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("progress: recording a tutor learning day failed")


def _stream_message(gen, on_error=None, on_success=None, on_non_billable=None,
                    on_done=None):
    """Wrap the service's semantic events as SSE; map provider failures to a
    terminal `error` event (nothing was persisted).

    `on_error` runs once, before that terminal frame. The route uses it to refund
    the unit it charged up front: every `error` frame means the turn delivered
    and saved nothing. A client that disconnects mid-stream raises GeneratorExit,
    which is not caught here, so an abandoned stream stays charged.

    `on_non_billable` runs after a clean `done` frame whose grounding_status is
    a guard refusal / insufficient-context reply, returning the upfront unit."""
    done_status = ""
    done_payload = None
    try:
        for ev in gen:
            event_name = ev.pop("event")
            if event_name == "done":
                done_status = _grounding_status_of(ev.get("ai"))
                done_payload = ev
            yield _sse(event_name, ev)
        if done_status in _NON_BILLABLE_GROUNDING_STATUSES and on_non_billable is not None:
            try:
                on_non_billable()
            except Exception:  # noqa: BLE001 - a failed refund must not break the stream
                log.exception("billing: refund after non-billable tutor stream did not apply")
        if on_done is not None and done_payload is not None:
            try:
                on_done(done_payload)
            except Exception:  # noqa: BLE001 - analytics must not break the stream
                log.exception("analytics: stream done events did not record")
        if on_success is not None:
            on_success()
        return
    except RateLimitError:
        frame = {"code": "RATE_LIMITED", "message": _RATE_LIMIT_MSG}
    except AnswerIncomplete as e:
        # The half answer was already on screen; the frontend drops it on
        # `error` and hands the learner their text back to resend. Nothing was
        # persisted — TutorService saves only after the stream finished.
        log.warning("tutor stream incomplete: %s", e)
        frame = {"code": "INCOMPLETE_ANSWER", "message": e.user_message}
    except URLError as e:
        log.warning("tutor stream: retriever/provider unreachable: %s", e)
        frame = {"code": "RETRIEVER_UNAVAILABLE",
                 "message": USER_MESSAGES["RETRIEVER_UNAVAILABLE"]}
    except APIError as e:
        frame = {"code": e.code, "message": e.message}
    except Exception as e:  # noqa: BLE001
        log.exception("tutor stream unexpected error")
        frame = {"code": "INTERNAL", "message": USER_MESSAGES["INTERNAL"]}
    if on_error is not None:
        try:
            on_error()
        except Exception:  # noqa: BLE001 - a failed refund must not eat the error frame
            log.exception("billing: refund after failed tutor stream did not apply")
    yield _sse("error", frame)


@router.post("/sessions/{session_id}/messages/stream")
def post_message_stream(session_id: str, req: PostMessageRequest,
                        background_tasks: BackgroundTasks,
                        user=Depends(get_current_user), db: Session = Depends(get_db),
                        billing: EntitlementService = Depends(entitlements)):
    # Images never go through the streaming path: a reading is short
    # structured JSON with nothing to stream token-by-token, and the pending
    # card is returned by the non-streaming endpoint. Reject explicitly rather
    # than silently ignoring `attachment_id` and streaming an answer to
    # whatever `text` happens to be (which the widened PostMessageRequest lets
    # through empty when an attachment is present).
    if req.attachment_id:
        raise bad_request("ارسال عکس در حالت جاری‌سازی پیام پشتیبانی نمی‌شود.",
                          {"field": "attachment_id"})
    # Scope/ownership before charging: a primary mismatch is a plain error,
    # never a billed turn.
    _service(db).validate_session_access(user, session_id)
    # Charge BEFORE the stream opens, not after: once StreamingResponse is
    # returned, the only channel left is an SSE error frame, which the
    # frontend's manual reader never sees as a normal error response. A spent
    # quota must come back as a plain JSON 402 here, before generation starts.
    charge_ref = f"tutor-stream:{uuid4()}"
    # Captured once and charged on: a stream that fails after local midnight
    # must refund the day it was charged on (see EntitlementService.refund).
    charge_day = billing_windows.tehran_today()
    _analytics_attempt(db, user.id, session_id)
    billing.consume(user.id, billing_features.TUTOR_MESSAGE, ref=charge_ref,
                    day=charge_day)
    gen = _service(db).post_message_stream(
        user, session_id, req.text, voice_id=req.voice_id,
        background_tasks=background_tasks)

    def _refund():
        billing.refund(user.id, billing_features.TUTOR_MESSAGE, day=charge_day,
                       ref=charge_ref)

    def _on_error():
        _analytics_error(db, user.id, session_id, "STREAM_ERROR")
        _refund()

    def _on_done(payload: dict):
        _analytics_turn(db, user.id, session_id, payload.get("user"),
                        payload.get("ai"), has_voice=bool(req.voice_id))

    return StreamingResponse(_stream_message(gen, on_error=_on_error,
                                             on_non_billable=_refund,
                                             on_done=_on_done,
                                             on_success=lambda: _record_learning_day(db, user.id)),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---- 8. upload an image ------------------------------------------------------
@router.post("/uploads", response_model=UploadResponse)
def upload_image(file: UploadFile = File(...),
                 user=Depends(gate(billing_features.TUTOR_IMAGE_READ)),
                 db: Session = Depends(get_db)):
    """Store one image and hand back a short-lived signed URL for it. The row is
    unlinked until a message actually uses it; the sweep collects the rest.

    CheckOnly: `gate()` only checks the plan/quota, it never charges — the
    unit is spent when the image is actually read (see `post_message`'s
    attachment_id branch), so a learner who uploads and changes their mind
    pays nothing. There is deliberately no `EntitlementService.consume` call
    anywhere in this function.
    """
    raw = file.file.read()
    try:
        meta = attachment_store.save_upload(user.id, raw)
    except attachment_store.UploadRejected as e:
        raise HTTPException(status_code=400,
                            detail={"code": "UPLOAD_REJECTED", "message": e.message})
    TutorRepository(db).add_attachment(user_id=user.id, meta=meta)
    return UploadResponse(attachment_id=meta["id"],
                          url=attachment_store.signed_path(meta["id"]),
                          width=meta["width"], height=meta["height"])


# ---- 9. serve an image (signature IS the auth: <img> sends no headers) --------
@router.get("/attachments/{attachment_id}")
def serve_attachment(attachment_id: str, exp: str | None = Query(default=None),
                     sig: str | None = Query(default=None)):
    # exp/sig are optional at the parameter level on purpose: a request missing
    # either must fail verify() into our own 403, not FastAPI's global 400
    # RequestValidationError handler (see main.py) — the accepted rejection
    # codes for this endpoint are 403/404, nothing else.
    if not attachment_store.verify(attachment_id, exp, sig):
        raise HTTPException(status_code=403,
                            detail={"code": "BAD_SIGNATURE",
                                    "message": "لینک تصویر منقضی شده است."})
    path = attachment_store.path_for(attachment_id)
    if not os.path.exists(path):
        raise HTTPException(status_code=404,
                            detail={"code": "NOT_FOUND", "message": "تصویر یافت نشد."})
    return FileResponse(path, media_type="image/jpeg")


# ---- 10. upload & serve a voice message --------------------------------------
@router.post("/voices", response_model=VoiceUploadResponse)
def upload_voice(file: UploadFile = File(...),
                 duration_ms: int = Form(0),
                 waveform: str | None = Form(default=None),
                 user=Depends(gate(billing_features.TUTOR_MESSAGE)),
                 db: Session = Depends(get_db)):
    """Store one compressed voice clip and return a signed playback URL.

    CheckOnly: `gate()` verifies message entitlement without charging — the
    charge happens when the transcribed message is actually posted.
    """
    raw = file.file.read()
    bars = voice_store.parse_waveform(waveform)
    try:
        meta = voice_store.save_upload(user.id, raw, duration_ms=duration_ms,
                                       waveform=bars)
    except voice_store.VoiceRejected as e:
        raise HTTPException(status_code=400,
                            detail={"code": "UPLOAD_REJECTED", "message": e.message})
    TutorRepository(db).add_voice(user_id=user.id, meta=meta)
    return VoiceUploadResponse(
        voice_id=meta["id"],
        url=voice_store.signed_path(meta["id"]),
        duration_ms=meta["duration_ms"],
        waveform=meta["waveform"],
    )


@router.get("/voices/{voice_id}")
def serve_voice(voice_id: str, exp: str | None = Query(default=None),
                sig: str | None = Query(default=None),
                db: Session = Depends(get_db)):
    if not voice_store.verify(voice_id, exp, sig):
        raise HTTPException(status_code=403,
                            detail={"code": "BAD_SIGNATURE",
                                    "message": "لینک فایل صوتی منقضی شده است."})
    voice = TutorRepository(db).get_voice(voice_id)
    if voice is None:
        raise HTTPException(status_code=404,
                            detail={"code": "NOT_FOUND", "message": "فایل صوتی یافت نشد."})
    path = voice_store.path_for(voice.id, voice.ext)
    if not os.path.exists(path):
        raise HTTPException(status_code=404,
                            detail={"code": "NOT_FOUND", "message": "فایل صوتی یافت نشد."})
    return FileResponse(path, media_type=voice.mime)


# ---- 11. authenticated primary textbook figure -------------------------------
@router.get("/primary-figures/{release_id}/{figure_id}")
def get_primary_figure(release_id: str, figure_id: str,
                       user=Depends(get_current_user)):
    """Serve an approved Primary V2 figure image to the current learner only.

    The path is never built from a client-supplied file path: figure ids come
    from the sealed release manifest and are validated as a single safe segment.
    """
    import re
    from pathlib import Path
    from backend.app.config import settings
    from backend.app.services.primary.access import (
        PrimaryDomainError, SUBJECT_SUFFIX, primary_grade_of, resolve_scope,
        user_allowed,
    )
    from ai.primary.paths import PathEscapeError, safe_join
    from ai.primary.release import open_release

    safe_segment = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
    if not safe_segment.match(release_id or "") or not safe_segment.match(figure_id or ""):
        raise HTTPException(status_code=404,
                            detail={"code": "FIGURE_NOT_FOUND", "message": "شکل یافت نشد."})
    if not settings.PRIMARY_V2_ENABLED or release_id != settings.PRIMARY_V2_RELEASE:
        raise HTTPException(status_code=404,
                            detail={"code": "FIGURE_NOT_FOUND", "message": "شکل یافت نشد."})
    if primary_grade_of(user) is None or not user_allowed(user, settings):
        raise HTTPException(status_code=404,
                            detail={"code": "FIGURE_NOT_FOUND", "message": "شکل یافت نشد."})
    root = settings.PRIMARY_V2_OUTPUT_ROOT or ""
    try:
        release = open_release(
            release_id, root=Path(root) if root.strip() else None)
        figure = release.figure(figure_id)
    except Exception:  # noqa: BLE001 -- never leak filesystem errors
        raise HTTPException(status_code=404,
                            detail={"code": "FIGURE_NOT_FOUND", "message": "شکل یافت نشد."})
    if figure is None:
        raise HTTPException(status_code=404,
                            detail={"code": "FIGURE_NOT_FOUND", "message": "شکل یافت نشد."})
    if figure.get("review_status") == "needs_review":
        raise HTTPException(status_code=404,
                            detail={"code": "FIGURE_NOT_APPROVED", "message": "شکل تأیید نشده است."})
    book_code = str(figure.get("book_id") or "")
    suffix_to_subject = {v: k for k, v in SUBJECT_SUFFIX.items()}
    code3 = book_code.rsplit("_", 1)[-1] if book_code.startswith("primary_1405_") else ""
    subject = suffix_to_subject.get(code3[-2:]) if len(code3) == 3 else None
    if subject is None:
        raise HTTPException(status_code=404,
                            detail={"code": "FIGURE_NOT_FOUND", "message": "شکل یافت نشد."})
    try:
        scope = resolve_scope(user, subject)
    except PrimaryDomainError:
        raise HTTPException(status_code=404,
                            detail={"code": "FIGURE_NOT_FOUND", "message": "شکل یافت نشد."})
    if scope is None or scope.release_id != release_id or scope.book_id != book_code:
        raise HTTPException(status_code=404,
                            detail={"code": "FIGURE_NOT_FOUND", "message": "شکل یافت نشد."})
    try:
        asset = safe_join(release.path / "figures", f"{figure_id}.png")
    except PathEscapeError:
        raise HTTPException(status_code=404,
                            detail={"code": "FIGURE_NOT_FOUND", "message": "شکل یافت نشد."})
    if not asset.exists() or not asset.is_file():
        raise HTTPException(status_code=404,
                            detail={"code": "FIGURE_ASSET_MISSING", "message": "فایل شکل یافت نشد."})
    return FileResponse(str(asset), media_type="image/png",
                        headers={"Cache-Control": "private, no-store"})
