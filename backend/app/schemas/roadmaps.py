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
    display_title: str = ""
    description: str
    learning_goal: str
    prerequisites: List[str] = []
    estimated_difficulty: Difficulty = "medium"
    content_types_to_retrieve: List[ContentType] = []
    rag_task: RagTask
    completion_check: str = ""
    evidence_group_ids: List[str] = []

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

# ---- quiz LLM output --------------------------------------------------------
class QuizQuestionOutput(BaseModel):
    question: str
    options: List[str] = Field(min_length=2, max_length=6)
    correct_index: int = 0
    explanation: str = ""
    difficulty: str = "medium"
    source_chunk_ids: List[str] = []

class QuizOutput(BaseModel):
    type: Literal["roadmap_item_quiz"]
    roadmap_item_id: str
    questions: List[QuizQuestionOutput] = []
    context_status: ContextStatus
    grounding_status: GroundingStatus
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
    primary_scope: Optional[Dict[str, Any]] = None

class GenerateLessonRequest(BaseModel):
    regenerate: bool = False
    extra_user_instruction: Optional[str] = None

class RagContextPreviewRequest(BaseModel):
    top_k: int = 8

# ---- API response bodies ----------------------------------------------------
class RoadmapNodeResponse(BaseModel):
    """API response shape for a roadmap node. Independent of the strict LLM
    output model (RoadmapNodeOut) so that pending two-phase nodes — which have
    no rag_task/queries yet — still serialize on GET /roadmaps/{id}."""
    id: str
    node_key: str
    order: int
    header: str
    display_title: str = ""
    description: str = ""
    learning_goal: str = ""
    prerequisites: List[str] = []
    estimated_difficulty: Difficulty = "medium"
    content_types_to_retrieve: List[ContentType] = []
    rag_task: Optional[RagTask] = None     # None for detail_status='pending' nodes
    completion_check: str = ""
    detail_status: str = "ready"           # two-phase: "ready" or "pending"
    canonical_topic: str = ""
    evidence_group_ids: List[str] = []
    source_chunk_ids: List[str] = []
    source_scope: Dict[str, Any] = {}
    coverage_score: float = 0.0
    coverage_status: Optional[str] = None
    coverage_version: int = 0
    # The requesting learner has finished this step's lesson. Always False for
    # an anonymous read; the roadmap unlocks step by step from these.
    completed: bool = False
    # A lesson has already been generated for this step (it was opened). Such
    # a step stays open even ahead of the current one, so nothing a learner
    # has already reached gets locked away.
    has_lesson: bool = False
    # Its quiz has already been generated: reopening it is free, so the
    # frontend shows the quiz's bamboo price only while this is False.
    has_quiz: bool = False

# Structure-phase node (Phase 3 two-phase planner): lean, detail_status=pending.
# The detail fields (description/learning_goal/rag_task/completion_check) are
# optional here because they're filled in lazily by /items/{node_id}/detail.
class RoadmapStructureNodeOut(BaseModel):
    id: str
    node_key: str
    order: int
    header: str
    display_title: str = ""
    estimated_difficulty: Difficulty = "medium"
    filters: RagFilters = RagFilters()
    detail_status: str = "pending"
    canonical_topic: str = ""
    evidence_group_ids: List[str] = []
    source_chunk_ids: List[str] = []
    source_scope: Dict[str, Any] = {}
    coverage_score: float = 0.0
    coverage_status: Optional[str] = None
    coverage_version: int = 0


class RoadmapStructureResponse(BaseModel):
    """Response for the two-phase structure endpoint. Nodes are lean
    (header + filters + detail_status='pending'); detail fields are absent and
    hydrated later via /items/{node_id}/detail."""
    roadmap_id: str
    type: str = "roadmap_structure"
    user_request: str
    detected_subject: Optional[str] = None
    detected_book: Optional[str] = None
    detected_grade: Optional[str] = None
    detected_scope: DetectedScope = DetectedScope()
    roadmap_title: str
    roadmap_summary: str = ""
    level: str
    nodes: List[RoadmapStructureNodeOut]
    next_action_label: Optional[str] = None
    needs_rebuild: bool = False
    replacement_roadmap_id: Optional[str] = None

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
    needs_rebuild: bool = False
    replacement_roadmap_id: Optional[str] = None

class RoadmapListItem(BaseModel):
    roadmap_id: str
    roadmap_title: str
    level: str
    user_request: str
    selected_book: Optional[str] = None
    selected_grade: Optional[str] = None
    created_at: str
    # Steps in the roadmap and how many the requesting learner has finished.
    node_count: int = 0
    completed_count: int = 0
    needs_rebuild: bool = False
    replacement_roadmap_id: Optional[str] = None


class RoadmapRebuildResponse(BaseModel):
    legacy_roadmap_id: str
    replacement_roadmap_id: str
    status: Literal["completed"] = "completed"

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
