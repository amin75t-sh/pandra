#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pydantic schemas and enums for the AdaptiveLearning module."""
from datetime import date, datetime
from enum import Enum
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

# ---- enums --------------------------------------------------------------
SessionStatus = Literal[
    "draft", "diagnostic", "roadmap_generating", "roadmap_review", "active",
    "assessment", "adaptation_review", "completed", "action_required"]
NodeType = Literal["learn", "practice", "review", "assessment"]
NodeStatus = Literal["locked", "ready", "in_progress", "completed", "needs_review"]
JobStatus = Literal[
    "queued", "retrieving_sources", "generating", "validating", "retrying",
    "succeeded", "failed"]
ProposalStatus = Literal["pending", "applied", "rejected"]
DeclaredLevel = Literal["weak", "average", "strong"]
SessionGoal = Literal["learn", "remediate", "exam_review"]


class EvidenceKind(str, Enum):
    """A real enum (not a Literal) so mastery_service can key its weight table
    and dispatch logic off `EvidenceKind.DIAGNOSTIC`-style attributes. Being a
    str subclass, it still round-trips through JSON/Pydantic/SQLAlchemy as the
    plain lowercase value."""
    DIAGNOSTIC = "diagnostic"
    MICRO_CHECK = "micro_check"
    NODE_ASSESSMENT = "node_assessment"
    FINAL_ASSESSMENT = "final_assessment"


# ---- session --------------------------------------------------------------
class CreateSessionRequest(BaseModel):
    book_id: str = Field(min_length=1)
    chapter_id: str = Field(min_length=1)
    topic_id: str = Field(min_length=1)
    goal: SessionGoal
    time_budget_minutes: Literal[30, 60, 90]
    target_date: Optional[date] = None
    declared_level: Optional[DeclaredLevel] = None


class SessionResponse(BaseModel):
    id: str
    book_id: str
    chapter_id: str
    topic_id: str
    goal: SessionGoal
    time_budget_minutes: int
    target_date: Optional[date] = None
    declared_level: Optional[DeclaredLevel] = None
    status: SessionStatus
    current_roadmap_version_id: Optional[str] = None
    roadmap_version: int
    created_at: datetime


# ---- diagnostic -------------------------------------------------------------
class DiagnosticSkipRequest(BaseModel):
    declared_level: DeclaredLevel


class DiagnosticQuestionOut(BaseModel):
    """No `correct_answer`/answer key — that never leaves the server."""
    id: str
    skill_id: str
    type: Literal["multiple_choice", "boolean", "numeric", "short_answer"]
    prompt: str
    options: list[str] = []


class DiagnosticResponse(BaseModel):
    id: str
    questions: list[DiagnosticQuestionOut]


class DiagnosticAnswer(BaseModel):
    question_id: str
    answer: Any


class DiagnosticSubmitRequest(BaseModel):
    answers: list[DiagnosticAnswer]


class SkillResult(BaseModel):
    skill_id: str
    score: float
    confidence: float


class DiagnosticResultResponse(BaseModel):
    id: str
    skills: list[SkillResult]
    status: SessionStatus


# ---- roadmap versions -------------------------------------------------------
class RoadmapNodeOut(BaseModel):
    id: str
    node_key: str
    order: int
    skill_ids: list[str]
    target_skill_id: str
    prerequisite_skill_ids: list[str] = []
    learning_objective: str
    node_type: NodeType
    estimated_minutes: int
    prerequisites: list[str] = []
    mastery_target: int
    status: NodeStatus


class RoadmapVersionResponse(BaseModel):
    id: str
    session_id: str
    version: int
    source: Literal["generated", "adapted"]
    status: Literal["preview", "active", "archived"]
    total_minutes: int
    nodes: list[RoadmapNodeOut]


class ActivateRoadmapRequest(BaseModel):
    version_id: str
    expected_version: int


# ---- staged lessons -----------------------------------------------------------
class LessonStageOut(BaseModel):
    """`content` is the stage's public payload — the repository layer strips
    any answer key (e.g. a question stage's `correct_index`) before this is
    built; never populate it from a raw LessonStage.content dict."""
    id: str
    order: int
    kind: str
    content: dict[str, Any]
    status: str
    source_chunk_ids: list[str] = []


class SourcePackEntry(BaseModel):
    """One retrieved chunk from a lesson version's immutable source pack —
    lets the UI show "از کجای کتاب؟" for a stage without re-retrieving."""
    chunk_id: str
    book: Optional[str] = None
    chapter: Optional[str] = None
    page_start: Optional[int] = None
    page_end: Optional[int] = None


class LessonVersionResponse(BaseModel):
    id: str
    node_id: str
    version: int
    status: str
    stages: list[LessonStageOut]
    source_pack: list[SourcePackEntry] = []


class SubmitAttemptRequest(BaseModel):
    answer: dict[str, Any]


class MasteryEvidenceOut(BaseModel):
    kind: str
    result_percent: float


class StageTransitionResponse(BaseModel):
    stage_status: str
    node_status: NodeStatus
    next_node_id: Optional[str] = None
    session_status: SessionStatus


class AttemptResultResponse(BaseModel):
    stage_id: str
    is_correct: bool
    next_action: Literal["continue", "hint", "simpler_explanation", "remedial_stage"]
    attempt_number: int
    mastery_evidence: Optional[MasteryEvidenceOut] = None
    stage_status: str
    node_status: NodeStatus
    next_node_id: Optional[str] = None
    session_status: SessionStatus


# ---- adaptation proposals -----------------------------------------------------
class AdaptationOperationOut(BaseModel):
    id: str
    type: Literal["add_node", "remove_node", "move_node", "change_duration"]
    reason: str
    time_delta_minutes: int
    skill_id: Optional[str] = None
    node_id: Optional[str] = None
    before_node_id: Optional[str] = None
    node: Optional[dict[str, Any]] = None
    new_order: Optional[int] = None
    delta_minutes: Optional[int] = None


class AdaptationProposalResponse(BaseModel):
    id: str
    session_id: str
    status: ProposalStatus
    operations: list[AdaptationOperationOut]


class ApplyProposalRequest(BaseModel):
    operation_ids: list[str] = Field(default_factory=list)
    expected_version: int


# ---- generation jobs ---------------------------------------------------------
class GenerationJobResponse(BaseModel):
    id: str
    kind: str
    status: JobStatus
    progress_percent: int
    error_code: Optional[str] = None
    created_at: datetime
    updated_at: datetime
