#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The original tutor memory: the last messages straight from `tutor_messages`.

No facts, nothing extra stored — the message table is the memory. It is the
default (TUTOR_MEMORY=legacy) and every other adapter's fallback.
"""
from typing import Dict, List


class LegacyMemory:
    def __init__(self, repo):
        self.repo = repo

    def recent(self, session_id: str, n: int) -> List[Dict[str, str]]:
        # The DB stores author "user"|"ai"; the chat API expects "user"|"assistant".
        rows = (self.repo.list_messages(session_id) or [])[-n:] if n > 0 else []
        return [{"role": ("assistant" if m.author == "ai" else "user"),
                 "content": m.text} for m in rows]

    def recall(self, session_id: str, query: str, window: int = 0) -> List[str]:
        return []

    def remember(self, session_id: str, role: str, text: str) -> None:
        pass

    def extract(self, session_id: str, user_text: str, ai_text: str) -> None:
        pass

    def forget_session(self, session_id: str) -> None:
        pass
