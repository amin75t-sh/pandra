#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Backend package init.

The shared RAG/LLM modules live in the sibling `ai/` package (imported as
`ai.rag.roadmap_planner`, `ai.rag.lesson_generator`, `ai.index.vector_store`, `ai.rag.clients`).
Ensure the repo root is on sys.path so both `ai.*` and `backend.*` resolve no
matter where uvicorn/pytest is launched from.
"""
import os
import sys

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
