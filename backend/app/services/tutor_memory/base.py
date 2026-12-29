#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What the tutor needs from a conversation memory.

One chat (session) is the whole scope: nothing crosses between chats. A scope
key may be either a bare ``session_id`` (revision 0) or ``f"{session_id}:r{rev}"``
for a switched subject segment so revisions never leak into one another. Every
method is best-effort — a memory problem must never surface to the learner, so
implementations log and degrade instead of raising.
"""
from typing import Dict, List, Protocol


class TutorMemory(Protocol):
    def recent(self, session_id: str, n: int) -> List[Dict[str, str]]:
        """The last `n` messages, oldest first, as
        ``{"role": "user"|"assistant", "content": str}``. Feeds the intent
        router and the answer, so follow-ups like «ساده‌تر توضیح بده» see the
        answer they refer to."""

    def recall(self, session_id: str, query: str, window: int) -> List[str]:
        """Facts from parts of this chat older than the last `window`
        messages that are relevant to `query`. Empty when there are none."""

    def remember(self, session_id: str, role: str, text: str) -> None:
        """Record one message. Synchronous: the next turn's `recent` must see it."""

    def extract(self, session_id: str, user_text: str, ai_text: str) -> None:
        """Distil facts from one exchange. May run in the background."""

    def forget_session(self, session_id: str) -> None:
        """Drop everything remembered about this chat."""
