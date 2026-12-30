#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Explicit subject switching and revision-scoped memory keys for Tutor sessions."""
import re
from typing import Optional, Tuple

from sqlalchemy import func, or_, update
from sqlalchemy.orm import Session

from backend.app.errors import APIError
from backend.app.models.auth import User
from backend.app.models.tutor import TutorMessage, TutorSession, _now
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.schemas.tutor import ChatSession

_REV_SUFFIX_RE = re.compile(r"^(?P<sid>.+):r(?P<rev>\d+)$")
UNASSIGNED_SUBJECT = "unassigned"


def memory_scope_key(session_id: str, revision: int = 0) -> str:
    """Memory partition key for a session segment.

    Revision 0 uses the plain ``session_id`` for full backwards compatibility
    with existing memory records and wiring tests.
    """
    rev = int(revision or 0)
    if rev <= 0:
        return session_id
    return f"{session_id}:r{rev}"


def parse_memory_scope(scope_key: str) -> Tuple[str, Optional[int]]:
    """Split ``'<session_id>:r<rev>'`` into ``(session_id, rev)``."""
    match = _REV_SUFFIX_RE.match(str(scope_key or ""))
    if match:
        return match.group("sid"), int(match.group("rev"))
    return str(scope_key or ""), None


def session_revision(session: Optional[TutorSession]) -> int:
    if session is None:
        return 0
    return int(getattr(session, "subject_revision", 0) or 0)


def _session_summary(repo: TutorRepository, session: TutorSession) -> ChatSession:
    from backend.app.services.tutor_service import TutorService

    rows = repo.list_messages(session.id) or []
    last_text = rows[-1].text if rows else ""
    return TutorService.session_out(session, len(rows), last_text)


def switch_subject(
    db: Session,
    user: User,
    session_id: str,
    subject: str,
    expected_revision: int,
) -> ChatSession:
    """Atomically switch a conversation's subject, bumping ``subject_revision``.

    - Preserves all prior messages, their ``subject_at_send``, ``subject_revision``,
      and ``evidence`` untouched (backfilling untagged legacy rows on first switch).
    - Rejects locked final-exam review chats (409).
    - Rejects stale ``expected_revision`` (409).
    - Idempotent when selecting the already-active subject at matching revision.
    """
    from backend.app.services.primary.access import (
        SUBJECT_LABELS,
        primary_grade_of,
        resolve_scope,
    )
    from backend.app.services.tutor_service import TutorService

    repo = TutorRepository(db)
    svc = TutorService(repo)
    session, existing_scope = svc.validate_session_access(user, session_id, allow_unassigned=True)

    if session.final_exam_question_id or session.final_exam_attempt_id:
        raise APIError(
            409,
            "SUBJECT_LOCKED",
            "درس گفتگوی مرور امتحان نهایی قابل تغییر نیست.",
        )

    current_rev = session_revision(session)
    if int(expected_revision) != current_rev:
        raise APIError(
            409,
            "REVISION_CONFLICT",
            "درس این گفتگو تغییر کرده است. دوباره بررسی کن.",
        )

    if primary_grade_of(user) is not None or existing_scope is not None:
        target_scope = resolve_scope(user, subject)
        if target_scope is None:
            raise APIError(
                409,
                "PRIMARY_SCOPE_MISMATCH",
                "تغییر مقطع در یک گفتگو مجاز نیست.",
            )
        if existing_scope is not None and (
            target_scope.grade != existing_scope.grade
            or target_scope.release_id != existing_scope.release_id
        ):
            raise APIError(
                409,
                "PRIMARY_SCOPE_MISMATCH",
                "پایه یا نسخه کتاب تغییر کرده است؛ گفتگوی تازه باز کن.",
            )
        target_subject = SUBJECT_LABELS.get(target_scope.subject_id, target_scope.subject_id)
        target_subject_en = target_scope.subject_id
        target_primary_scope = target_scope.to_dict()
        same_target = (
            session.subject == target_subject
            and session.primary_scope == target_primary_scope
        )
    else:
        rec = svc._resolve_subject(subject)
        target_subject = rec["subject"]
        target_subject_en = rec["subject_en"]
        target_primary_scope = None
        same_target = (
            session.subject == target_subject and session.primary_scope is None
        )

    if same_target:
        return _session_summary(repo, session)

    # Backfill legacy untagged messages in this session before bumping revision.
    old_subject = session.subject
    db.execute(
        update(TutorMessage)
        .where(
            TutorMessage.session_id == session.id,
            or_(
                TutorMessage.subject_at_send.is_(None),
                TutorMessage.subject_revision.is_(None),
            ),
        )
        .values(
            subject_at_send=func.coalesce(TutorMessage.subject_at_send, old_subject),
            subject_revision=func.coalesce(TutorMessage.subject_revision, 0),
        )
        .execution_options(synchronize_session=False)
    )

    new_rev = current_rev + 1
    result = db.execute(
        update(TutorSession)
        .where(
            TutorSession.id == session.id,
            func.coalesce(TutorSession.subject_revision, 0) == current_rev,
        )
        .values(
            subject=target_subject,
            subject_en=target_subject_en,
            primary_scope=target_primary_scope,
            subject_revision=new_rev,
            updated_at=_now(),
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        raise APIError(
            409,
            "REVISION_CONFLICT",
            "درس این گفتگو هم‌زمان تغییر کرده است.",
        )

    db.commit()
    db.refresh(session)
    return _session_summary(repo, session)
