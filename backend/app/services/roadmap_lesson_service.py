#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Roadmap Item Lesson service. Orchestrates the click->lesson flow:
  load node -> run RAG context layer -> call stateless lesson generator
  -> validate + sanitize grounding -> save lesson + rag snapshot -> return.
"""
from typing import Optional
from ai.rag.lesson_generator import generate_lesson
from backend.app.config import settings
from backend.app.models.roadmaps import Roadmap, RoadmapNode
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
from backend.app.schemas.roadmaps import LessonOutput
from backend.app.validation import (
    validate_sources_against_rag_context, validate_evidence_map_against_rag_context,
    validate_no_fake_page_numbers, sanitize_lesson_grounding)

class RoadmapLessonService:
    def __init__(self, repo: RoadmapRepository, rag: Optional[RoadmapRagContextService] = None):
        self.repo = repo
        self.rag = rag or RoadmapRagContextService()

    def _node_to_item(self, node: RoadmapNode) -> dict:
        return {
            "id": node.node_key,
            "order": node.order,
            "header": node.header,
            "description": node.description,
            "learning_goal": node.learning_goal,
            "prerequisites": node.prerequisites,
            "estimated_difficulty": node.estimated_difficulty,
            "content_types_to_retrieve": node.content_types_to_retrieve,
            "rag_task": node.rag_task,
            "completion_check": node.completion_check,
        }

    def build_rag_context(self, node: RoadmapNode, top_k: Optional[int] = None) -> dict:
        return self.rag.retrieve(node.rag_task or {},
                                 content_types=node.content_types_to_retrieve,
                                 top_k=top_k)

    def generate_for_node(self, roadmap: Roadmap, node: RoadmapNode,
                          extra_instruction: Optional[str] = None) -> dict:
        rag_context = self.build_rag_context(node)
        item = self._node_to_item(node)
        payload = {
            "option": "generate_roadmap_item_lesson",
            "role": roadmap.role,
            "user_request": roadmap.user_request,
            "selected_book": roadmap.selected_book,
            "selected_grade": roadmap.selected_grade,
            "roadmap_item": item,
            "rag_context": rag_context,
            # complete-coverage budget (backend-configurable; ai/ stays pure)
            "max_tokens": settings.ROADMAP_LESSON_MAX_TOKENS,
        }
        if extra_instruction:
            payload["extra_user_instruction"] = extra_instruction

        lesson = generate_lesson(payload)
        # defense-in-depth grounding: strip any non-retrieved ids, pin item id
        lesson = sanitize_lesson_grounding(lesson, rag_context, node.node_key)
        # hard validations (raise -> router maps to 502)
        validate_sources_against_rag_context(lesson, rag_context)
        validate_evidence_map_against_rag_context(lesson, rag_context)
        validate_no_fake_page_numbers(lesson, rag_context)
        LessonOutput.model_validate(lesson)   # strict schema

        saved = self.repo.save_lesson(
            roadmap_id=roadmap.id, node_id=node.id, lesson=lesson,
            existing=self.repo.get_lesson(roadmap.id, node.id))
        self.repo.save_snapshot(
            roadmap_id=roadmap.id, node_id=node.id, lesson_id=saved.id,
            rag_context=rag_context, store_text=settings.ROADMAP_STORE_RAG_TEXT_SNAPSHOT)
        return {"saved": saved, "lesson": lesson, "rag_context": rag_context}
