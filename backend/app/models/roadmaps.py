#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy models for the Roadmap Module (roadmaps, nodes, lessons, snapshots)."""
import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, Integer, Float, Text, JSON, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.app.database import Base

def _uuid() -> str:
    return str(uuid.uuid4())

def _now() -> datetime:
    return datetime.now(timezone.utc)

class Roadmap(Base):
    __tablename__ = "roadmaps"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    session_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    type: Mapped[str] = mapped_column(String(40), default="learning_roadmap")
    user_request: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(32), default="student")
    selected_book: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    selected_grade: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    detected_subject: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    detected_book: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    detected_grade: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    detected_chapter: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    detected_lesson: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    detected_topic: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    roadmap_title: Mapped[str] = mapped_column(Text, default="")
    roadmap_summary: Mapped[str] = mapped_column(Text, default="")
    level: Mapped[str] = mapped_column(String(20), default="beginner")
    next_action_label: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    raw_llm_output: Mapped[dict] = mapped_column(JSON, default=dict)
    primary_scope: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    nodes: Mapped[list["RoadmapNode"]] = relationship(
        back_populates="roadmap", cascade="all, delete-orphan",
        order_by="RoadmapNode.order")

class RoadmapNode(Base):
    __tablename__ = "roadmap_nodes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    roadmap_id: Mapped[str] = mapped_column(ForeignKey("roadmaps.id", ondelete="CASCADE"))
    node_key: Mapped[str] = mapped_column(String(120))
    order: Mapped[int] = mapped_column(Integer)
    header: Mapped[str] = mapped_column(Text)
    # Freeform, LLM-authored short title for UI display — decoupled from
    # `header`, which stays strictly grounded (word-overlap validated against
    # canonical_topic) so evidence checking never fights readability. Empty on
    # nodes created before this field existed; the API falls back to `header`.
    display_title: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    learning_goal: Mapped[str] = mapped_column(Text, default="")
    prerequisites: Mapped[list] = mapped_column(JSON, default=list)
    estimated_difficulty: Mapped[str] = mapped_column(String(20), default="medium")
    content_types_to_retrieve: Mapped[list] = mapped_column(JSON, default=list)
    rag_task: Mapped[dict] = mapped_column(JSON, default=dict)
    completion_check: Mapped[str] = mapped_column(Text, default="")
    # Two-phase planner: "ready" = detail present (single-phase nodes default to
    # this), "pending" = structure-only node whose detail must be hydrated on
    # click via /items/{node_id}/detail.
    detail_status: Mapped[str] = mapped_column(String(16), default="ready")
    canonical_topic: Mapped[str] = mapped_column(Text, default="")
    evidence_group_ids: Mapped[list] = mapped_column(JSON, default=list)
    source_chunk_ids: Mapped[list] = mapped_column(JSON, default=list)
    source_scope: Mapped[dict] = mapped_column(JSON, default=dict)
    coverage_score: Mapped[float] = mapped_column(Float, default=0.0)
    coverage_status: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, index=True)
    coverage_version: Mapped[int] = mapped_column(Integer, default=0, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    roadmap: Mapped["Roadmap"] = relationship(back_populates="nodes")

class RoadmapItemLesson(Base):
    __tablename__ = "roadmap_item_lessons"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    roadmap_id: Mapped[str] = mapped_column(ForeignKey("roadmaps.id", ondelete="CASCADE"))
    roadmap_node_id: Mapped[str] = mapped_column(
        ForeignKey("roadmap_nodes.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(60), default="textbook_lesson_from_roadmap_item")
    title: Mapped[str] = mapped_column(Text, default="")
    student_level: Mapped[str] = mapped_column(String(20), default="beginner")
    short_intro: Mapped[str] = mapped_column(Text, default="")
    lesson_steps: Mapped[list] = mapped_column(JSON, default=list)
    formula_box: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    worked_example: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    common_mistakes: Mapped[list] = mapped_column(JSON, default=list)
    quick_check: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    sources: Mapped[list] = mapped_column(JSON, default=list)
    evidence_map: Mapped[list] = mapped_column(JSON, default=list)
    next_action: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    context_status: Mapped[str] = mapped_column(String(20), default="insufficient")
    grounding_status: Mapped[str] = mapped_column(String(30), default="not_enough_rag_context")
    rag_context_request: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    suggested_retrieval_queries: Mapped[list] = mapped_column(JSON, default=list)
    raw_llm_output: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

class RoadmapItemQuiz(Base):
    __tablename__ = "roadmap_item_quizzes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    roadmap_id: Mapped[str] = mapped_column(ForeignKey("roadmaps.id", ondelete="CASCADE"))
    roadmap_node_id: Mapped[str] = mapped_column(
        ForeignKey("roadmap_nodes.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(60), default="roadmap_item_quiz")
    questions: Mapped[list] = mapped_column(JSON, default=list)
    context_status: Mapped[str] = mapped_column(String(20), default="insufficient")
    grounding_status: Mapped[str] = mapped_column(String(30), default="not_enough_rag_context")
    suggested_retrieval_queries: Mapped[list] = mapped_column(JSON, default=list)
    raw_llm_output: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

class RoadmapRagContextSnapshot(Base):
    __tablename__ = "roadmap_rag_context_snapshots"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    lesson_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("roadmap_item_lessons.id", ondelete="SET NULL"), nullable=True)
    roadmap_id: Mapped[str] = mapped_column(ForeignKey("roadmaps.id", ondelete="CASCADE"))
    roadmap_node_id: Mapped[str] = mapped_column(
        ForeignKey("roadmap_nodes.id", ondelete="CASCADE"))
    retrieval_status: Mapped[str] = mapped_column(String(20))
    retrieval_method: Mapped[str] = mapped_column(String(60))
    queries_used: Mapped[list] = mapped_column(JSON, default=list)
    filters_used: Mapped[dict] = mapped_column(JSON, default=dict)
    chunk_refs: Mapped[list] = mapped_column(JSON, default=list)   # ids+meta+score
    scores: Mapped[list] = mapped_column(JSON, default=list)
    anchor_chunk_ids: Mapped[list] = mapped_column(JSON, default=list)
    appended_chunk_ids: Mapped[list] = mapped_column(JSON, default=list)
    score_provenance: Mapped[list] = mapped_column(JSON, default=list)
    coverage_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class RoadmapCoverageSnapshot(Base):
    __tablename__ = "roadmap_coverage_snapshots"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    roadmap_id: Mapped[str] = mapped_column(
        ForeignKey("roadmaps.id", ondelete="CASCADE"), unique=True, index=True)
    subject: Mapped[str] = mapped_column(String(80), index=True)
    requested_topic: Mapped[str] = mapped_column(Text)
    manifest_json: Mapped[dict] = mapped_column(JSON)
    retrieval_method: Mapped[str] = mapped_column(String(80))
    coverage_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class RoadmapReplacement(Base):
    __tablename__ = "roadmap_replacements"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    legacy_roadmap_id: Mapped[str] = mapped_column(
        ForeignKey("roadmaps.id", ondelete="CASCADE"), unique=True, index=True)
    replacement_roadmap_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("roadmaps.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
