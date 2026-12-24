#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Roadmap Item Quiz service — mirrors RoadmapLessonService for MCQ quizzes.

Orchestrates the flow: load node -> run RAG context layer -> call the stateless
quiz generator (deepseek) -> sanitize + validate grounding -> save + return.
"""
from typing import Optional
from ai.rag.quiz_generator import generate_quiz
from backend.app.config import settings
from backend.app.models.roadmaps import Roadmap, RoadmapNode
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
from backend.app.schemas.roadmaps import QuizOutput
from backend.app.validation import (
    validate_quiz_sources_against_rag_context, sanitize_quiz_grounding)


class RoadmapQuizService:
    def __init__(self, repo: RoadmapRepository, rag: Optional[RoadmapRagContextService] = None):
        self.repo = repo
        self.rag = rag or RoadmapRagContextService()

    def generate_for_node(self, roadmap: Roadmap, node: RoadmapNode) -> dict:
        if getattr(roadmap, "primary_scope", None):
            from backend.app.services.primary.learning import PrimaryLearning
            learning = PrimaryLearning()
            scope = learning.session_scope(roadmap)
            query = node.learning_goal or node.header or roadmap.user_request
            rag_context = learning.rag_context(scope, query)
        else:
            rag_context = self.rag.retrieve(node.rag_task or {},
                                            content_types=node.content_types_to_retrieve)
        payload = {
            "role": roadmap.role,
            "user_request": roadmap.user_request,
            "selected_book": roadmap.selected_book,
            "selected_grade": roadmap.selected_grade,
            "roadmap_item": {"id": node.node_key, "header": node.header,
                             "learning_goal": node.learning_goal,
                             "estimated_difficulty": node.estimated_difficulty},
            "rag_context": rag_context,
            "num_questions": settings.ROADMAP_QUIZ_NUM_QUESTIONS,
            "max_tokens": settings.ROADMAP_QUIZ_MAX_TOKENS,
        }
        quiz = generate_quiz(payload)
        # defense-in-depth grounding: drop ungrounded questions, pin the item id
        quiz = sanitize_quiz_grounding(quiz, rag_context, node.node_key)
        # hard validation (raise -> router maps to 502)
        validate_quiz_sources_against_rag_context(quiz, rag_context)
        QuizOutput.model_validate(quiz)   # strict schema
        saved = self.repo.save_quiz(
            roadmap_id=roadmap.id, node_id=node.id, quiz=quiz,
            existing=self.repo.get_quiz(roadmap.id, node.id))
        return {"saved": saved, "quiz": quiz, "rag_context": rag_context}
