#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Diagnostic quiz: reuses the existing textbook-grounded MCQ generator
(ai.rag.quiz_generator, via RoadmapRagContextService for retrieval) scoped to
a session's book/chapter/topic instead of a roadmap node. Grading and mastery
updates are deterministic — the LLM never decides correctness.

v1 simplification: every diagnostic question is tagged with the session's own
topic as its skill_id (matching the "one topic per session" scope in
00-overview.md's locked decisions); per-prerequisite skill breakdown is a
later refinement, not required for the session/diagnostic state machine this
service exists to drive.
"""
from datetime import datetime, timezone
from typing import Optional

from ai.rag.quiz_generator import generate_quiz
from ai.rag.roadmap_planner import plan_roadmap_structure
from backend.app.config import settings
from backend.app.models.adaptive_learning import DiagnosticAttempt, LearningSession
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.schemas.adaptive_learning import (
    DiagnosticAnswer, DiagnosticQuestionOut, DiagnosticResponse,
    DiagnosticResultResponse, EvidenceKind, SkillResult)
from backend.app.services.adaptive_metrics import metrics, seconds_since
from backend.app.services.mastery_service import classify_mastery, update_mastery
from backend.app.services.roadmap_rag_context_service import (
    RoadmapRagContextService, canonical_source_filters)
from backend.app.services.topic_skill_blueprint_service import build_topic_skill_blueprint
from backend.app.services.adaptive_roadmap_service import (
    adaptive_time_budget, fit_structure_to_budget)

_MIN_QUESTIONS = 5
_MAX_QUESTIONS = 8


def _now() -> datetime:
    return datetime.now(timezone.utc)


class DiagnosticService:
    def __init__(self, repo: AdaptiveLearningRepository,
                rag: Optional[RoadmapRagContextService] = None,
                learning=None):
        self.repo = repo
        self.rag = rag or RoadmapRagContextService()
        self.learning = learning

    def start(self, session: LearningSession) -> tuple[DiagnosticResponse, bool]:
        """Returns `(response, generated)`. `generated` is False when a
        pending (unsubmitted) attempt already existed and was handed back
        instead of regenerated — the caller (the route handler) uses it to
        decide whether this call actually did chargeable work.

        `diagnostic/start` is charged (`ADAPTIVE_GENERATE`, plain key, not
        CheckOnly) exactly when it generates: `create → start` and
        `submit → start` are NOT a bounded sequence the way an earlier
        ruling on this branch assumed — `create_session` and `submit` are
        both cheap/CheckOnly, so leaving `start` uncharged made
        `create → start → create → start …` (or `submit → start → submit →
        start …`, since `submit` accepts and terminalizes on an empty
        answer list) unbounded free generation. The idempotency guard below
        still matters independently: it is what makes RE-OPENING an
        already-generated diagnostic free, so a spent quota does not strand
        a learner who merely re-requests the same in-progress attempt (a
        refresh, a retry, a second tab).
        """
        existing = self.repo.get_latest_diagnostic_attempt(session.id)
        if existing is not None and existing.status != "submitted":
            return self._to_response(existing), False

        blueprint = list(session.skill_blueprint or [])
        if not blueprint:
            structure = plan_roadmap_structure(
                session.topic_id, role="student", selected_book=session.book_id,
                selected_grade=None)
            base_budget, _ = adaptive_time_budget(session.time_budget_minutes)
            structure = fit_structure_to_budget(structure, base_budget)
            blueprint = build_topic_skill_blueprint(structure, session.topic_id)
            self.repo.save_skill_blueprint(session, blueprint)
        if getattr(session, "primary_scope", None):
            from backend.app.services.primary.learning import PrimaryLearning
            learning = self.learning or PrimaryLearning()
            scope = learning.session_scope(session)
            rag_context = learning.rag_context(scope, session.topic_id)
        else:
            rag_task = {
                "action": "practice",
                "retrieval_query": session.topic_id,
                "retrieval_queries": [session.topic_id],
                "filters": canonical_source_filters(
                    session.book_id, session.chapter_id, session.topic_id),
            }
            rag_context = self.rag.retrieve(rag_task)
        quiz = generate_quiz({
            "role": "student",
            "roadmap_item": {"id": session.topic_id, "header": session.topic_id,
                             "learning_goal": "", "estimated_difficulty": "medium"},
            "rag_context": rag_context,
            "num_questions": _MAX_QUESTIONS,
            "max_tokens": settings.ROADMAP_QUIZ_MAX_TOKENS,
        })
        raw_questions = (quiz.get("questions") or [])[:_MAX_QUESTIONS]
        questions = [
            {"id": f"q{i + 1}",
             "skill_id": (blueprint[i % len(blueprint)]["target_skill_id"]
                          if blueprint else session.topic_id),
             "type": "multiple_choice",
             "prompt": q.get("question", ""), "options": q.get("options", []),
             "correct_index": q.get("correct_index", 0)}
            for i, q in enumerate(raw_questions)
        ]
        attempt = self.repo.create_diagnostic_attempt(session.id, questions)
        self.repo.set_status(session, "diagnostic")
        return self._to_response(attempt), True

    def submit(self, session: LearningSession,
              answers: list[DiagnosticAnswer]) -> DiagnosticResultResponse:
        attempt = self.repo.get_latest_diagnostic_attempt(session.id)
        answer_by_question = {a.question_id: a.answer for a in answers}
        per_skill: dict[str, list[float]] = {}
        for q in attempt.questions:
            given = answer_by_question.get(q["id"])
            is_correct = isinstance(given, int) and given == q.get("correct_index")
            per_skill.setdefault(q["skill_id"], []).append(100.0 if is_correct else 0.0)

        skills: list[SkillResult] = []
        for skill_id, results in per_skill.items():
            result_percent = sum(results) / len(results)
            current = self.repo.get_mastery_state(session.id, skill_id)
            updated = update_mastery(current, result_percent, EvidenceKind.DIAGNOSTIC)
            self.repo.save_mastery_state(session.id, skill_id, updated)
            self.repo.add_mastery_evidence(session.id, skill_id, EvidenceKind.DIAGNOSTIC,
                                           result_percent)
            if classify_mastery(updated) == "mastered":
                metrics.emit("mastery_reached", session_id=session.id, topic_id=session.topic_id,
                             skill_id=skill_id, score=updated.score, confidence=updated.confidence,
                             duration_seconds=seconds_since(session.created_at))
            skills.append(SkillResult(skill_id=skill_id, score=updated.score,
                                      confidence=updated.confidence))

        attempt.answers = [a.model_dump() for a in answers]
        attempt.skill_results = [s.model_dump() for s in skills]
        attempt.status = "submitted"
        attempt.submitted_at = _now()
        self.repo.save_diagnostic_attempt(attempt)
        metrics.emit("diagnostic_completed", session_id=session.id, diagnostic_id=attempt.id,
                     num_questions=len(attempt.questions),
                     duration_seconds=seconds_since(attempt.created_at))
        updated_session = self.repo.set_status(session, "roadmap_generating")
        return DiagnosticResultResponse(id=attempt.id, skills=skills,
                                        status=updated_session.status)

    @staticmethod
    def _to_response(attempt: DiagnosticAttempt) -> DiagnosticResponse:
        # project through DiagnosticQuestionOut explicitly — never return the
        # stored dicts directly, since they carry correct_index.
        questions = [
            DiagnosticQuestionOut(id=q["id"], skill_id=q["skill_id"], type=q["type"],
                                  prompt=q["prompt"], options=q["options"])
            for q in attempt.questions
        ]
        return DiagnosticResponse(id=attempt.id, questions=questions)
