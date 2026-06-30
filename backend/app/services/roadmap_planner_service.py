#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Roadmap Planner service. Builds the planner input, calls the stateless planner
module (which uses the versioned prompt + the book index/glossary), validates the
output against the Pydantic schema, and returns a plain dict.
"""
from ai.rag.roadmap_planner import plan_roadmap
from backend.app.schemas.roadmaps import RoadmapPlannerOutput, GenerateRoadmapRequest
from backend.app.validation import validate_roadmap_node_queries
from backend.app.prompts.roadmap_prompts import ROADMAP_PLANNER_PROMPT_V1  # noqa: F401 (versioning)

class RoadmapPlannerService:
    def generate(self, req: GenerateRoadmapRequest) -> dict:
        """Returns a validated roadmap dict. Raises ValueError on invalid LLM output."""
        raw = plan_roadmap(
            req.user_request, role=req.role,
            selected_book=req.selected_book, selected_grade=req.selected_grade)
        if raw.get("error"):
            raise ValueError(f"planner_failed: {raw.get('error')}")
        validate_roadmap_node_queries(raw.get("nodes", []))
        # strict schema validation (raises pydantic ValidationError -> caught by router)
        validated = RoadmapPlannerOutput.model_validate(raw)
        return validated.model_dump()

roadmap_planner_service = RoadmapPlannerService()
