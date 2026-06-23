#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Strict Pydantic schemas for the Roadmap Module (requests, responses, LLM I/O)."""
from typing import Optional, List, Literal, Dict, Any
from pydantic import BaseModel, Field

# ---- enums / literals -------------------------------------------------------
RoadmapAction = Literal["explain_step_by_step", "solve_with_guidance", "practice", "review"]
Difficulty = Literal["easy", "medium", "hard"]
RoadmapLevel = Literal["beginner", "intermediate", "exam_review"]
ContextStatus = Literal["sufficient", "partial", "insufficient"]
GroundingStatus = Literal["fully_grounded", "partially_grounded", "not_enough_rag_context"]
ContentType = Literal[
    "main_text", "concept", "did_you_know", "self_test", "lets_think", "activity",
    "exercise", "example", "equation", "table", "figure_caption", "sidebar", "unknown"]

# ---- shared structures ------------------------------------------------------
class RagFilters(BaseModel):
    subject: Optional[str] = None
    book: Optional[str] = None
    grade: Optional[str] = None
    chapter: Optional[str] = None
    lesson: Optional[str] = None
    topic: Optional[str] = None

class RagTask(BaseModel):
    action: RoadmapAction
    retrieval_query: str
    retrieval_queries: List[str] = Field(min_length=1)
    filters: RagFilters = RagFilters()
    instruction_for_click: str = ""

class DetectedScope(BaseModel):
    chapter: Optional[str] = None
    lesson: Optional[str] = None
    topic: Optional[str] = None

# ---- roadmap planner LLM output --------------------------------------------
class RoadmapNodeOut(BaseModel):
    id: str
    order: int
    header: str
    description: str
    learning_goal: str
    prerequisites: List[str] = []
    estimated_difficulty: Difficulty = "medium"
    content_types_to_retrieve: List[ContentType] = []
    rag_task: RagTask
    completion_check: str = ""

class RoadmapPlannerOutput(BaseModel):
    type: Literal["learning_roadmap"]
    user_request: str
    detected_subject: Optional[str] = None
    detected_book: Optional[str] = None
    detected_grade: Optional[str] = None
    detected_scope: DetectedScope = DetectedScope()
    roadmap_title: str
    roadmap_summary: str
    level: RoadmapLevel
    nodes: List[RoadmapNodeOut] = Field(min_length=1)
    next_action_label: Optional[str] = None

# ---- lesson LLM output ------------------------------------------------------
class LessonStep(BaseModel):
    step_number: int
    header: str
    explanation: str
    source_chunk_ids: List[str] = []

class LessonSource(BaseModel):
    book: Optional[str] = None
    grade: Optional[str] = None        # needed to distinguish cross-book sources
    chapter: Optional[str] = None
    section_title: Optional[str] = None
    page_start: Optional[int] = None
    page_end: Optional[int] = None
    chunk_id: str

class EvidenceMapEntry(BaseModel):
    lesson_step_number: int
    supported_by_chunk_ids: List[str] = []

class NextAction(BaseModel):
    label: str = ""
    next_roadmap_item_id: Optional[str] = None

class LessonOutput(BaseModel):
    type: Literal["textbook_lesson_from_roadmap_item"]
    roadmap_item_id: str
    title: str = ""
    student_level: RoadmapLevel = "beginner"
    short_intro: str = ""
    lesson_steps: List[LessonStep] = []
    formula_box: Optional[Dict[str, Any]] = None
    worked_example: Optional[Dict[str, Any]] = None
    common_mistakes: List[Any] = []
    quick_check: Optional[Dict[str, Any]] = None
    sources: List[LessonSource] = []
    evidence_map: List[EvidenceMapEntry] = []
    next_action: Optional[NextAction] = None
    context_status: ContextStatus
    grounding_status: GroundingStatus
    rag_context_request: Optional[Dict[str, Any]] = None
    suggested_retrieval_queries: List[str] = []

# ---- API request bodies -----------------------------------------------------
class GenerateRoadmapRequest(BaseModel):
    user_request: str = Field(min_length=1)
    role: str = "student"
    selected_book: Optional[str] = None
    selected_grade: Optional[str] = None
    session_id: Optional[str] = None
    user_id: Optional[str] = None
    metadata: Dict[str, Any] = {}

class GenerateLessonRequest(BaseModel):
    regenerate: bool = False
    extra_user_instruction: Optional[str] = None

class RagContextPreviewRequest(BaseModel):
    top_k: int = 8

# ---- API response bodies ----------------------------------------------------
class RoadmapNodeResponse(RoadmapNodeOut):
    """Adds the DB-assigned node id + stable node_key."""
    id: str                 # DB id (overrides LLM stable id below via node_key)
    node_key: str

class RoadmapResponse(BaseModel):
    roadmap_id: str
    type: str = "learning_roadmap"
    user_request: str
    detected_subject: Optional[str] = None
    detected_book: Optional[str] = None
    detected_grade: Optional[str] = None
    detected_scope: DetectedScope = DetectedScope()
    roadmap_title: str
    roadmap_summary: str
    level: str
    nodes: List[RoadmapNodeResponse]
    next_action_label: Optional[str] = None

class RoadmapListItem(BaseModel):
    roadmap_id: str
    roadmap_title: str
    level: str
    user_request: str
    selected_book: Optional[str] = None
    selected_grade: Optional[str] = None
    created_at: str

class LessonResponse(LessonOutput):
    lesson_id: str

class RagChunk(BaseModel):
    chunk_id: str
    book: Optional[str] = None
    grade: Optional[str] = None
    subject: Optional[str] = None
    chapter: Optional[str] = None
    lesson: Optional[str] = None
    section_title: Optional[str] = None
    page_start: Optional[int] = None
    page_end: Optional[int] = None
    type: Optional[str] = None
    score: float = 0.0
    text: str = ""

class RagContextResponse(BaseModel):
    retrieval_status: ContextStatus
    retrieval_method: str
    queries_used: List[str]
    filters_used: Dict[str, Any] = {}
    chunks: List[RagChunk] = []
