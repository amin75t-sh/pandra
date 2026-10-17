#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The tutor's conversation memory, chosen by TUTOR_MEMORY.

  legacy  last messages from tutor_messages (default)
  mem0    mem0 on the persistent volume, see mem0_store

Anything that goes wrong starting mem0 falls back to legacy: the tutor keeps
answering with its old memory rather than failing the request.
"""
import logging

from backend.app.config import settings
from backend.app.services.tutor_memory import mem0_store
from backend.app.services.tutor_memory.base import TutorMemory
from backend.app.services.tutor_memory.legacy import LegacyMemory
from backend.app.services.tutor_memory.mem0_store import Mem0Memory

log = logging.getLogger("tutor.memory")

__all__ = ["TutorMemory", "LegacyMemory", "Mem0Memory", "get_tutor_memory"]


def get_tutor_memory(repo) -> TutorMemory:
    if (settings.TUTOR_MEMORY or "").strip().lower() == "mem0":
        try:
            turns, facts = mem0_store._shared_stores()
            return Mem0Memory(repo, turns=turns, facts=facts)
        except Exception:
            log.exception("tutor memory: mem0 unavailable, using legacy memory")
    return LegacyMemory(repo)
