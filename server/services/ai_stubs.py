"""Pluggable AI surface, currently served by deterministic stubs.

The stubs are *grounded* in the real corpus (see :mod:`server.services.corpus`),
so a generated roadmap cites an actual book/chapter, a lesson pulls real chunk
text + page numbers, and a chat reply quotes a textbook passage. No LLM/embed/
rerank services are contacted — that's the "leave the ``ai/`` modules alone"
decision.

Swapping in the real RAG stack later means implementing :class:`AiProvider` with
calls to the embed/chat/rerank HTTP services (the same ones ``ai/.env`` points
at). Routes and services never change — they depend on this interface only.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from . import corpus
from .corpus import Chunk, get_corpus


@dataclass
class PlannedStep:
    """A roadmap step in the shape the frontend's RoadStep expects."""
    title: str
    meta: str
    minutes: int
    xp: int
    reward: bool = False


@dataclass
class RoadmapPlan:
    title: str
    subtitle: str
    goal_title: str
    book: str | None
    steps: list[PlannedStep]


@dataclass
class Lesson:
    intro: str
    steps: list[dict]  # {header, explanation, source}
    formula_box: str | None


class AiProvider(Protocol):
    """The interface every route/service depends on."""

    def plan_roadmap(self, goal: str) -> RoadmapPlan: ...

    def generate_lesson(self, step_title: str, topic: str) -> Lesson: ...

    def chat_reply(self, user_text: str, subject: str | None = None) -> str: ...

    def make_quiz_question(self, topic: str) -> dict | None: ...


# ── helpers ──────────────────────────────────────────────────────────────────
def _pick_book(goal: str) -> dict | None:
    """Choose the best-matching book from the corpus registry by keyword."""
    corpus_data = get_corpus()
    if not corpus_data.books:
        return None
    goal_l = (goal or "")
    ranked = []
    for book_id, meta in corpus_data.books.items():
        score = 0
        # Match on subject then book title tokens.
        if meta["subject"] and meta["subject"] in goal_l:
            score += 3
        for tok in meta["book"].split():
            if len(tok) >= 2 and tok in goal_l:
                score += 2
        for ch in meta["chapters"]:
            if ch and ch in goal_l:
                score += 4
        ranked.append((score, book_id, meta))
    ranked.sort(key=lambda x: x[0], reverse=True)
    if ranked and ranked[0][0] > 0:
        bid = ranked[0][1]
        return {"book_id": bid, **{k: (sorted(v) if isinstance(v, set) else v) for k, v in corpus_data.books[bid].items()}}
    # No keyword hit → pick the first book deterministically.
    bid = next(iter(corpus_data.books))
    return {"book_id": bid, **{k: (sorted(v) if isinstance(v, set) else v) for k, v in corpus_data.books[bid].items()}}


def _fallback_plan(goal: str) -> RoadmapPlan:
    """Generic 5-step plan when the corpus is unavailable or no book matches."""
    title = (goal or "نقشهٔ راه مطالعه").strip()[:80]
    return RoadmapPlan(
        title=title,
        subtitle="برنامهٔ پیشنهادی",
        goal_title=f"آمادگی در {title}",
        book=None,
        steps=[
            PlannedStep("مرور مفاهیم پایه", "خواندن مباحث اصلی", 40, 60),
            PlannedStep("تست‌های پایه", "حل تمرین‌های ساده", 25, 40),
            PlannedStep("آزمون هوشمند", "سنجش نقاط ضعف", 15, 50),
            PlannedStep("مرور نقاط ضعف", "تمرین هدفمند", 30, 45),
            PlannedStep("آزمون نهایی", "جمع‌بندی نهایی", 45, 80, reward=True),
        ],
    )


# ── stub implementation ─────────────────────────────────────────────────────
class StubAiProvider:
    """Deterministic, corpus-grounded provider. The default."""

    def plan_roadmap(self, goal: str) -> RoadmapPlan:
        book = _pick_book(goal or "")
        if not book:
            return _fallback_plan(goal)
        book_title = book.get("book") or "کتاب درسی"
        subject = book.get("subject") or ""
        chapters = book.get("chapters") or []
        # Anchor the plan on the first chapter when available.
        anchor = chapters[0] if chapters else book_title
        title = f"{subject} — {anchor}" if subject else anchor
        return RoadmapPlan(
            title=title,
            subtitle=f"{book_title} · ۵ مرحله",
            goal_title=f"آمادگی {anchor}",
            book=book_title,
            steps=[
                PlannedStep("مفاهیم پایه", f"خواندن مباحث اصلی {anchor}", 40, 60),
                PlannedStep("تست‌های پایه", "حل تمرین‌های ساده", 25, 40),
                PlannedStep("آزمون هوشمند", "سنجش نقاط ضعف", 15, 50),
                PlannedStep("مرور نقاط ضعف", "تمرین هدفمند روی خطاها", 30, 45),
                PlannedStep("آزمون نهایی", "جمع‌بندی و آمادگی کامل", 45, 80, reward=True),
            ],
        )

    def generate_lesson(self, step_title: str, topic: str) -> Lesson:
        hits = corpus.search(topic or step_title, k=3)
        if not hits:
            return Lesson(
                intro=f"در این مرحله با «{step_title}» آشنا می‌شویم.",
                steps=[
                    {
                        "header": "معرفی",
                        "explanation": "ابتدا مفهوم را مرور می‌کنیم و سپس با مثال تمرین می‌کنیم.",
                        "source": None,
                    }
                ],
                formula_box=None,
            )
        first = hits[0]
        steps = []
        for i, ch in enumerate(hits, start=1):
            snippet = ch.text.strip().replace("\n", " ")
            if len(snippet) > 280:
                snippet = snippet[:280] + "…"
            steps.append(
                {
                    "header": f"بخش {i} — {ch.section_title or ch.chapter_title or 'متن کتاب'}",
                    "explanation": snippet,
                    "source": ch.cite,
                }
            )
        return Lesson(
            intro=f"بر اساس {first.book}، درس «{step_title}»:",
            steps=steps,
            formula_box=None,
        )

    def chat_reply(self, user_text: str, subject: str | None = None) -> str:
        # When a subject scope is set, restrict the corpus search to that
        # subject's books so the stub reply is grounded in the right textbook.
        # This is the seam the real per-subject RAG will fill: swap this body
        # for an ai.rag.retrieve call with subject filters — no route/contract
        # change needed.
        hits = corpus.search(user_text, k=1, subject=subject)
        subj_note = f"در {subject} " if subject else ""
        if not hits:
            return (
                f"خیلی خوب. {subj_note}مرحله‌به‌مرحله با هم جلو می‌ریم؛ اول یک مثال کوتاه "
                "می‌سازم و بعد ازت می‌خوام قدم بعدی را انتخاب کنی."
            )
        ch = hits[0]
        snippet = ch.text.strip().replace("\n", " ")
        if len(snippet) > 300:
            snippet = snippet[:300] + "…"
        return f"طبق {ch.cite}:\n\n{snippet}\n\nمی‌خوای با یک مثال ادامه بدیم؟"

    def make_quiz_question(self, topic: str) -> dict | None:
        """Build a single 4-option question from a corpus chunk, if available."""
        hits = corpus.search(topic, k=1)
        if not hits:
            return None
        ch = hits[0]
        snippet = ch.text.strip().replace("\n", " ")
        if len(snippet) > 200:
            snippet = snippet[:200] + "…"
        return {
            "topic": f"{ch.subject} · {ch.chapter_title or 'بازخوانی'}" if ch.subject else "بازخوانی",
            "difficulty": "متوسط",
            "preamble": f"طبق {ch.cite}: «{snippet}»",
            "prompt": "کدام گزینه دقیقاً مطابق متن کتاب است؟",
            "answers": [
                {"letter": "A", "text": snippet[:40] + "…"},
                {"letter": "B", "text": "هیچ‌کدام از موارد بالا"},
                {"letter": "C", "text": "متن کتاب نادرست است"},
                {"letter": "D", "text": "اطلاعات کافی نیست"},
            ],
            "correct_letter": "A",
            "source_chunk_id": ch.id,
            "xp_reward": 15,
        }


_provider: AiProvider = StubAiProvider()


def get_provider() -> AiProvider:
    return _provider


def set_provider(provider: AiProvider) -> None:
    """Test hook / future swap point for a real LLM-backed provider."""
    global _provider
    _provider = provider
