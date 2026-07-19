"""AI Tutor chat thread — subject-scoped conversations.

A student picks a subject (شیمی / فیزیک / ریاضی / ...) and each subject is its
own conversation. Subject + message text travel together so the (stubbed) reply
is scoped to the right textbook. When the real per-subject RAG is wired in, it
plugs into ``AiProvider.chat_reply(text, subject=...)`` — no route or contract
change is needed here.

Routes:

  # subject picker
  GET  /api/app/tutor/subjects                      -> {subjects:[{subject,subject_en,available}]}

  # per-subject conversations
  GET  /api/app/tutor/sessions                      -> {sessions:[...]}
  POST /api/app/tutor/sessions       {subject}      -> session  (get-or-create, idempotent)
  GET  /api/app/tutor/sessions/<id>/messages        -> {messages:[...]}
  POST /api/app/tutor/sessions/<id>/messages {text} -> {user, ai}

  # legacy flat thread (pre-sessions; kept for backward-compat)
  GET  /api/app/tutor/messages                      -> {messages:[...]}
  POST /api/app/tutor/messages        {text}        -> {user, ai}
"""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request
from sqlalchemy import select

from ..auth import auth_required
from ..errors import bad_request, not_found
from ..models import ChatMessage, ChatSession
from ..serialize import chat_message_dict, chat_session_dict
from ..services.ai_stubs import get_provider
from ..services.subjects import available_subjects, is_known_subject, normalize_subject

bp = Blueprint("tutor", __name__, url_prefix="/api/app/tutor")


# ── subject picker ───────────────────────────────────────────────────────────
@bp.get("/subjects")
@auth_required
def list_subjects():
    """What the selector renders. ``available`` reflects corpus content so the
    UI can grey out subjects with no indexed books."""
    return jsonify({"subjects": available_subjects()})


# ── per-subject conversations ────────────────────────────────────────────────
def _subject_opener(subject: str) -> str:
    return f"سلام! درس {subject} را انتخاب کردی. هر سؤالی داری بپرس — طبق کتابِ {subject} جواب می‌دم."


@bp.get("/sessions")
@auth_required
def list_sessions():
    rows = (
        g.db.execute(
            select(ChatSession)
            .where(ChatSession.user_id == g.user.id)
            .order_by(ChatSession.updated_at.desc())
        )
        .scalars()
        .all()
    )
    return jsonify({"sessions": [chat_session_dict(s) for s in rows]})


@bp.post("/sessions")
@auth_required
def create_session():
    """Get-or-create the user's session for a subject (idempotent on subject)."""
    body = request.get_json(silent=True) or {}
    raw_subject = (body.get("subject") or "").strip()
    if not is_known_subject(raw_subject):
        raise bad_request("درس نامعتبر است.")
    subject = normalize_subject(raw_subject)
    existing = (
        g.db.execute(
            select(ChatSession).where(
                ChatSession.user_id == g.user.id, ChatSession.subject == subject
            )
        )
        .scalars()
        .first()
    )
    if existing:
        return jsonify(chat_session_dict(existing))
    session = ChatSession(user_id=g.user.id, subject=subject, title=f"گفتگوی {subject}")
    g.db.add(session)
    g.db.commit()
    g.db.refresh(session)
    return jsonify(chat_session_dict(session)), 201


def _get_owned_session(session_id: str) -> ChatSession | None:
    return (
        g.db.execute(
            select(ChatSession).where(
                ChatSession.id == session_id, ChatSession.user_id == g.user.id
            )
        )
        .scalars()
        .first()
    )


@bp.get("/sessions/<session_id>/messages")
@auth_required
def list_session_messages(session_id: str):
    session = _get_owned_session(session_id)
    if not session:
        raise not_found("گفتگو پیدا نشد.")
    rows = (
        g.db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc())
        )
        .scalars()
        .all()
    )
    if not rows:
        # Seed a subject-scoped opener so the thread isn't empty.
        opener = ChatMessage(
            user_id=g.user.id, session_id=session_id, author="ai",
            text=_subject_opener(session.subject),
        )
        g.db.add(opener)
        g.db.commit()
        rows = [opener]
    return jsonify({"messages": [chat_message_dict(m) for m in rows]})


@bp.post("/sessions/<session_id>/messages")
@auth_required
def post_session_message(session_id: str):
    session = _get_owned_session(session_id)
    if not session:
        raise not_found("گفتگو پیدا نشد.")
    body = request.get_json(silent=True) or {}
    text = (body.get("text") or "").strip()
    if not text:
        raise bad_request("پیام خالی است.")
    db = g.db
    user_msg = ChatMessage(
        user_id=g.user.id, session_id=session_id, author="user", text=text
    )
    db.add(user_msg)
    db.commit()

    # Subject scope travels to the provider — this is the seam the real
    # per-subject RAG fills later.
    reply_text = get_provider().chat_reply(text, subject=session.subject)
    ai_msg = ChatMessage(
        user_id=g.user.id, session_id=session_id, author="ai", text=reply_text
    )
    db.add(ai_msg)
    db.commit()
    return jsonify({"user": chat_message_dict(user_msg), "ai": chat_message_dict(ai_msg)})


# ── legacy flat thread (pre-sessions; backward-compat) ───────────────────────
@bp.get("/messages")
@auth_required
def list_messages():
    rows = (
        g.db.execute(
            select(ChatMessage)
            .where(ChatMessage.user_id == g.user.id, ChatMessage.session_id.is_(None))
            .order_by(ChatMessage.created_at.asc())
        )
        .scalars()
        .all()
    )
    if not rows:
        seed = ChatMessage(
            user_id=g.user.id, author="ai",
            text="سلام! من AI Teacher هستم. هر سؤال درسی داری بپرس یا بگو تا نقشهٔ راه بسازم.",
        )
        g.db.add(seed)
        g.db.commit()
        rows = [seed]
    return jsonify({"messages": [chat_message_dict(m) for m in rows]})


@bp.post("/messages")
@auth_required
def post_message():
    body = request.get_json(silent=True) or {}
    text = (body.get("text") or "").strip()
    if not text:
        raise bad_request("پیام خالی است.")
    db = g.db
    user_msg = ChatMessage(user_id=g.user.id, author="user", text=text)
    db.add(user_msg)
    db.commit()

    reply_text = get_provider().chat_reply(text)
    ai_msg = ChatMessage(user_id=g.user.id, author="ai", text=reply_text)
    db.add(ai_msg)
    db.commit()

    return jsonify({"user": chat_message_dict(user_msg), "ai": chat_message_dict(ai_msg)})
