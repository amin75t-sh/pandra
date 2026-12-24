#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Resumable, textbook-grounded staged lessons.

Reuses the existing stateless generators (ai.rag.lesson_generator,
ai.rag.quiz_generator) and grounding validators (backend.app.validation) —
the same ones the legacy roadmap-lesson flow uses — rather than duplicating
them. What's new here is turning one generated lesson into an ordered set of
LessonStage rows, each checked against an immutable per-version source pack,
plus deterministic structured grading with a 3-strikes remedial path.

v1 simplification: all stages for a lesson version are generated synchronously
in one call (the "next stage pre-generated in background" latency
optimization in 03-staged-lesson-engine.md is not implemented — every stage
is ready immediately, just not shown to the student until the prior one is
answered).
"""
import hashlib
from dataclasses import dataclass
from typing import Optional

from ai.rag.lesson_generator import generate_lesson
from ai.rag.quiz_generator import generate_quiz
from backend.app.config import settings
from backend.app.models.adaptive_learning import (
    AdaptiveRoadmapNode, LearningSession, LessonStage, LessonVersion, RoadmapVersion)
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.schemas.adaptive_learning import EvidenceKind
from backend.app.schemas.roadmaps import LessonOutput
from backend.app.services.adaptive_metrics import metrics, seconds_since
from backend.app.services.mastery_service import classify_mastery, update_mastery
from backend.app.services.roadmap_rag_context_service import (
    RoadmapRagContextService, canonical_source_filters)
from backend.app.validation import (
    sanitize_lesson_grounding, sanitize_quiz_grounding,
    validate_evidence_map_against_rag_context, validate_no_fake_page_numbers,
    validate_sources_against_rag_context)

_DIFFICULTY_BY_NODE_TYPE = {"learn": "easy", "practice": "medium",
                           "review": "medium", "assessment": "hard"}


class UngroundedLesson(Exception):
    """A stage (or the lesson it came from) cites a source chunk that isn't
    in that lesson version's saved source pack."""


@dataclass
class MasteryEvidenceInfo:
    kind: str
    result_percent: float


@dataclass
class AttemptResponse:
    stage_id: str
    is_correct: bool
    next_action: str  # continue | hint | simpler_explanation | remedial_stage
    attempt_number: int
    mastery_evidence: Optional[MasteryEvidenceInfo] = None
    stage_status: str = "ready"
    node_status: str = "in_progress"
    next_node_id: Optional[str] = None
    session_status: str = "active"


@dataclass
class StageTransition:
    stage_status: str
    node_status: str
    next_node_id: Optional[str]
    session_status: str


class AdaptiveLessonService:
    def __init__(self, repo: AdaptiveLearningRepository,
                rag: Optional[RoadmapRagContextService] = None,
                learning=None):
        self.repo = repo
        self.rag = rag or RoadmapRagContextService()
        self.learning = learning

    # ---- generation -----------------------------------------------------
    def prepare_lesson(self, session: LearningSession,
                       node: AdaptiveRoadmapNode) -> LessonVersion:
        existing = self.repo.get_latest_ready_lesson_version(node.id)
        if existing is not None:
            return existing

        if node.status == "ready":
            node.status = "in_progress"
            self.repo.db.commit()

        rag_context = self._retrieve(session, node)
        source_pack = self._build_source_pack(rag_context)
        version = self.repo.create_lesson_version(session.id, node.id, source_pack)

        lesson = self._generate_lesson_content(session, node, rag_context)
        quiz = self._generate_question(session, node, rag_context)

        order = 1
        for step in lesson.get("lesson_steps", []):
            self.save_stage(version, {
                "kind": "explanation",
                "content": {"header": step.get("header", ""),
                           "explanation": step.get("explanation", "")},
                "source_chunk_ids": step.get("source_chunk_ids", []),
            }, order=order)
            order += 1

        worked_example = lesson.get("worked_example")
        if worked_example:
            example_sources = [c["chunk_id"] for c in rag_context.get("chunks", [])[:1]]
            self.save_stage(version, {
                "kind": "example", "content": worked_example,
                "source_chunk_ids": example_sources,
            }, order=order)
            order += 1

        questions = quiz.get("questions") or []
        if questions:
            q = questions[0]
            self.save_stage(version, {
                "kind": "question",
                "content": {"prompt": q["question"], "options": q["options"],
                           "correct_index": q["correct_index"], "type": "multiple_choice"},
                "source_chunk_ids": q.get("source_chunk_ids", []),
            }, order=order)
            order += 1

        self.save_stage(version, {
            "kind": "summary",
            "content": {"text": lesson.get("short_intro") or node.learning_objective},
            "source_chunk_ids": [],
        }, order=order)

        return self.repo.set_lesson_version_status(version, "ready")

    def save_stage(self, version: LessonVersion, stage: dict, order: int) -> LessonStage:
        pack_ids = {c["chunk_id"] for c in version.source_pack}
        cited = set(stage.get("source_chunk_ids") or [])
        if cited - pack_ids:
            raise UngroundedLesson(
                f"stage cites chunks outside the source pack: {sorted(cited - pack_ids)}")
        return self.repo.add_lesson_stage(version.id, order, stage["kind"], stage["content"],
                                          list(cited))

    def _retrieve(self, session: LearningSession, node: AdaptiveRoadmapNode) -> dict:
        if getattr(session, "primary_scope", None):
            from backend.app.services.primary.learning import PrimaryLearning
            learning = self.learning or PrimaryLearning()
            scope = learning.session_scope(session)
            return learning.rag_context(
                scope, node.learning_objective or session.topic_id)
        rag_task = {
            "action": "explain_step_by_step",
            "retrieval_query": node.learning_objective or session.topic_id,
            "retrieval_queries": [node.learning_objective or session.topic_id],
            "filters": canonical_source_filters(
                session.book_id, session.chapter_id, session.topic_id),
        }
        return self.rag.retrieve(rag_task)

    @staticmethod
    def _build_source_pack(rag_context: dict) -> list[dict]:
        return [{
            "chunk_id": c.get("chunk_id"), "book": c.get("book"), "grade": c.get("grade"),
            "chapter": c.get("chapter"), "page_start": c.get("page_start"),
            "page_end": c.get("page_end"), "score": c.get("score"),
            "text_hash": hashlib.sha256((c.get("text") or "").encode("utf-8")).hexdigest(),
        } for c in rag_context.get("chunks", [])]

    def _generate_lesson_content(self, session: LearningSession, node: AdaptiveRoadmapNode,
                                 rag_context: dict) -> dict:
        payload = {
            "role": "student",
            "user_request": node.learning_objective,
            "selected_book": session.book_id,
            "roadmap_item": {
                "id": node.node_key, "header": node.learning_objective,
                "description": node.learning_objective,
                "learning_goal": node.learning_objective, "prerequisites": [],
                "estimated_difficulty": _DIFFICULTY_BY_NODE_TYPE.get(node.node_type, "medium"),
                "content_types_to_retrieve": [], "rag_task": {}, "completion_check": "",
            },
            "rag_context": rag_context,
            "max_tokens": settings.ROADMAP_LESSON_MAX_TOKENS,
        }
        lesson = generate_lesson(payload)
        lesson = sanitize_lesson_grounding(lesson, rag_context, node.node_key)
        validate_sources_against_rag_context(lesson, rag_context)
        validate_evidence_map_against_rag_context(lesson, rag_context)
        validate_no_fake_page_numbers(lesson, rag_context)
        LessonOutput.model_validate(lesson)
        return lesson

    def _generate_question(self, session: LearningSession, node: AdaptiveRoadmapNode,
                           rag_context: dict) -> dict:
        quiz = generate_quiz({
            "role": "student",
            "roadmap_item": {"id": node.node_key, "header": node.learning_objective,
                             "learning_goal": node.learning_objective,
                             "estimated_difficulty": _DIFFICULTY_BY_NODE_TYPE.get(
                                 node.node_type, "medium")},
            "rag_context": rag_context, "num_questions": 1,
            "max_tokens": settings.ROADMAP_QUIZ_MAX_TOKENS,
        })
        return sanitize_quiz_grounding(quiz, rag_context, node.node_key)

    # ---- attempts ---------------------------------------------------------
    def submit_attempt(self, stage: LessonStage, node: AdaptiveRoadmapNode, user_id: str,
                       answer: dict) -> AttemptResponse:
        is_correct = self._grade(stage, answer)
        attempt_number = self.repo.count_attempts(stage.id, user_id) + 1

        evidence: Optional[MasteryEvidenceInfo] = None
        if is_correct:
            next_action = "continue"
            evidence = self._record_evidence(node, 100.0)
            transition = self.complete_stage(stage, node)
        elif attempt_number == 1:
            next_action = "hint"
        elif attempt_number == 2:
            next_action = "simpler_explanation"
        else:
            next_action = "remedial_stage"
            self._append_remedial_stage(stage)
            evidence = self._record_evidence(node, 0.0)

        if not is_correct:
            transition = StageTransition(stage.status, node.status, None,
                                         self._session_status_for_node(node))

        self.repo.add_attempt(stage.id, user_id, answer, is_correct, attempt_number, next_action)
        return AttemptResponse(stage_id=stage.id, is_correct=is_correct, next_action=next_action,
                               attempt_number=attempt_number, mastery_evidence=evidence,
                               stage_status=transition.stage_status,
                               node_status=transition.node_status,
                               next_node_id=transition.next_node_id,
                               session_status=transition.session_status)

    def complete_stage(self, stage: LessonStage,
                       node: AdaptiveRoadmapNode) -> StageTransition:
        version = self.repo.db.get(LessonVersion, stage.lesson_version_id)
        session = self.repo.db.get(LearningSession, version.session_id)
        if stage.status != "completed":
            stage.status = "completed"

        stages = self.repo.get_stages(version.id)
        if all(item.status == "completed" for item in stages):
            node.status = "completed"
            roadmap = self.repo.db.get(RoadmapVersion, node.roadmap_version_id)
            nodes = self.repo.get_nodes(roadmap.id)
            next_node = next((item for item in nodes if item.order > node.order
                              and item.status != "completed"), None)
            if next_node is None:
                session.status = "adaptation_review"
            else:
                next_node.status = "ready"
                session.status = "active"
        else:
            node.status = "in_progress"
            next_node = None
        self.repo.db.commit()
        return StageTransition(stage.status, node.status,
                               next_node.id if next_node else None, session.status)

    def _session_status_for_node(self, node: AdaptiveRoadmapNode) -> str:
        session_id = self._session_id_for_node(node)
        session = self.repo.db.get(LearningSession, session_id)
        return session.status

    def _record_evidence(self, node: AdaptiveRoadmapNode, result_percent: float
                         ) -> MasteryEvidenceInfo:
        session_id = self._session_id_for_node(node)
        for skill_id in (node.skill_ids or [node.node_key]):
            current = self.repo.get_mastery_state(session_id, skill_id)
            updated = update_mastery(current, result_percent, EvidenceKind.MICRO_CHECK)
            self.repo.save_mastery_state(session_id, skill_id, updated)
            self.repo.add_mastery_evidence(session_id, skill_id, EvidenceKind.MICRO_CHECK,
                                           result_percent)
            if classify_mastery(updated) == "mastered":
                self._emit_mastery_reached(session_id, skill_id, updated)
        return MasteryEvidenceInfo(kind=EvidenceKind.MICRO_CHECK.value,
                                   result_percent=result_percent)

    def _emit_mastery_reached(self, session_id: str, skill_id: str, state) -> None:
        session = self.repo.db.get(LearningSession, session_id)
        duration = seconds_since(session.created_at) if session else None
        metrics.emit("mastery_reached", session_id=session_id,
                     topic_id=session.topic_id if session else None, skill_id=skill_id,
                     score=state.score, confidence=state.confidence, duration_seconds=duration)

    def _session_id_for_node(self, node: AdaptiveRoadmapNode) -> str:
        # AdaptiveRoadmapNode -> RoadmapVersion -> LearningSession.
        rv = self.repo.db.get(RoadmapVersion, node.roadmap_version_id)
        return rv.session_id

    @staticmethod
    def _grade(stage: LessonStage, answer: dict) -> bool:
        content = stage.content or {}
        given = answer.get("choice", answer.get("answer"))
        if content.get("type") == "multiple_choice":
            return isinstance(given, int) and given == content.get("correct_index")
        return False

    def _append_remedial_stage(self, stage: LessonStage) -> LessonStage:
        """Deterministic remedial content: re-present the grounded material
        that led into this question, flagged as a remediation. AI-authored
        remedial text is an optional future enhancement, not required for a
        grounded, gradable remedial step."""
        version = self.repo.db.get(LessonVersion, stage.lesson_version_id)
        prior_stages = self.repo.get_stages(version.id)
        explanations = [s for s in prior_stages if s.kind == "explanation"]
        source = explanations[-1] if explanations else stage
        next_order = max((s.order for s in prior_stages), default=0) + 1
        stage.status = "completed"
        remedial = self.repo.add_lesson_stage(
            version.id, next_order, "remedial",
            {"header": "مرور دوباره", "explanation": source.content.get("explanation", "")},
            source.source_chunk_ids)
        self.repo.add_lesson_stage(
            version.id, next_order + 1, "question", dict(stage.content or {}),
            list(stage.source_chunk_ids or []))
        return remedial
