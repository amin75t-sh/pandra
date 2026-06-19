#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LLM provider abstraction. Wraps the OpenAI-compatible chat endpoint configured in
.env (via rag_clients). The stateless LLM modules call this same provider, so the
backend has one place to swap providers/models.
"""
from typing import List, Dict
from ai.rag_clients import chat as _chat
from backend.app.config import settings

class LLMClient:
    def __init__(self):
        self.model = settings.ROADMAP_LLM_MODEL
        self.temperature = settings.ROADMAP_LLM_TEMPERATURE
        self.timeout = settings.ROADMAP_LLM_TIMEOUT_SECONDS

    def complete(self, messages: List[Dict], max_tokens: int = 2000) -> str:
        """Return raw assistant text. Raises on transport error (callers handle)."""
        return _chat(messages, max_tokens=max_tokens, temperature=self.temperature)

llm_client = LLMClient()
