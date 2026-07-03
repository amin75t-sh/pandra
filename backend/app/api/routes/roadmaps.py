#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the Roadmap Module: /api/roadmaps."""
import logging
from urllib.error import URLError
from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.errors import (APIError, not_found, llm_error, retriever_error,
                                 bad_request, rate_limited)
from ai.rag.clients import RateLimitError
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.services.roadmap_planner_service import roadmap_planner_service
from backend.app.services.roadmap_lesson_service import RoadmapLessonService
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
from backend.app.schemas.roadmaps import (
    GenerateRoadmapRequest, GenerateLessonRequest, RagContextPreviewRequest,
    RoadmapResponse, RoadmapNodeResponse, RoadmapListItem, LessonResponse,
    RagContextResponse, DetectedScope)

from ai.rag.roadmap_planner import book_index as planner_book_index

log = logging.getLogger("roadmaps")
router = APIRouter(prefix="/api/roadmaps", tags=["roadmaps"])

# shown in the UI when the LLM provider rate-limits us (HTTP 429) — a service
# problem, distinct from "not enough book context"
_RATE_LIMIT_MSG = ("سرویس هوش مصنوعی موقتاً شلوغ است (خطای ۴۲۹). چند لحظه صبر کنید و "
                   "دوباره تلاش کنید.")

# ---- serializers ------------------------------------------------------------
def _node_resp(node) -> RoadmapNodeResponse:
    return RoadmapNodeResponse(
        id=node.id, node_key=node.node_key, order=node.order, header=node.header,
        description=node.description, learning_goal=node.learning_goal,
        prerequisites=node.prerequisites or [],
        estimated_difficulty=node.estimated_difficulty,
        content_types_to_retrieve=node.content_types_to_retrieve or [],
        rag_task=node.rag_task, completion_check=node.completion_check)

def _roadmap_resp(rm) -> RoadmapResponse:
    return RoadmapResponse(
        roadmap_id=rm.id, user_request=rm.user_request,
        detected_subject=rm.detected_subject, detected_book=rm.detected_book,
        detected_grade=rm.detected_grade,
        detected_scope=DetectedScope(chapter=rm.detected_chapter,
                                     lesson=rm.detected_lesson, topic=rm.detected_topic),
        roadmap_title=rm.roadmap_title, roadmap_summary=rm.roadmap_summary,
        level=rm.level, next_action_label=rm.next_action_label,
        nodes=[_node_resp(n) for n in rm.nodes])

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

# ---- 1. generate roadmap ----------------------------------------------------
@router.post("/generate", response_model=RoadmapResponse)
def generate_roadmap(req: GenerateRoadmapRequest, db: Session = Depends(get_db)):
    repo = RoadmapRepository(db)
    try:
        planner = roadmap_planner_service.generate(req)
    except RateLimitError:
        raise rate_limited(_RATE_LIMIT_MSG)
    except (ValidationError, ValueError) as e:
        raise llm_error(f"invalid roadmap from planner: {e}")
    except URLError as e:
        raise llm_error(f"planner provider unreachable: {e}")
    rm = repo.create_roadmap(req=req, planner=planner)
    log.info("roadmap_created id=%s nodes=%d", rm.id, len(rm.nodes))
    return _roadmap_resp(rm)

# ---- 2. get roadmap ---------------------------------------------------------
@router.get("/{roadmap_id}", response_model=RoadmapResponse)
def get_roadmap(roadmap_id: str, db: Session = Depends(get_db)):
    rm = RoadmapRepository(db).get_roadmap(roadmap_id)
    if not rm:
        raise not_found("ROADMAP_NOT_FOUND", "Roadmap not found.")
    return _roadmap_resp(rm)

# ---- 3. list roadmaps -------------------------------------------------------
@router.get("", response_model=list[RoadmapListItem])
def list_roadmaps(session_id: str | None = None, user_id: str | None = None,
                  selected_book: str | None = None, selected_grade: str | None = None,
                  limit: int = Query(20, le=100), offset: int = 0,
                  db: Session = Depends(get_db)):
    rows = RoadmapRepository(db).list_roadmaps(
        session_id=session_id, user_id=user_id, selected_book=selected_book,
        selected_grade=selected_grade, limit=limit, offset=offset)
    return [RoadmapListItem(roadmap_id=r.id, roadmap_title=r.roadmap_title, level=r.level,
                            user_request=r.user_request, selected_book=r.selected_book,
                            selected_grade=r.selected_grade,
                            created_at=r.created_at.isoformat()) for r in rows]

# ---- 4. generate lesson for clicked item -----------------------------------
@router.post("/{roadmap_id}/items/{node_id}/lesson", response_model=LessonResponse)
def generate_item_lesson(roadmap_id: str, node_id: str, req: GenerateLessonRequest,
                         db: Session = Depends(get_db)):
    repo = RoadmapRepository(db)
    rm = repo.get_roadmap(roadmap_id)
    if not rm:
        raise not_found("ROADMAP_NOT_FOUND", "Roadmap not found.")
    node = repo.get_node(roadmap_id, node_id)
    if not node:
        raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap item not found.")

    if not req.regenerate:
        existing = repo.get_lesson(roadmap_id, node.id)
        if existing:
            log.info("lesson_cache_hit roadmap=%s node=%s", roadmap_id, node.id)
            return _lesson_resp(existing)

    svc = RoadmapLessonService(repo)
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
    return _lesson_resp(result["saved"])

# ---- 5. get saved lesson ----------------------------------------------------
@router.get("/{roadmap_id}/items/{node_id}/lesson", response_model=LessonResponse)
def get_item_lesson(roadmap_id: str, node_id: str, db: Session = Depends(get_db)):
    repo = RoadmapRepository(db)
    node = repo.get_node(roadmap_id, node_id)
    if not node:
        raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap item not found.")
    lesson = repo.get_lesson(roadmap_id, node.id)
    if not lesson:
        raise not_found("LESSON_NOT_FOUND", "No lesson generated for this item yet.")
    return _lesson_resp(lesson)

# ---- 6. preview rag context (debug/admin) ----------------------------------
@router.post("/{roadmap_id}/items/{node_id}/rag-context", response_model=RagContextResponse)
def preview_rag_context(roadmap_id: str, node_id: str, req: RagContextPreviewRequest,
                        db: Session = Depends(get_db)):
    repo = RoadmapRepository(db)
    node = repo.get_node(roadmap_id, node_id)
    if not node:
        raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap item not found.")
    try:
        rc = RoadmapRagContextService().retrieve(
            node.rag_task or {}, content_types=node.content_types_to_retrieve,
            top_k=req.top_k)
    except URLError as e:
        raise retriever_error(f"retriever unreachable: {e}")
    return RagContextResponse(**rc)
