"""Model → JSON serializers. Keep one place that maps ORM rows to the exact
shapes the frontend reads (matching ``mockData.ts``), so routes stay thin and
the contract is centralized.
"""
from __future__ import annotations

from .models import (
    ChatMessage,
    ChatSession,
    FocusSession,
    Notification,
    QuizQuestion,
    Roadmap,
    RoadmapStep,
    User,
)


def user_public(user: User) -> dict:
    return {
        "id": user.id,
        "phone": user.phone,
        "display_name": user.display_name,
        "grade": user.grade,
        "field": user.field,
    }


def roadmap_summary(rm: Roadmap) -> dict:
    """Compact roadmap (library list / teaser). Progress derived from steps."""
    done = sum(1 for s in rm.steps if s.state == "done")
    total = len(rm.steps) or 1
    progress = round(100 * done / total)
    return {
        "id": rm.id,
        "title": rm.title,
        "source": rm.subtitle,
        "progress": progress,
        "state": rm.state,
        "fromChat": rm.source_kind == "chat",
        "today": rm.state == "active",
        "fresh": False,
    }


def roadmap_step_dict(s: RoadmapStep, total: int) -> dict:
    return {
        "n": s.order,
        "title": s.title,
        "meta": s.meta,
        "state": s.state,
        "progress": s.progress,
        "time": f"{s.minutes} دقیقه",
        "xp": s.xp,
        "today": s.state == "active",
        "reward": s.reward,
    }


def roadmap_detail(rm: Roadmap) -> dict:
    done = sum(1 for s in rm.steps if s.state == "done")
    total = len(rm.steps) or 1
    progress = round(100 * done / total)
    return {
        "id": rm.id,
        "title": rm.title,
        "subtitle": rm.subtitle,
        "goalTitle": rm.goal_title,
        "progress": progress,
        "kicker": rm.kicker,
        "metrics": [
            {"value": f"{done} از {total}", "label": "مرحله"},
            {"value": "۲۴ روز", "label": "تا آزمون"},
            {"value": str(sum(s.xp for s in rm.steps)), "label": "XP هدف"},
        ],
        "steps": [roadmap_step_dict(s, total) for s in rm.steps],
    }


def chat_message_dict(m: ChatMessage) -> dict:
    return {"author": m.author, "text": m.text, "session_id": m.session_id}


def chat_session_dict(s: ChatSession) -> dict:
    return {"id": s.id, "subject": s.subject, "title": s.title,
            "created_at": s.created_at.isoformat() if s.created_at else None}


def quiz_question_dict(q: QuizQuestion) -> dict:
    import json

    return {
        "id": q.id,
        "topic": q.topic,
        "difficulty": q.difficulty,
        "number": "سؤال جدید",
        "text": "کدام گزینه درست است؟",
        "preamble": q.preamble,
        "prompt": q.prompt,
        "answers": json.loads(q.answers_json),
        "correctLetter": q.correct_letter,
        "xpReward": q.xp_reward,
        "answered": q.answered_at is not None,
    }


def notification_dict(n: Notification) -> dict:
    return {"id": n.id, "text": n.text, "time": n.when_label}
