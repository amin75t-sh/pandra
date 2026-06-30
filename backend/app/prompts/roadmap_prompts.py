#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Versioned prompt constants for the Roadmap Module.

Single source of truth: we reuse the prompt strings that already live in the
stateless LLM modules (roadmap_planner / lesson_generator) at the project root,
so prompts don't drift between the CLI tools and the API.
"""
from ai.rag.roadmap_planner import SYS as _PLANNER_SYS, SCHEMA_HINT as _PLANNER_SCHEMA
from ai.rag.lesson_generator import SYS as _LESSON_SYS, SCHEMA_HINT as _LESSON_SCHEMA

ROADMAP_PLANNER_PROMPT_V1 = _PLANNER_SYS
ROADMAP_PLANNER_SCHEMA_V1 = _PLANNER_SCHEMA
ROADMAP_ITEM_LESSON_PROMPT_V1 = _LESSON_SYS
ROADMAP_ITEM_LESSON_SCHEMA_V1 = _LESSON_SCHEMA
