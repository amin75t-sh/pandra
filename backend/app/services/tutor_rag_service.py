#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tutor RAG boundary: turn a student's question (scoped to one subject) into a
textbook-grounded Persian answer.

This is the ONLY seam that touches the AI provider for the tutor flow. It reuses
the project's existing retrieval stack end-to-end:
  query normalizer  -> retrieval queries
  subject collection -> ChromaStore (never mixes subjects)
  retrieve_multi     -> BGE-M3 embeddings + bge-reranker
  answer             -> Qwen chat, grounded strictly in the retrieved chunks

If retrieval finds nothing usable we return a useful Persian "not found in the
book" reply with grounding_status='insufficient' instead of letting the model
fabricate textbook facts. Provider 429 (RateLimitError) and URLError propagate to
the route, which maps them to the structured error envelope.
"""
import re
from typing import Dict, Any, List, Optional

from ai.rag.query_normalizer import normalize_query
from ai.rag.retrieve import (retrieve_multi, answer, answer_stream,
                             answer_direct, answer_direct_stream)
from ai.index.vector_store import get_store, COLLECTION
from ai.config import get_collection_for_subject


_SOURCE_REF_RE = re.compile(r"\[منبع\s*([0-9۰-۹]+)\]")
_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")


def _insufficient_message(subject: str) -> str:
    return (f"در کتاب‌های «{subject}» مطلبی که مستقیماً به این پرسش پاسخ دهد پیدا نکردم. "
            "لطفاً پرسش را کمی دقیق‌تر یا با واژه‌های کتاب درسی بیان کن تا بتوانم از روی "
            "متن کتاب برایت توضیح دهم.")


def _off_subject_message(subject: str, detected: Optional[str] = None) -> str:
    """Guard reply when a real academic question belongs to a DIFFERENT subject
    than the one the chat is scoped to. Points the student back to this subject
    (or to switch the subject at the top), naming the likely subject when known."""
    if detected and detected != subject:
        return (f"این پرسش به درس «{subject}» مربوط نمی‌شود؛ به نظر می‌رسد به درس «{detected}» "
                "مربوط است. لطفاً سؤالت را از همین درس بپرس، یا از بالای صفحه درسِ درست را انتخاب کن.")
    return (f"این پرسش به درس «{subject}» مربوط نمی‌شود. لطفاً سؤالِ درستی از همین درس بپرس، "
            "یا از بالای صفحه درسِ مناسب را انتخاب کن.")


def _unrelated_message(subject: str) -> str:
    """Guard reply when the message is not a high-school textbook question at all
    (code requests, chit-chat, personal asks). Keeps the chat on task."""
    return (f"این گفتگو فقط برای پرسش‌های درسیِ «{subject}» است و این پیام به محتوای درسی مربوط نیست. "
            f"لطفاً سؤالی از درس «{subject}» بپرس.")


def _roadmap_ack_message(topic: str) -> str:
    """Persian acknowledgement shown in the chat bubble while a roadmap is being
    built in the background. The suggestion card (status=accepted) rendered next
    to the bubble handles the «در حال ساخت» -> «نقشهٔ راه آماده شد» lifecycle."""
    return (f"بسیار عالی! دارم یک نقشهٔ راهِ گام‌به‌گام برای یادگیریِ «{topic}» می‌سازم. "
            "چند لحظه صبر کن، به‌محض آماده‌شدن دکمهٔ مشاهده ظاهر می‌شود.")


class TutorRagService:
    """Subject-scoped, textbook-grounded answering for the tutor chat."""

    def __init__(self, store=None, top_k: int = 5, n_dense: int = 20):
        self._store = store          # injected store (tests) always wins
        self.top_k = top_k
        self.n_dense = n_dense

    def _store_for(self, subject: Optional[str]):
        """Resolve the vector store for a subject's collection. Each subject
        lives in its own collection (chemistry_books, math_books, ...) so a chat
        scoped to شیمی never retrieves from ریاضی. Injected store wins (tests)."""
        if self._store is not None:
            return self._store
        coll = get_collection_for_subject(subject) or COLLECTION
        return get_store(coll)

    def generate_reply(self, subject: str, text: str, role: str = "student",
                       history: Optional[List[Dict]] = None,
                       plan: Optional[Dict] = None) -> Dict[str, Any]:
        """Return {text, grounding_status, sources}. Grounded in `subject`'s
        corpus only. `history` (prior turns as OpenAI-shaped dicts) is threaded
        into the final answer so the model can resolve follow-ups. Raises
        RateLimitError / URLError on provider failure."""
        # 1) normalize + expand the student's question into search queries
        nq = normalize_query(text, subject=subject)
        queries = (nq.get("retrieval_queries") or [text])[:5]
        rerank_q = nq.get("corrected_query") or text

        # 2) retrieve within THIS subject's collection (never cross-subject)
        store = self._store_for(subject)
        where = {"subject": subject}
        hits = retrieve_multi(queries, store, rerank_query=rerank_q,
                              n_dense=self.n_dense, k=self.top_k, where=where)

        # 3) no usable context -> honest Persian fallback, never fabricate
        if not hits:
            return {"text": _insufficient_message(subject),
                    "grounding_status": "insufficient", "sources": [],
                    "evidence": {"sources": []},
                    "answer_meta": self._answer_meta(plan, "insufficient")}

        # 4) grounded answer (chat model, restricted to the retrieved chunks)
        reply = answer(rerank_q, hits, role=role, subject=subject,
                       history=history, plan=plan)
        prefix = nq.get("answer_prefix") or ""
        if prefix:
            reply = f"{prefix}\n\n{reply}"

        sources = self._sources(hits)
        reply = self.ensure_source_references(reply, len(sources))
        return {"text": reply, "grounding_status": "grounded", "sources": sources,
                "evidence": {"sources": sources},
                "answer_meta": self._answer_meta(plan, "grounded")}

    def generate_reply_stream(self, subject: str, text: str, role: str = "student",
                              history: Optional[List[Dict]] = None,
                              plan: Optional[Dict] = None):
        """Return (meta, deltas). `meta` is known after normalize+retrieve;
        `deltas` is a generator of answer text chunks. `history` is threaded
        into the streamed answer. Raises RateLimitError / URLError from the
        provider (during retrieval or streaming)."""
        nq = normalize_query(text, subject=subject)
        queries = (nq.get("retrieval_queries") or [text])[:5]
        rerank_q = nq.get("corrected_query") or text
        store = self._store_for(subject)
        hits = retrieve_multi(queries, store, rerank_query=rerank_q,
                              n_dense=self.n_dense, k=self.top_k, where={"subject": subject})
        if not hits:
            meta = {"grounding_status": "insufficient", "sources": [],
                    "evidence": {"sources": []},
                    "answer_meta": self._answer_meta(plan, "insufficient")}
            return meta, iter([_insufficient_message(subject)])
        sources = self._sources(hits)
        meta = {"grounding_status": "grounded", "sources": sources,
                "evidence": {"sources": sources},
                "answer_meta": self._answer_meta(plan, "grounded")}
        prefix = nq.get("answer_prefix") or ""

        def _gen():
            if prefix:
                yield prefix + "\n\n"
            yield from answer_stream(rerank_q, hits, role=role, subject=subject,
                                     history=history, plan=plan)

        return meta, _gen()

    # ---- direct (non-grounded) reply for follow-ups / chitchat ----------------
    def direct_reply(self, subject: str, text: str,
                     history: Optional[List[Dict]] = None,
                     plan: Optional[Dict] = None) -> Dict[str, Any]:
        """Answer a follow-up / chitchat message directly from history, skipping
        retrieval entirely (no «not found in books» fallback). Same return shape
        as generate_reply so the caller treats both uniformly. Raises
        RateLimitError / URLError on provider failure."""
        reply = answer_direct(text, subject=subject, history=history, plan=plan)
        return {"text": reply, "grounding_status": "direct", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(plan, "direct")}

    def direct_reply_stream(self, subject: str, text: str,
                            history: Optional[List[Dict]] = None,
                            plan: Optional[Dict] = None):
        """Stream a direct (non-grounded) reply. Returns (meta, deltas)."""
        meta = {"grounding_status": "direct", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(plan, "direct")}

        def _gen():
            yield from answer_direct_stream(text, subject=subject, history=history,
                                            plan=plan)

        return meta, _gen()

    # ---- topic guard: off-subject / unrelated (pure compute, no LLM) ----------
    def off_subject_reply(self, subject: str,
                          detected_subject: Optional[str] = None) -> Dict[str, Any]:
        """Reply for a question that belongs to another subject. No retrieval,
        no LLM — a fixed, honest redirect. Same shape as generate_reply."""
        return {"text": _off_subject_message(subject, detected_subject),
                "grounding_status": "off_subject", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(None, "off_subject")}

    def off_subject_reply_stream(self, subject: str,
                                 detected_subject: Optional[str] = None):
        """Stream variant of off_subject_reply. Returns (meta, deltas)."""
        meta = {"grounding_status": "off_subject", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(None, "off_subject")}
        return meta, iter([_off_subject_message(subject, detected_subject)])

    def unrelated_reply(self, subject: str) -> Dict[str, Any]:
        """Reply for a message that isn't a textbook question at all."""
        return {"text": _unrelated_message(subject),
                "grounding_status": "unrelated", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(None, "unrelated")}

    def unrelated_reply_stream(self, subject: str):
        """Stream variant of unrelated_reply. Returns (meta, deltas)."""
        meta = {"grounding_status": "unrelated", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(None, "unrelated")}
        return meta, iter([_unrelated_message(subject)])

    # ---- roadmap request: acknowledge, the build runs in the background -------
    def roadmap_reply(self, subject: str, topic: str) -> Dict[str, Any]:
        """Acknowledge an explicit roadmap request. Returns the standard reply
        dict shape with ``grounding_status="roadmap"`` and
        ``roadmap_worthy=True, roadmap_title=topic`` so the service layer builds
        a suggestion in the ``accepted`` state and schedules the background
        build. Pure compute (no LLM, no retrieval) — the actual roadmap is
        generated asynchronously by RoadmapSuggestionService._build_roadmap."""
        return {"text": _roadmap_ack_message(topic),
                "grounding_status": "roadmap", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(
                    {"question_type": "broad_learning", "answer_depth": "deep"},
                    "roadmap")}

    def roadmap_reply_stream(self, subject: str, topic: str):
        """Stream the roadmap acknowledgement. Returns (meta, deltas). The build
        itself runs in the background; this only streams the short ack message."""
        meta = {"grounding_status": "roadmap", "sources": [],
                "evidence": {"sources": []},
                "answer_meta": self._answer_meta(
                    {"question_type": "broad_learning", "answer_depth": "deep"},
                    "roadmap")}
        text = _roadmap_ack_message(topic)

        def _gen():
            yield text

        return meta, _gen()

    @staticmethod
    def _sources(hits: List[dict]) -> List[dict]:
        out = []
        for h in hits:
            p = h.get("payload", {})
            chunk_id = p.get("id")
            out.append({
                "chunk_id": chunk_id,
                "subject": p.get("subject"),
                "book": p.get("book"),
                "grade": p.get("grade"),
                "chapter": p.get("chapter"),
                "section_title": p.get("section_title"),
                "page_start": p.get("page_start"),
                "page_end": p.get("page_end"),
                "content": p.get("normalized_text") or "",
                "relevance_score": h.get("rerank_score"),
            })
        return out

    @staticmethod
    def ensure_source_references(text: str, source_count: int) -> str:
        """Drop impossible reference ids and add a valid fallback when absent.

        The answer prompt normally emits inline citations. This deterministic
        guard prevents a malformed model response from pointing at a source the
        API did not return. In streaming, TutorService applies it once more to
        the accumulated final text before persistence/the `done` event.
        """
        if not text or source_count < 1:
            return text
        valid_seen = False

        def replace(match):
            nonlocal valid_seen
            try:
                index = int(match.group(1).translate(_PERSIAN_DIGITS))
            except ValueError:
                return ""
            if 1 <= index <= source_count:
                valid_seen = True
                return f"[منبع {index}]"
            return ""

        cleaned = _SOURCE_REF_RE.sub(replace, text)
        if valid_seen:
            return cleaned
        refs = "، ".join(f"[منبع {i}]" for i in range(1, source_count + 1))
        return f"{cleaned.rstrip()}\n\n> این پاسخ بر اساس {refs} تهیه شده است."

    @staticmethod
    def _answer_meta(plan: Optional[Dict], grounding_status: str) -> Dict[str, Any]:
        plan = plan or {}
        return {
            "question_type": plan.get("question_type") or "conceptual",
            "depth": plan.get("answer_depth") or "standard",
            "grounding_status": grounding_status,
        }


tutor_rag_service = TutorRagService()
