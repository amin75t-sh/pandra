#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the Roadmap Module: /api/roadmaps."""
import json
import logging
from contextlib import nullcontext
from urllib.error import URLError
from uuid import uuid4
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.api.routes.auth import get_optional_user, get_current_user
from backend.app.api.routes.billing_gate import entitlements, gate
from backend.app.services.billing.entitlement_service import Charge, EntitlementService
from backend.app.services.billing import windows as billing_windows
from backend.app.services.billing import features as billing_features
from backend.app.services.learning_reward_service import LearningRewardService
from backend.app.schemas.progress import (
    QuizAnswerRequest, QuizAnswerResponse, LessonCompleteResponse)
from backend.app.errors import (APIError, not_found, llm_error, retriever_error,
                                 bad_request, rate_limited, unauthorized, forbidden)
from ai.rag.clients import RateLimitError
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.services.roadmap_planner_service import roadmap_planner_service
from backend.app.services.roadmap_lesson_service import RoadmapLessonService
from backend.app.services.quiz_service import RoadmapQuizService
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
from backend.app.services.primary.access import primary_grade_of
from backend.app.services.primary.learning import PrimaryLearning
from backend.app.services.evidence_first_roadmap_service import EvidenceFirstRoadmapService
from backend.app.services import notification_dispatch
from backend.app.config import settings
from backend.app.schemas.roadmaps import (
    GenerateRoadmapRequest, GenerateLessonRequest, RagContextPreviewRequest,
    RoadmapResponse, RoadmapNodeResponse, RoadmapListItem, LessonResponse,
    RagContextResponse, DetectedScope, RoadmapStructureResponse,
    RoadmapStructureNodeOut, RoadmapRebuildResponse, QuizOutput)

from ai.rag.roadmap_planner import (
    book_index as planner_book_index, plan_roadmap_stream,
    plan_roadmap_structure, plan_node_detail, PlannerOutputError)

log = logging.getLogger("roadmaps")
router = APIRouter(prefix="/api/roadmaps", tags=["roadmaps"])


def _attach_primary_scope(user, req):
    """Fixed primary scope for an authenticated primary learner (before reserve)."""
    selected_book = getattr(req, "selected_book", None)
    if user is not None and primary_grade_of(user) is not None:
        scope = PrimaryLearning(user=user).scope_for_request(user, req)
        # Internal attribute only; never a public request field the client can spoof.
        object.__setattr__(req, "_primary_scope", scope.to_dict())
        req.selected_book = scope.book_id
        req.selected_grade = scope.grade
    elif selected_book and str(selected_book).startswith("primary_1405_"):
        raise forbidden("PRIMARY_NOT_SUPPORTED",
                        "این کتاب فقط برای حساب‌های دبستان در دسترس است.")
    return req


def _validate_primary_roadmap(user, rm) -> None:
    if user is not None and (primary_grade_of(user) is not None
                             or getattr(rm, "primary_scope", None)):
        PrimaryLearning(user=user).validate_session(user, rm)


def _notification_queue(request: Request):
    """The delayed-push queue, or None when Redis was not wired (tests/dev).
    `notify_ready` treats None as "in-app row only"."""
    return getattr(request.app.state, "notification_queue", None)

# shown in the UI when the LLM provider rate-limits us (HTTP 429) — a service
# problem, distinct from "not enough book context"
_RATE_LIMIT_MSG = ("سرویس هوش مصنوعی موقتاً شلوغ است (خطای ۴۲۹). چند لحظه صبر کنید و "
                   "دوباره تلاش کنید.")

# ---- serializers ------------------------------------------------------------
def _node_resp(node, completed: bool = False, has_lesson: bool = False,
               has_quiz: bool = False) -> RoadmapNodeResponse:
    status = getattr(node, "detail_status", "ready") or "ready"
    # pending nodes have no rag_task yet (only a filters stub); expose None so
    # the response validates. Ready nodes expose the full rag_task.
    rag_task = None if status == "pending" else node.rag_task
    return RoadmapNodeResponse(
        id=node.id, node_key=node.node_key, order=node.order, header=node.header,
        display_title=getattr(node, "display_title", "") or "",
        description=node.description or "", learning_goal=node.learning_goal or "",
        prerequisites=node.prerequisites or [],
        estimated_difficulty=node.estimated_difficulty,
        content_types_to_retrieve=node.content_types_to_retrieve or [],
        rag_task=rag_task, completion_check=node.completion_check or "",
        detail_status=status,
        canonical_topic=getattr(node, "canonical_topic", "") or "",
        evidence_group_ids=getattr(node, "evidence_group_ids", None) or [],
        source_chunk_ids=getattr(node, "source_chunk_ids", None) or [],
        source_scope=getattr(node, "source_scope", None) or {},
        coverage_score=getattr(node, "coverage_score", 0.0) or 0.0,
        coverage_status=getattr(node, "coverage_status", None),
        coverage_version=getattr(node, "coverage_version", 0) or 0,
        completed=completed, has_lesson=has_lesson, has_quiz=has_quiz)


def _structure_node_resp(node) -> RoadmapStructureNodeOut:
    """Lean node serializer for pending structure-phase nodes: only header +
    filters + detail_status. Reads filters from rag_task.filters (where
    create_roadmap_from_structure stores them) since the detail fields aren't
    present yet."""
    filters = (node.rag_task or {}).get("filters") or {}
    return RoadmapStructureNodeOut(
        id=node.id, node_key=node.node_key, order=node.order, header=node.header,
        display_title=getattr(node, "display_title", "") or "",
        estimated_difficulty=node.estimated_difficulty,
        filters=filters,
        detail_status=getattr(node, "detail_status", "pending") or "pending",
        canonical_topic=getattr(node, "canonical_topic", "") or "",
        evidence_group_ids=getattr(node, "evidence_group_ids", None) or [],
        source_chunk_ids=getattr(node, "source_chunk_ids", None) or [],
        source_scope=getattr(node, "source_scope", None) or {},
        coverage_score=getattr(node, "coverage_score", 0.0) or 0.0,
        coverage_status=getattr(node, "coverage_status", None),
        coverage_version=getattr(node, "coverage_version", 0) or 0)


def _replacement_fields(repo, rm):
    if repo is None:
        return {"needs_rebuild": False, "replacement_roadmap_id": None}
    replacement = repo.get_replacement(rm.id)
    replacement_id = (
        replacement.replacement_roadmap_id
        if replacement is not None and replacement.status == "completed" else None
    )
    return {
        "needs_rebuild": repo.roadmap_needs_rebuild(rm),
        "replacement_roadmap_id": replacement_id,
    }


def _structure_resp(rm, repo=None) -> RoadmapStructureResponse:
    return RoadmapStructureResponse(
        roadmap_id=rm.id, user_request=rm.user_request,
        detected_subject=rm.detected_subject, detected_book=rm.detected_book,
        detected_grade=rm.detected_grade,
        detected_scope=DetectedScope(chapter=rm.detected_chapter,
                                     lesson=rm.detected_lesson, topic=rm.detected_topic),
        roadmap_title=rm.roadmap_title, roadmap_summary=rm.roadmap_summary,
        level=rm.level, next_action_label=rm.next_action_label,
        nodes=[_structure_node_resp(n) for n in rm.nodes],
        **_replacement_fields(repo, rm))

def _ensure_step_unlocked(db: Session, rm, node, user_id: str) -> None:
    """A roadmap is walked step by step: building a step's lesson (or its
    detail) needs every earlier step finished. A step that already has a
    lesson stays open, so nothing a learner reached before is taken away."""
    earlier = [n.id for n in rm.nodes if n.order < node.order]
    if not earlier:
        return
    done = ProgressRepository(db).completed_node_ids(user_id, earlier)
    if len(done) == len(earlier):
        return
    if RoadmapRepository(db).get_lesson(rm.id, node.id) is not None:
        return
    raise forbidden("STEP_LOCKED", "اول مرحله‌های قبلی را کامل کن تا این مرحله باز شود.")


def _roadmap_resp(rm, repo=None, completed_ids: frozenset = frozenset(),
                  lesson_ids: frozenset = frozenset(),
                  quiz_ids: frozenset = frozenset()) -> RoadmapResponse:
    return RoadmapResponse(
        roadmap_id=rm.id, user_request=rm.user_request,
        detected_subject=rm.detected_subject, detected_book=rm.detected_book,
        detected_grade=rm.detected_grade,
        detected_scope=DetectedScope(chapter=rm.detected_chapter,
                                     lesson=rm.detected_lesson, topic=rm.detected_topic),
        roadmap_title=rm.roadmap_title, roadmap_summary=rm.roadmap_summary,
        level=rm.level, next_action_label=rm.next_action_label,
        nodes=[_node_resp(n, n.id in completed_ids, n.id in lesson_ids, n.id in quiz_ids)
               for n in rm.nodes],
        **_replacement_fields(repo, rm))


def _evidence_service(db: Session) -> EvidenceFirstRoadmapService:
    return EvidenceFirstRoadmapService(repository=RoadmapRepository(db))

def _lesson_resp(saved) -> LessonResponse:
    return LessonResponse(
        lesson_id=saved.id, type=saved.type, roadmap_item_id=saved.roadmap_node_id,
        title=saved.title, student_level=saved.student_level, short_intro=saved.short_intro,
        lesson_steps=saved.lesson_steps or [], formula_box=saved.formula_box,
        worked_example=saved.worked_example, common_mistakes=saved.common_mistakes or [],
        quick_check=saved.quick_check, sources=saved.sources or [],
        evidence_map=saved.evidence_map or [], next_action=saved.next_action,
        context_status=saved.context_status, grounding_status=saved.grounding_status,
        rag_context_request=saved.rag_context_request,
        suggested_retrieval_queries=saved.suggested_retrieval_queries or [])


# =============================================================================
# FRONTEND CONTRACT — three ways to generate a roadmap, pick by latency budget
# =============================================================================
# 1) POST /api/roadmaps/generate
#    Blocking. Returns the full RoadmapResponse once generation completes
#    (~40-60s). Use only when you can't handle streaming/SSE. Nodes arrive
#    complete (detail_status='ready').
#
# 2) POST /api/roadmaps/generate/stream   (SSE — perceived-latency win)
#    Same generation, streamed as Server-Sent Events:
#       event: header  data: {roadmap_title, level, detected_*}
#       event: node    data: {order, node:{...full node...}}     (per node)
#       event: done    data: {roadmap_id, total, roadmap:{...}}  (persisted)
#       event: error   data: {message}
#    Total time == option 1, but the title appears in ~2s and nodes render
#    one-by-one. Recommended for the default "create roadmap" flow.
#
# 3) POST /api/roadmaps/generate/structure + per-click detail (two-phase)
#    Fastest first paint (~8s). The trust-critical moment — "see the whole
#    plan" — happens fast because structure emits only headers + which
#    book/grade/chapter each node covers (no rag_task/queries yet).
#       3a. POST /generate/structure -> RoadmapStructureResponse
#           nodes[*].detail_status == 'pending', rag_task absent.
#       3b. POST /{roadmap_id}/items/{node_id}/detail  (on click, per node)
#           hydrates ONE node's rag_task/retrieval_queries/learning_goal/
#           description, flips detail_status -> 'ready'. Idempotent.
#    Render pending nodes as tappable "load detail" cards; call 3b when the
#    student opens a node. GET /roadmaps/{id} returns either shape (pending
#    nodes serialize with rag_task=null so the UI can tell them apart).
#
# Tuning knobs (env, in ai/rag/roadmap_planner.py):
#   ROADMAP_MAX_TOKENS=4500     ROADMAP_TIMEOUT_S=120      (phase-1 full/stream)
#   ROADMAP_STRUCTURE_MAX_TOKENS=1500  ROADMAP_STRUCTURE_TIMEOUT_S=60  (3a)
#   ROADMAP_DETAIL_MAX_TOKENS=600      ROADMAP_DETAIL_TIMEOUT_S=45     (3b)
# =============================================================================


# ---- 0. debug: inspect the multi-book index (admin/debug) -------------------
@router.get("/debug/book-index")
def debug_book_index(selected_book: str | None = None, selected_grade: str | None = None,
                     user_request: str = ""):
    """What the planner sees: configured books + the flat cross-book chapter index.
    Read-only; exposes only real config/chunk metadata (no invented structure)."""
    idx = planner_book_index(selected_book=selected_book,
                             selected_grade=selected_grade, user_request=user_request)
    entries = idx["index"]
    return {
        "books_count": len(idx["books"]),
        "entries_count": len(entries),
        "available_subjects": idx["available_subjects"],
        "books": idx["books"],
        "sample_entries": entries[:10],
    }


@router.get("/debug/runtime")
def debug_roadmap_runtime():
    """Safe runtime switches used by deployment smoke tests (no secrets)."""
    return {
        "evidence_first_enabled": settings.ROADMAP_EVIDENCE_FIRST_ENABLED,
        "reranker_enabled": settings.ROADMAP_ENABLE_RERANKER,
    }

# ---- 1. generate roadmap ----------------------------------------------------
@router.post("/generate", response_model=RoadmapResponse)
def generate_roadmap(req: GenerateRoadmapRequest, db: Session = Depends(get_db),
                     user=Depends(get_optional_user),
                     billing: EntitlementService = Depends(entitlements)):
    if user is not None:
        req.user_id = user.id          # associate with the authenticated user
        _attach_primary_scope(user, req)
    # This route accepts unauthenticated (dev/legacy) callers via
    # get_optional_user, so gate()/consume can only run for a real user —
    # there is no account to check a quota against otherwise. Leaving
    # anonymous generation reachable in production would make the roadmap
    # paywall bypassable by simply omitting the Authorization header, so it
    # is a flag-gated dev/legacy escape hatch, off by default, rather than an
    # ambient hole.
    if user is None:
        if not settings.ROADMAP_ALLOW_ANONYMOUS_GENERATION:
            raise unauthorized("برای ساخت درسنامه باید وارد شوید.")
        if req.selected_book and str(req.selected_book).startswith("primary_1405_"):
            raise forbidden("PRIMARY_NOT_SUPPORTED",
                            "این کتاب فقط برای حساب‌های دبستان در دسترس است.")
        # else: the dev/legacy escape hatch, off by default in production
    repo = RoadmapRepository(db)
    # Charged before the planner runs and refunded if it fails (see
    # EntitlementService.reserve): charging after the roadmap was saved let
    # concurrent requests all get one for a single unit.
    with _reserve(billing, user, billing_features.ROADMAP_GENERATE):
        try:
            if settings.ROADMAP_EVIDENCE_FIRST_ENABLED or getattr(req, "_primary_scope", None):
                rm = _evidence_service(db).create(req, mode="full")
            else:
                planner = roadmap_planner_service.generate(req)
                rm = repo.create_roadmap(req=req, planner=planner)
        except APIError:
            raise
        except RateLimitError:
            raise rate_limited(_RATE_LIMIT_MSG)
        except (ValidationError, ValueError) as e:
            raise llm_error(f"invalid roadmap from planner: {e}")
        except URLError as e:
            raise llm_error(f"planner provider unreachable: {e}")
    log.info("roadmap_created id=%s nodes=%d", rm.id, len(rm.nodes))
    return _roadmap_resp(rm, repo)


# ---- 1b. generate roadmap (streaming) ---------------------------------------
# Same outcome as /generate but streams nodes as Server-Sent Events so the UI
# can render them as they arrive instead of blocking on the whole JSON. This is
# a perceived-latency win for the trust-critical "see the full roadmap fast"
# moment; total generation time is unchanged.
#
# SSE wire format (one blank line separates events):
#   event: header\ndata: {roadmap_title, level, ...}\n\n
#   event: node\ndata: {order, node:{...}}\n\n
#   event: done\ndata: {roadmap_id, total, roadmap:{...full...}}\n\n
#   event: error\ndata: {message}\n\n
#
# Persistence happens once at the end (on 'done') so the full roadmap with all
# nodes is saved atomically, matching what /generate stores.
def _reserve(billing: EntitlementService, user, feature_key: str):
    """`billing.reserve` for a signed-in caller; nothing to charge for the
    flag-gated anonymous dev path (see `generate_roadmap`)."""
    return billing.reserve(user.id, feature_key) if user is not None else nullcontext()


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


# Copy for the stream's terminal `error` frame, by code (PRD I-06). The exception
# or provider text behind a failure is logged where it is caught and never sent:
# it can name upstream hosts or carry a model's raw output.
_STREAM_ERROR_COPY = {
    "RATE_LIMITED": "سرویس هوش مصنوعی موقتاً شلوغ است. چند لحظه صبر کنید و دوباره تلاش کنید.",
    "PROVIDER_UNREACHABLE": "ساخت درسنامه ممکن نشد؛ سرویس در دسترس نیست. لطفاً دوباره تلاش کنید.",
    "PLANNER_FAILED": "ساخت درسنامه با خطا روبه‌رو شد. لطفاً دوباره تلاش کنید.",
    "PERSIST_FAILED": "درسنامه ساخته شد ولی ذخیره نشد. لطفاً دوباره تلاش کنید.",
    "INTERNAL": "خطای غیرمنتظره‌ای رخ داد. لطفاً دوباره تلاش کنید.",
}


def _error_frame(code: str, **extra) -> str:
    code = code if code in _STREAM_ERROR_COPY else "INTERNAL"
    return _sse("error", {"code": code, "message": _STREAM_ERROR_COPY[code], **extra})


def _stream_roadmap(req: GenerateRoadmapRequest, db: Session):
    """Generator: yield SSE lines for a streamed roadmap generation."""
    if settings.ROADMAP_EVIDENCE_FIRST_ENABLED or getattr(req, "_primary_scope", None):
        try:
            for ev in _evidence_service(db).create_stream(req):
                event_type = ev.get("event")
                if event_type == "header":
                    yield _sse("header", {k: v for k, v in ev.items() if k != "event"})
                elif event_type == "node":
                    yield _sse("node", {"order": ev["order"], "node": ev["node"]})
                elif event_type == "done":
                    yield _sse("done", {
                        "roadmap_id": ev["roadmap_id"],
                        "total": ev["total"],
                        "roadmap": ev.get("final") or {},
                    })
                elif event_type == "error":
                    log.warning("evidence-first roadmap stream error event: %s", ev)
                    yield _error_frame(ev.get("code") or "PLANNER_FAILED")
        except APIError as exc:
            # APIError copy is ours (llm_error/retriever_error log their detail)
            yield _sse("error", {"code": exc.code, "message": exc.message})
        except Exception:
            log.exception("evidence-first roadmap stream failed")
            yield _error_frame("INTERNAL")
        return
    final_payload = None
    try:
        for ev in plan_roadmap_stream(
                req.user_request, role=req.role,
                selected_book=req.selected_book, selected_grade=req.selected_grade):
            etype = ev.get("event")
            if etype == "header":
                yield _sse("header", {k: v for k, v in ev.items() if k != "event"})
            elif etype == "node":
                yield _sse("node", {"order": ev["order"], "node": ev["node"]})
            elif etype == "done":
                final_payload = ev.get("final") or {}
                # persist the completed roadmap once, atomically
                try:
                    rm = RoadmapRepository(db).create_roadmap(req=req, planner=final_payload)
                    log.info("roadmap_streamed id=%s nodes=%d", rm.id, len(rm.nodes))
                    yield _sse("done", {"roadmap_id": rm.id, "total": ev.get("total", 0),
                                        "roadmap": final_payload})
                except Exception as e:
                    log.error("roadmap_stream persist failed: %s: %s", type(e).__name__, e)
                    yield _error_frame("PERSIST_FAILED", roadmap=final_payload)
            elif etype == "error":
                log.warning("roadmap stream planner error event: %s", ev)
                yield _error_frame(ev.get("code") or "PLANNER_FAILED")
    except RateLimitError:
        yield _error_frame("RATE_LIMITED")
    except URLError as e:
        log.warning("roadmap stream: provider unreachable: %s", e)
        yield _error_frame("PROVIDER_UNREACHABLE")
    except Exception:
        log.exception("roadmap stream unexpected error")
        yield _error_frame("INTERNAL")


def _refund_on_error(frames, refund):
    """Pass SSE frames through, calling `refund` on the first `error` frame."""
    for frame in frames:
        if refund is not None and frame.startswith("event: error"):
            refund()
            refund = None
        yield frame


@router.post("/generate/stream")
def generate_roadmap_stream(req: GenerateRoadmapRequest, db: Session = Depends(get_db),
                            user=Depends(get_optional_user),
                            billing: EntitlementService = Depends(entitlements)):
    if user is None:
        if not settings.ROADMAP_ALLOW_ANONYMOUS_GENERATION:
            raise unauthorized("برای ساخت درسنامه باید وارد شوید.")
        if req.selected_book and str(req.selected_book).startswith("primary_1405_"):
            raise forbidden("PRIMARY_NOT_SUPPORTED",
                            "این کتاب فقط برای حساب‌های دبستان در دسترس است.")
        # else: the dev/legacy escape hatch, off by default in production
    else:
        req.user_id = user.id
        _attach_primary_scope(user, req)
        # Charge BEFORE the stream opens, here in the handler — never inside
        # _stream_roadmap. That function is a generator: it only starts
        # running once the response body is read, by which point the only
        # error channel left is an SSE `error` event, not a normal 402.
        charge = Charge(feature_key=billing_features.ROADMAP_GENERATE,
                        ref=f"roadmap-stream:{uuid4()}",
                        day=billing_windows.tehran_today())
        billing.consume(user.id, charge.feature_key, ref=charge.ref, day=charge.day)
        # Every `error` frame means no roadmap was saved: give the unit back
        # (once). An abandoned stream stays charged, as in the tutor stream.
        frames = _refund_on_error(_stream_roadmap(req, db),
                                  lambda: billing.release(user.id, charge))
        return StreamingResponse(frames, media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache",
                                          "X-Accel-Buffering": "no"})
    return StreamingResponse(_stream_roadmap(req, db),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})  # disable nginx buffering


# ---- 1c. two-phase: structure-first (fast), detail hydrated on click --------
# Phase 1 of the two-phase planner. Emits only the roadmap skeleton (ordered
# headers + which book/grade/chapter each node retrieves from) in ~1 token-k,
# persists nodes with detail_status='pending', and returns immediately. The
# trust-critical "see the whole plan" moment happens ~5x faster than /generate.
# Per-node detail is hydrated on click via /items/{node_id}/detail (1d below).
@router.post("/generate/structure", response_model=RoadmapStructureResponse)
def generate_roadmap_structure(req: GenerateRoadmapRequest,
                               request: Request,
                               db: Session = Depends(get_db),
                               user=Depends(get_optional_user),
                               billing: EntitlementService = Depends(entitlements),
                               notification_queue=Depends(_notification_queue)):
    if user is not None:
        req.user_id = user.id
        _attach_primary_scope(user, req)
    # Same optional-auth shape as /generate: an anonymous caller is only
    # allowed through the flag-gated dev/legacy escape hatch, never silently.
    if user is None:
        if not settings.ROADMAP_ALLOW_ANONYMOUS_GENERATION:
            raise unauthorized("برای ساخت درسنامه باید وارد شوید.")
        if req.selected_book and str(req.selected_book).startswith("primary_1405_"):
            raise forbidden("PRIMARY_NOT_SUPPORTED",
                            "این کتاب فقط برای حساب‌های دبستان در دسترس است.")
        # else: the dev/legacy escape hatch, off by default in production
    repo = RoadmapRepository(db)
    with _reserve(billing, user, billing_features.ROADMAP_GENERATE):
        try:
            if settings.ROADMAP_EVIDENCE_FIRST_ENABLED or getattr(req, "_primary_scope", None):
                rm = _evidence_service(db).create(req, mode="structure")
            else:
                structure = plan_roadmap_structure(
                    req.user_request, role=req.role,
                    selected_book=req.selected_book, selected_grade=req.selected_grade)
                if structure.get("error"):
                    raise llm_error(f"invalid structure from planner: {structure['error']}")
                rm = repo.create_roadmap_from_structure(req=req, structure=structure)
        except APIError:
            raise
        except PlannerOutputError as e:
            raise APIError(502, e.error_code,
                           "The AI provider returned an incomplete response. Please retry.")
        except RateLimitError:
            raise rate_limited(_RATE_LIMIT_MSG)
        except (ValidationError, ValueError) as e:
            raise llm_error(f"invalid structure from planner: {e}")
        except URLError as e:
            raise llm_error(f"planner provider unreachable: {e}")
    log.info("roadmap_structure_created id=%s nodes=%d (pending detail)", rm.id, len(rm.nodes))
    resp = _structure_resp(rm, repo)
    if user is not None:
        # Serialize before the notification commit — the response owns `rm` and
        # its nodes, and committing expires them.
        label = (req.user_request or "").strip()
        if len(label) > 60:
            label = label[:60] + "…"
        notification_dispatch.notify_ready(
            db, notification_queue, user_id=user.id, kind="roadmap_ready",
            title=(f"درسنامهٔ «{label}» آماده شد." if label else "درسنامه‌ات آماده شد."),
            payload={"roadmap_id": rm.id, "body": "برای دیدن برنامهٔ مطالعه بازش کن."})
    return resp


# ---- 1d. two-phase: hydrate one node's detail on click ----------------------
# Phase 2 of the two-phase planner. For a pending node, generates its rag_task /
# retrieval queries / learning_goal / description — grounded in the node's
# already-known filters — and flips detail_status to 'ready'. Idempotent: if the
# node is already ready, returns it as-is (no LLM call).
@router.post("/{roadmap_id}/items/{node_id}/detail", response_model=RoadmapNodeResponse)
def hydrate_node_detail(roadmap_id: str, node_id: str, db: Session = Depends(get_db),
                        user=Depends(gate(billing_features.ROADMAP_NODE))):
    repo = RoadmapRepository(db)
    rm = repo.get_owned_roadmap(roadmap_id, user.id)
    if not rm:
        raise not_found("ROADMAP_NOT_FOUND", "Roadmap not found.")
    _validate_primary_roadmap(user, rm)
    node = repo.get_owned_node(roadmap_id, node_id, user.id)
    if not node:
        raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap item not found.")
    if getattr(node, "detail_status", "ready") == "ready":
        # Idempotent cache hit: no LLM call, so no charge.
        log.info("node_detail_cache_hit roadmap=%s node=%s", roadmap_id, node_id)
        return _node_resp(node)
    _ensure_step_unlocked(db, rm, node, user.id)
    # Not charged: the frontend hydrates a step only on its way to the
    # lesson, and the lesson's one roadmap.node charge is the price of
    # opening it (the detail call is ~110 toman of model time, once per step).
    # The gate above still requires the feature to be open to this learner.
    try:
        detail = plan_node_detail(
            {"header": node.header,
             "filters": (node.rag_task or {}).get("filters", {})},
            user_request=rm.user_request)
    except RateLimitError:
        raise rate_limited(_RATE_LIMIT_MSG)
    except (ValidationError, ValueError) as e:
        raise llm_error(f"invalid detail from planner: {e}")
    except URLError as e:
        raise llm_error(f"detail provider unreachable: {e}")
    saved = repo.hydrate_node_detail(node, detail)
    log.info("node_detail_hydrated roadmap=%s node=%s", roadmap_id, node_id)
    return _node_resp(saved)


# ---- 1e. rebuild a legacy roadmap as a new evidence-backed version ---------
@router.post("/{roadmap_id}/rebuild", response_model=RoadmapRebuildResponse)
def rebuild_roadmap(roadmap_id: str, db: Session = Depends(get_db),
                    user=Depends(gate(billing_features.ROADMAP_GENERATE)),
                    billing: EntitlementService = Depends(entitlements)):
    repo = RoadmapRepository(db)
    legacy = repo.get_owned_roadmap(roadmap_id, user.id)
    if legacy is None:
        raise not_found("ROADMAP_NOT_FOUND", "Roadmap not found.")
    _validate_primary_roadmap(user, legacy)
    if not repo.roadmap_needs_rebuild(legacy):
        return RoadmapRebuildResponse(
            legacy_roadmap_id=legacy.id,
            replacement_roadmap_id=legacy.id,
        )

    existing = repo.get_replacement(legacy.id)
    if existing is not None and existing.status == "completed" and existing.replacement_roadmap_id:
        return RoadmapRebuildResponse(
            legacy_roadmap_id=legacy.id,
            replacement_roadmap_id=existing.replacement_roadmap_id,
        )
    if existing is not None and existing.status == "pending":
        raise APIError(
            409, "ROADMAP_REBUILD_IN_PROGRESS",
            "بازسازی این درسنامه هم‌اکنون در حال انجام است.")

    # Charged before the claim, so a refused charge never leaves a claimed
    # rebuild stuck "pending". Only the path that actually calls the planner
    # keeps the charge: every return or refusal below that does no
    # generative work gives it back.
    with billing.reserve(user.id, billing_features.ROADMAP_GENERATE) as charge:
        replacement, acquired = repo.claim_rebuild(legacy.id)
        if replacement.status == "completed" and replacement.replacement_roadmap_id:
            billing.release(user.id, charge)
            return RoadmapRebuildResponse(
                legacy_roadmap_id=legacy.id,
                replacement_roadmap_id=replacement.replacement_roadmap_id,
            )
        if not acquired or replacement.status != "pending":
            raise APIError(409, "ROADMAP_REBUILD_IN_PROGRESS",
                           "بازسازی این درسنامه قابل شروع نیست.")

        request = GenerateRoadmapRequest(
            user_request=legacy.user_request,
            role=legacy.role,
            selected_book=legacy.selected_book,
            selected_grade=legacy.selected_grade,
            session_id=legacy.session_id,
            metadata={"subject": legacy.detected_subject} if legacy.detected_subject else {},
        )
        request.user_id = user.id
        if getattr(legacy, "primary_scope", None):
            object.__setattr__(request, "_primary_scope", legacy.primary_scope)
        try:
            rebuilt = _evidence_service(db).create(
                request, mode="structure", replacement=replacement)
        except APIError as exc:
            repo.mark_rebuild_failed(legacy.id, exc.code)
            raise
        except Exception as exc:
            repo.mark_rebuild_failed(legacy.id, type(exc).__name__)
            raise llm_error(f"roadmap rebuild failed: {exc}")
    return RoadmapRebuildResponse(
        legacy_roadmap_id=legacy.id,
        replacement_roadmap_id=rebuilt.id,
    )

# ---- 2. get roadmap ---------------------------------------------------------
@router.get("/{roadmap_id}", response_model=RoadmapResponse)
def get_roadmap(roadmap_id: str, db: Session = Depends(get_db),
                user=Depends(get_optional_user)):
    repo = RoadmapRepository(db)
    rm = repo.get_roadmap(roadmap_id)
    if not rm:
        raise not_found("ROADMAP_NOT_FOUND", "Roadmap not found.")
    # ownership: an authenticated user may only open their own roadmaps. Roadmaps
    # with no owner (unauthenticated/legacy dev data) stay readable by anyone.
    if user is not None and rm.user_id and rm.user_id != user.id:
        raise not_found("ROADMAP_NOT_FOUND", "Roadmap not found.")
    _validate_primary_roadmap(user, rm)
    completed_ids = frozenset(ProgressRepository(db).completed_node_ids(
        user.id, [n.id for n in rm.nodes])) if user is not None else frozenset()
    resp = _roadmap_resp(rm, repo, completed_ids,
                         frozenset(repo.node_ids_with_lessons(rm.id)),
                         frozenset(repo.node_ids_with_quizzes(rm.id)))
    if user is not None:
        # Opening the roadmap is the "seen" signal for its ready notification.
        notification_dispatch.mark_opened(db, user.id, kind="roadmap_ready",
                                          roadmap_id=rm.id)
    return resp

# ---- 2b. delete roadmap -----------------------------------------------------
@router.delete("/{roadmap_id}", status_code=204)
def delete_roadmap(roadmap_id: str, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    """Delete one of the caller's own roadmaps, with its nodes/lessons/quizzes.

    Deliberately stricter than ``get_roadmap``: that one accepts an optional user
    and lets ownerless (legacy/dev) roadmaps be read by anyone, which must never
    become a licence to delete them. Someone else's roadmap 404s rather than
    403s, matching how ownership is reported everywhere else in this module.
    """
    repo = RoadmapRepository(db)
    rm = repo.get_owned_roadmap(roadmap_id, user.id)
    if not rm:
        raise not_found("ROADMAP_NOT_FOUND", "Roadmap not found.")
    repo.delete_roadmap(rm)
    log.info("roadmap_deleted id=%s user=%s", roadmap_id, user.id)
    return None

# ---- 3. list roadmaps -------------------------------------------------------
@router.get("", response_model=list[RoadmapListItem])
def list_roadmaps(session_id: str | None = None, user_id: str | None = None,
                  selected_book: str | None = None, selected_grade: str | None = None,
                  limit: int = Query(20, le=100), offset: int = 0,
                  db: Session = Depends(get_db), user=Depends(get_optional_user)):
    # authenticated app flow -> scope to the current user's own roadmaps,
    # ignoring any client-supplied user_id. Unauthenticated dev callers keep the
    # explicit query-param filtering they had before.
    if user is not None:
        user_id = user.id
    repo = RoadmapRepository(db)
    rows = repo.list_roadmaps(
        session_id=session_id, user_id=user_id, selected_book=selected_book,
        selected_grade=selected_grade, limit=limit, offset=offset)
    # A primary learner must not see V1 (high-school) roadmaps in their list:
    # every action on one (detail/lesson/quiz) is refused with 409 by primary
    # scope validation, so the card would only be a dead end.
    if user is not None and primary_grade_of(user) is not None:
        rows = [r for r in rows if getattr(r, "primary_scope", None)]
    # One ledger read for every listed step, so each card can show real progress.
    completed = (ProgressRepository(db).completed_node_ids(
        user.id, [n.id for r in rows for n in r.nodes]) if user is not None else set())
    return [RoadmapListItem(roadmap_id=r.id, roadmap_title=r.roadmap_title, level=r.level,
                            user_request=r.user_request, selected_book=r.selected_book,
                            selected_grade=r.selected_grade,
                            created_at=r.created_at.isoformat(),
                            node_count=len(r.nodes),
                            completed_count=sum(1 for n in r.nodes if n.id in completed),
                            **_replacement_fields(repo, r)) for r in rows]

# ---- 4. generate lesson for clicked item -----------------------------------
@router.post("/{roadmap_id}/items/{node_id}/lesson", response_model=LessonResponse)
def generate_item_lesson(roadmap_id: str, node_id: str, req: GenerateLessonRequest,
                         request: Request,
                         db: Session = Depends(get_db),
                         user=Depends(gate(billing_features.ROADMAP_NODE)),
                         billing: EntitlementService = Depends(entitlements),
                         notification_queue=Depends(_notification_queue)):
    repo = RoadmapRepository(db)
    rm = repo.get_owned_roadmap(roadmap_id, user.id)
    if not rm:
        raise not_found("ROADMAP_NOT_FOUND", "Roadmap not found.")
    _validate_primary_roadmap(user, rm)
    node = repo.get_owned_node(roadmap_id, node_id, user.id)
    if not node:
        raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap item not found.")

    if not req.regenerate:
        existing = repo.get_lesson(roadmap_id, node.id)
        if existing:
            # Cache hit: no LLM call, so no charge.
            log.info("lesson_cache_hit roadmap=%s node=%s", roadmap_id, node.id)
            return _lesson_resp(existing)
    _ensure_step_unlocked(db, rm, node, user.id)

    svc = RoadmapLessonService(repo)
    with billing.reserve(user.id, billing_features.ROADMAP_NODE):
        try:
            result = svc.generate_for_node(rm, node, req.extra_user_instruction)
        except RateLimitError:
            raise rate_limited(_RATE_LIMIT_MSG)
        except URLError as e:
            raise retriever_error(f"retriever/LLM provider unreachable: {e}")
        except (ValidationError, ValueError) as e:
            raise llm_error(f"invalid/ungrounded lesson from LLM: {e}")
    rc = result["rag_context"]
    log.info("lesson_generated roadmap=%s node=%s status=%s chunks=%d",
             roadmap_id, node.id, rc["retrieval_status"], len(rc["chunks"]))
    resp = _lesson_resp(result["saved"])
    # The learner may have closed the app while this ran; the row is what earns
    # the delayed push if they do not open it within the delay window.
    notification_dispatch.notify_ready(
        db, notification_queue, user_id=user.id, kind="lesson_ready",
        title=f"درس «{node.header}» آماده شد.",
        payload={"roadmap_id": roadmap_id, "node_id": node.id,
                 "body": "برای مطالعه بازش کن."})
    return resp

# ---- 5. get saved lesson ----------------------------------------------------
@router.get("/{roadmap_id}/items/{node_id}/lesson", response_model=LessonResponse)
def get_item_lesson(roadmap_id: str, node_id: str, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    repo = RoadmapRepository(db)
    rm = repo.get_owned_roadmap(roadmap_id, user.id)
    if rm is not None:
        _validate_primary_roadmap(user, rm)
    node = repo.get_owned_node(roadmap_id, node_id, user.id)
    if not node:
        raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap item not found.")
    lesson = repo.get_lesson(roadmap_id, node.id)
    if not lesson:
        raise not_found("LESSON_NOT_FOUND", "No lesson generated for this item yet.")
    resp = _lesson_resp(lesson)
    notification_dispatch.mark_opened(db, user.id, kind="lesson_ready",
                                      roadmap_id=roadmap_id, node_id=node.id)
    return resp

# ---- 5b. per-node quiz ------------------------------------------------------
def _quiz_resp(saved) -> QuizOutput:
    return QuizOutput(
        type="roadmap_item_quiz", roadmap_item_id=saved.roadmap_node_id,
        questions=saved.questions or [], context_status=saved.context_status,
        grounding_status=saved.grounding_status,
        suggested_retrieval_queries=saved.suggested_retrieval_queries or [])

@router.post("/{roadmap_id}/items/{node_id}/quiz", response_model=QuizOutput)
def generate_item_quiz(roadmap_id: str, node_id: str, req: GenerateLessonRequest,
                       db: Session = Depends(get_db),
                       user=Depends(gate(billing_features.ROADMAP_NODE)),
                       billing: EntitlementService = Depends(entitlements)):
    repo = RoadmapRepository(db)
    rm = repo.get_owned_roadmap(roadmap_id, user.id)
    if not rm:
        raise not_found("ROADMAP_NOT_FOUND", "Roadmap not found.")
    _validate_primary_roadmap(user, rm)
    node = repo.get_owned_node(roadmap_id, node_id, user.id)
    if not node:
        raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap item not found.")

    if not req.regenerate:
        existing = repo.get_quiz(roadmap_id, node.id)
        if existing:
            # Cache hit: no LLM call, so no charge.
            log.info("quiz_cache_hit roadmap=%s node=%s", roadmap_id, node.id)
            return _quiz_resp(existing)

    with billing.reserve(user.id, billing_features.ROADMAP_NODE):
        try:
            result = RoadmapQuizService(repo).generate_for_node(rm, node)
        except RateLimitError:
            raise rate_limited(_RATE_LIMIT_MSG)
        except URLError as e:
            raise retriever_error(f"retriever/LLM provider unreachable: {e}")
        except (ValidationError, ValueError) as e:
            raise llm_error(f"invalid/ungrounded quiz from LLM: {e}")
    rc = result["rag_context"]
    log.info("quiz_generated roadmap=%s node=%s status=%s chunks=%d",
             roadmap_id, node.id, rc["retrieval_status"], len(rc["chunks"]))
    return _quiz_resp(result["saved"])

@router.get("/{roadmap_id}/items/{node_id}/quiz", response_model=QuizOutput)
def get_item_quiz(roadmap_id: str, node_id: str, db: Session = Depends(get_db),
                  user=Depends(get_current_user)):
    repo = RoadmapRepository(db)
    rm = repo.get_owned_roadmap(roadmap_id, user.id)
    if rm is not None:
        _validate_primary_roadmap(user, rm)
    node = repo.get_owned_node(roadmap_id, node_id, user.id)
    if not node:
        raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap item not found.")
    quiz = repo.get_quiz(roadmap_id, node.id)
    if not quiz:
        raise not_found("QUIZ_NOT_FOUND", "No quiz generated for this item yet.")
    return _quiz_resp(quiz)

# ---- 5c. learning events that earn XP (server-evaluated, auth required) -----
# The backend grades the answer against the stored correct_index and awards XP
# itself — the client's claim of correctness is never trusted (spec §7/§12).
@router.post("/{roadmap_id}/items/{node_id}/quiz/answer", response_model=QuizAnswerResponse)
def answer_quiz_question(roadmap_id: str, node_id: str, req: QuizAnswerRequest,
                         db: Session = Depends(get_db), user=Depends(get_current_user)):
    rm = RoadmapRepository(db).get_owned_roadmap(roadmap_id, user.id)
    if rm is not None:
        _validate_primary_roadmap(user, rm)
    return LearningRewardService(db).submit_quiz_answer(
        user.id, roadmap_id, node_id, req.questionIndex, req.selectedIndex, req.attemptId)


@router.post("/{roadmap_id}/items/{node_id}/complete", response_model=LessonCompleteResponse)
def complete_lesson_node(roadmap_id: str, node_id: str,
                         db: Session = Depends(get_db), user=Depends(get_current_user)):
    rm = RoadmapRepository(db).get_owned_roadmap(roadmap_id, user.id)
    if rm is not None:
        _validate_primary_roadmap(user, rm)
    return LearningRewardService(db).complete_lesson(user.id, roadmap_id, node_id)

# ---- 6. preview rag context (debug/admin) ----------------------------------
@router.post("/{roadmap_id}/items/{node_id}/rag-context", response_model=RagContextResponse)
def preview_rag_context(roadmap_id: str, node_id: str, req: RagContextPreviewRequest,
                        db: Session = Depends(get_db)):
    repo = RoadmapRepository(db)
    rm = repo.get_roadmap(roadmap_id)
    node = repo.get_node(roadmap_id, node_id)
    if not node:
        raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap item not found.")
    if rm is not None and getattr(rm, "primary_scope", None):
        from backend.app.services.primary.learning import PrimaryLearning
        learning = PrimaryLearning()
        scope = learning.session_scope(rm)
        rc = learning.rag_context(scope, node.learning_goal or node.header or rm.user_request,
                                  top_k=req.top_k)
    else:
        try:
            rc = RoadmapRagContextService().retrieve(
                node.rag_task or {}, content_types=node.content_types_to_retrieve,
                top_k=req.top_k)
        except URLError as e:
            raise retriever_error(f"retriever unreachable: {e}")
    return RagContextResponse(**rc)
