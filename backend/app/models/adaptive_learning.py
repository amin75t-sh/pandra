#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy models for the AdaptiveLearning module: one session per topic,
moving through diagnosis, a versioned roadmap, staged lessons grounded in the
textbook, deterministic mastery tracking, and user-approved adaptation.

Same conventions as the roadmap module — String(36) UUID ids, naive-UTC
DateTime, JSON columns for flexible/LLM-shaped payloads."""
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    String, Integer, Float, Boolean, Text, JSON, DateTime, Date, ForeignKey,
    Index, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LearningSession(Base):
    """The root of one student's adaptive-learning run for a single topic.
    Holds the pointer to whichever RoadmapVersion is currently active."""
    __tablename__ = "learning_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    book_id: Mapped[str] = mapped_column(String(120))
    chapter_id: Mapped[str] = mapped_column(String(120))
    topic_id: Mapped[str] = mapped_column(String(120))
    goal: Mapped[str] = mapped_column(String(20))  # learn | remediate | exam_review
    time_budget_minutes: Mapped[int] = mapped_column(Integer)
    target_date: Mapped[Optional[datetime]] = mapped_column(Date, nullable=True)
    declared_level: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    skill_blueprint: Mapped[list] = mapped_column(JSON, default=list)
    primary_scope: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    # draft -> diagnostic -> roadmap_generating -> roadmap_review -> active ->
    # assessment -> adaptation_review -> completed, or action_required on error.
    status: Mapped[str] = mapped_column(String(24), default="draft")
    # use_alter: this FK and RoadmapVersion.session_id form a cycle between the
    # two tables, which SQLite's DDL can't order without a deferred ALTER.
    current_roadmap_version_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("roadmap_versions.id", ondelete="SET NULL", use_alter=True,
                   name="fk_learning_sessions_current_roadmap_version_id"),
        nullable=True)
    # Bumped on every current_roadmap_version_id change; guards
    # activate/apply-proposal against a stale expected_version.
    roadmap_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    __table_args__ = (
        Index("learning_sessions_user_created_idx", "user_id", "created_at"),
    )


class DiagnosticAttempt(Base):
    """One diagnostic run: the questions shown (no answer keys), the answers
    submitted, and the per-skill results derived from grading them."""
    __tablename__ = "diagnostic_attempts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"), index=True)
    questions: Mapped[list] = mapped_column(JSON, default=list)
    answers: Mapped[list] = mapped_column(JSON, default=list)
    skill_results: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="in_progress")  # in_progress|submitted|skipped
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RoadmapVersion(Base):
    """An immutable snapshot of a session's roadmap. New versions are created
    on generation and on adaptation; old versions are kept for history."""
    __tablename__ = "roadmap_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)  # monotonic per session, starts at 1
    source: Mapped[str] = mapped_column(String(16))  # generated | adapted
    status: Mapped[str] = mapped_column(String(16), default="preview")  # preview|active|archived
    total_minutes: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    __table_args__ = (
        UniqueConstraint("session_id", "version", name="roadmap_versions_session_version_uq"),
    )


class AdaptiveRoadmapNode(Base):
    """One stage of a roadmap version: a target skill, a measurable objective,
    and the textbook chunks its content is allowed to be grounded in."""
    __tablename__ = "adaptive_roadmap_nodes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    roadmap_version_id: Mapped[str] = mapped_column(
        ForeignKey("roadmap_versions.id", ondelete="CASCADE"), index=True)
    node_key: Mapped[str] = mapped_column(String(120))
    order: Mapped[int] = mapped_column(Integer)
    skill_ids: Mapped[list] = mapped_column(JSON, default=list)
    target_skill_id: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    prerequisite_skill_ids: Mapped[list] = mapped_column(JSON, default=list)
    learning_objective: Mapped[str] = mapped_column(Text, default="")
    node_type: Mapped[str] = mapped_column(String(16))  # learn|practice|review|assessment
    estimated_minutes: Mapped[int] = mapped_column(Integer, default=0)
    prerequisites: Mapped[list] = mapped_column(JSON, default=list)  # node_keys
    mastery_target: Mapped[int] = mapped_column(Integer, default=70)
    source_chunk_ids: Mapped[list] = mapped_column(JSON, default=list)
    # locked|ready|in_progress|completed|needs_review
    status: Mapped[str] = mapped_column(String(16), default="locked")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class SkillMastery(Base):
    """The current deterministic mastery state of one skill within one
    session. Recomputed only by mastery_service, never by the LLM."""
    __tablename__ = "skill_masteries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"), index=True)
    skill_id: Mapped[str] = mapped_column(String(120))
    score: Mapped[float] = mapped_column(Float, default=0.0)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    __table_args__ = (
        UniqueConstraint("session_id", "skill_id", name="skill_masteries_session_skill_uq"),
    )


class MasteryEvidence(Base):
    """One graded result that moved a skill's mastery — an immutable audit
    trail, distinct from the mutable SkillMastery rollup."""
    __tablename__ = "mastery_evidence"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"), index=True)
    skill_id: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))  # diagnostic|micro_check|node_assessment|final_assessment
    result_percent: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class LessonVersion(Base):
    """One generation of a node's lesson. `source_pack` is an immutable
    snapshot of the retrieved chunks used to ground every stage, saved once so
    later re-retrieval never changes what an already-shown lesson cites."""
    __tablename__ = "lesson_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"), index=True)
    node_id: Mapped[str] = mapped_column(
        ForeignKey("adaptive_roadmap_nodes.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    source_pack: Mapped[list] = mapped_column(JSON, default=list)
    prompt_version: Mapped[str] = mapped_column(String(40), default="")
    model_name: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(16), default="generating")  # generating|ready|failed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class LessonStage(Base):
    """One 5-10 minute chunk of a lesson version. `source_chunk_ids` must be a
    subset of its LessonVersion's source_pack — enforced by the lesson
    service before a stage is ever saved."""
    __tablename__ = "lesson_stages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    lesson_version_id: Mapped[str] = mapped_column(
        ForeignKey("lesson_versions.id", ondelete="CASCADE"), index=True)
    order: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))  # explanation|example|question|feedback|summary
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    source_chunk_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|ready
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class LearningAttempt(Base):
    """One graded answer to a question-kind lesson stage."""
    __tablename__ = "learning_attempts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    stage_id: Mapped[str] = mapped_column(
        ForeignKey("lesson_stages.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    answer: Mapped[dict] = mapped_column(JSON, default=dict)
    is_correct: Mapped[bool] = mapped_column(Boolean, default=False)
    attempt_number: Mapped[int] = mapped_column(Integer, default=1)
    # hint|simpler_explanation|remedial_stage|continue
    feedback_action: Mapped[str] = mapped_column(String(24), default="continue")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class AdaptationProposal(Base):
    """A deterministic, versioned set of proposed roadmap operations. Nothing
    here is applied until the student selects operations and confirms."""
    __tablename__ = "adaptation_proposals"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"), index=True)
    base_roadmap_version_id: Mapped[str] = mapped_column(
        ForeignKey("roadmap_versions.id", ondelete="CASCADE"))
    operations: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|applied|rejected
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class GenerationJob(Base):
    """Durable record of one long-running generation task, independent of
    whatever queue library runs it — the API and worker both read/write this
    row, so a worker restart never loses job state."""
    __tablename__ = "generation_jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(24))  # roadmap|lesson_stage|adaptation
    status: Mapped[str] = mapped_column(String(20), default="queued")
    idempotency_key: Mapped[str] = mapped_column(String(120))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    primary_scope: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    progress_percent: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    lease_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    __table_args__ = (
        UniqueConstraint("owner_id", "idempotency_key",
                         name="generation_jobs_owner_idempotency_uq"),
    )

    @property
    def release_id(self):
        scope = self.primary_scope or {}
        return scope.get("release_id") if isinstance(scope, dict) else None
