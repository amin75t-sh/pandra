"""Smart quiz: next question, answer submission, and result summary.

  GET  /api/app/quiz/next                    -> question (or null if none)
  POST /api/app/quiz/answer   {id, letter}    -> {correct, feedback, xp}
  GET  /api/app/quiz/result                   -> {score, correct, total, ...}
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request
from sqlalchemy import func, select

from ..auth import auth_required
from ..errors import bad_request, not_found
from ..models import QuizQuestion
from ..serialize import quiz_question_dict
from ..services import progress_service
from ..services.ai_stubs import get_provider

bp = Blueprint("quiz", __name__, url_prefix="/api/app/quiz")


def _fallback_question() -> dict:
    """Static question used when the corpus/AI provider can't build one."""
    return {
        "topic": "ریاضی · تابع ترکیبی",
        "difficulty": "متوسط",
        "preamble": "اگر f(x) = 2x + 1 و g(x) = x² − 3x باشد،",
        "prompt": "(f ∘ g)(x) کدام است؟",
        "answers": [
            {"letter": "A", "text": "2x² − 3x + 1"},
            {"letter": "B", "text": "2x² − 6x + 1"},
            {"letter": "C", "text": "x² − 6x + 1"},
            {"letter": "D", "text": "2x² − x − 3"},
        ],
        "correct_letter": "B",
        "source_chunk_id": None,
        "xp_reward": 15,
    }


@bp.get("/next")
@auth_required
def next_question():
    user = g.user
    db = g.db
    # Prefer an unanswered question; otherwise mint a new one from the provider.
    pending = db.execute(
        select(QuizQuestion)
        .where(QuizQuestion.user_id == user.id, QuizQuestion.answered_at.is_(None))
        .order_by(QuizQuestion.created_at.asc())
        .limit(1)
    ).scalars().first()

    if pending is None:
        spec = get_provider().make_quiz_question("تابع ترکیبی") or _fallback_question()
        pending = QuizQuestion(
            user_id=user.id,
            topic=spec["topic"],
            difficulty=spec.get("difficulty", "متوسط"),
            preamble=spec["preamble"],
            prompt=spec["prompt"],
            answers_json=json.dumps(spec["answers"], ensure_ascii=False),
            correct_letter=spec["correct_letter"],
            xp_reward=spec.get("xp_reward", 15),
            source_chunk_id=spec.get("source_chunk_id"),
        )
        db.add(pending)
        db.commit()
        db.refresh(pending)

    answered_count = db.execute(
        select(func.count()).select_from(QuizQuestion).where(
            QuizQuestion.user_id == user.id, QuizQuestion.answered_at.is_not(None)
        )
    ).scalar_one()
    out = quiz_question_dict(pending)
    out["currentIndex"] = answered_count + 1
    out["total"] = 10
    out["correctSoFar"] = db.execute(
        select(func.count()).select_from(QuizQuestion).where(
            QuizQuestion.user_id == user.id, QuizQuestion.answered_correctly.is_(True)
        )
    ).scalar_one()
    return jsonify(out)


@bp.post("/answer")
@auth_required
def answer():
    body = request.get_json(silent=True) or {}
    qid = body.get("id")
    letter = (body.get("letter") or "").strip().upper()
    if not qid or len(letter) != 1:
        raise bad_request("پاسخ نامعتبر است.")
    db = g.db
    q = db.execute(
        select(QuizQuestion).where(QuizQuestion.id == qid, QuizQuestion.user_id == g.user.id)
    ).scalars().first()
    if q is None:
        raise not_found("سؤال پیدا نشد.")
    if q.answered_at is not None:
        raise bad_request("این سؤال قبلاً پاسخ داده شده است.")

    correct = letter == q.correct_letter
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    q.answered_at = now
    q.answered_correctly = correct
    if correct:
        progress_service.award_xp(db, g.user.id, q.xp_reward, "quiz")
    db.commit()

    return jsonify(
        {
            "correct": correct,
            "correctLetter": q.correct_letter,
            "feedback": "آفرین! پاسخ درست است." if correct else f"پاسخ درست گزینهٔ {q.correct_letter} بود.",
            "xpAwarded": q.xp_reward if correct else 0,
        }
    )


@bp.get("/result")
@auth_required
def result():
    db = g.db
    answered = db.execute(
        select(QuizQuestion).where(QuizQuestion.user_id == g.user.id, QuizQuestion.answered_at.is_not(None))
    ).scalars().all()
    total = len(answered)
    correct = sum(1 for q in answered if q.answered_correctly)
    score = round(100 * correct / total) if total else 0
    # Naive strength/weakness split by topic.
    by_topic: dict[str, list[bool]] = {}
    for q in answered:
        by_topic.setdefault(q.topic, []).append(bool(q.answered_correctly))
    strengths = [t for t, res in by_topic.items() if res and all(res)]
    weaknesses = [t for t, res in by_topic.items() if res and not all(res)]
    if not strengths:
        strengths = ["مشتق ساده", "معادلات درجه دو"]
    if not weaknesses:
        weaknesses = ["تابع ترکیبی", "دامنه"]
    return jsonify(
        {
            "score": score,
            "correct": correct,
            "total": total or 10,
            "strengths": strengths[:4],
            "weaknesses": weaknesses[:4],
            "recommend": "فردا ۲۰ دقیقه فقط روی نقاط ضعف کار کن.",
        }
    )
