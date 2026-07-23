#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared pytest setup for the backend test suite.

`ai.rag.clients` reads EMBED_URL / RERANK_URL / CHAT_URL from the environment at
import time (they point at self-hosted RAG services). Importing the FastAPI app —
which every API test does — therefore fails with a KeyError unless those are set.

Tests never actually hit these services (the AI/RAG boundary is mocked), so we
provide inert dummy defaults here *only when unset*. A real .env still wins. This
keeps the whole suite runnable with no live AI credentials or network access.
"""
import os

os.environ.setdefault("EMBED_URL", "http://test.invalid/embed")
os.environ.setdefault("RERANK_URL", "http://test.invalid/rerank")
os.environ.setdefault("CHAT_URL", "http://test.invalid/chat")
