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
import tempfile

os.environ.setdefault("EMBED_URL", "http://test.invalid/embed")
os.environ.setdefault("RERANK_URL", "http://test.invalid/rerank")
os.environ.setdefault("CHAT_URL", "http://test.invalid/chat")
# A test that slips past its mock and really calls one of the URLs above must
# fail fast: on some networks test.invalid resolves and RESETS the connection,
# which is retryable, so the default 4 attempts add ~13s of backoff per call.
os.environ.setdefault("RAG_HTTP_MAX_ATTEMPTS", "1")
# The production ranker is Jev, a paid live API whose key may sit in ai/.env.
# Tests that want a ranker set it themselves; everything else gets the
# cross-encoder path, which every retrieval test already mocks.
os.environ.setdefault("RAG_RERANKER", "cross")
# mem0 reads these when first imported — which `pytest.importorskip("mem0")` does
# before ai/rag/mem0_adapters.py can default them. No PostHog calls from tests,
# and no writes to ~/.mem0.
os.environ.setdefault("MEM0_TELEMETRY", "False")
os.environ.setdefault("MEM0_DIR", tempfile.mkdtemp(prefix="mem0_tests_"))
# Billing tests buy through the mock gateway, which is closed unless enabled.
os.environ.setdefault("PAYMENT_MOCK_ENABLED", "true")

import pytest

from backend.app.config import settings


@pytest.fixture(autouse=True)
def _adaptive_learning_enabled_by_default():
    """The public flag defaults to False (Task 11's rollout gate), but every
    existing adaptive-learning test exercises the feature as if it were on —
    only the flag-gating tests themselves flip it off, deliberately and
    temporarily. Reset after each test so no test can leak the flag's state
    into another."""
    original = settings.ADAPTIVE_LEARNING_ENABLED
    settings.ADAPTIVE_LEARNING_ENABLED = True
    yield
    settings.ADAPTIVE_LEARNING_ENABLED = original


@pytest.fixture(autouse=True)
def _never_send_real_sms(monkeypatch):
    """The real .env may set OTP_SENDER=farazsms with a live key, and every
    request-otp in the suite would then text real phone numbers. Force the
    dev sender and blank the key: a test that opts into farazsms without
    stubbing the sender fails closed instead of sending."""
    monkeypatch.setattr(settings, "OTP_SENDER", "dev_log")
    monkeypatch.setattr(settings, "OTP_DEV_MODE", True)
    monkeypatch.setattr(settings, "FARAZSMS_API_KEY", "")
