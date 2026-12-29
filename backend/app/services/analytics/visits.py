#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Guest visit tracking, short-lived visit tokens, and one-way account binding."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.errors import too_many_requests, unauthorized
from backend.app.models.analytics import (
    AnalyticsAccountAttribution,
    AnalyticsVisit,
    AnalyticsVisitEvent,
)
from backend.app.services.analytics.events import pseudonym

VISIT_TOKEN_TTL = timedelta(hours=24)
VISIT_RATE_LIMIT_PER_MIN = 120


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _salted_hash(namespace: str, raw: str) -> str:
    payload = f"{settings.ANALYTICS_PSEUDONYM_SALT}:{namespace}:{raw}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def install_pseudonym(install_id: str) -> str:
    return _salted_hash("install", install_id)


def open_pseudonym(open_id: str) -> str:
    return _salted_hash("open", open_id)


def hash_visit_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_or_resume_visit(
    db: Session,
    *,
    install_id: str,
    open_id: str,
    channel: str,
    version: str,
) -> tuple[str, str]:
    """Create or resume a visit for ``(install_id, open_id)``.

    Idempotent on the visit row (returns the same ``visit_id``). Rotates a
    fresh server-issued token on retry while storing only its SHA-256 digest.
    """
    inst_key = install_pseudonym(install_id)
    op_key = open_pseudonym(open_id)
    now = _utcnow()
    raw_token = secrets.token_urlsafe(32)
    digest = hash_visit_token(raw_token)
    expires_at = now + VISIT_TOKEN_TTL
    clean_version = (version or "unknown").strip()[:32] or "unknown"

    existing = db.execute(
        select(AnalyticsVisit).where(
            AnalyticsVisit.install_key == inst_key,
            AnalyticsVisit.open_key == op_key,
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.token_hash = digest
        existing.token_expires_at = expires_at
        db.commit()
        return existing.id, raw_token

    visit = AnalyticsVisit(
        install_key=inst_key,
        open_key=op_key,
        token_hash=digest,
        token_expires_at=expires_at,
        channel=channel,
        app_version=clean_version,
        created_at=now,
    )
    try:
        with db.begin_nested():
            db.add(visit)
            db.flush()
        db.commit()
        return visit.id, raw_token
    except IntegrityError:
        db.rollback()
        existing = db.execute(
            select(AnalyticsVisit).where(
                AnalyticsVisit.install_key == inst_key,
                AnalyticsVisit.open_key == op_key,
            )
        ).scalar_one()
        existing.token_hash = digest
        existing.token_expires_at = expires_at
        db.commit()
        return existing.id, raw_token


def _resolve_visit(db: Session, token: Optional[str]) -> AnalyticsVisit:
    if not token or len(token) > 256:
        raise unauthorized("اعتبار بازدید نامعتبر است.", code="INVALID_VISIT_TOKEN")
    visit = db.execute(
        select(AnalyticsVisit).where(
            AnalyticsVisit.token_hash == hash_visit_token(token.strip())
        )
    ).scalar_one_or_none()
    if visit is None or _as_naive(visit.token_expires_at) < _utcnow():
        raise unauthorized("اعتبار بازدید نامعتبر است.", code="INVALID_VISIT_TOKEN")
    return visit


def record_visit_event(
    db: Session,
    *,
    token: Optional[str],
    event_id: str,
    event_type: str,
    entry: str,
    input_kind: Optional[str] = None,
) -> bool:
    """Persist one validated guest event for a valid visit token.

    Returns True when inserted, False when deduplicated by ``event_id``.
    """
    visit = _resolve_visit(db, token)
    now = _utcnow()
    window_start = now - timedelta(minutes=1)
    recent_count = (
        db.query(AnalyticsVisitEvent)
        .filter(
            AnalyticsVisitEvent.visit_id == visit.id,
            AnalyticsVisitEvent.occurred_at >= window_start,
        )
        .count()
    )
    if recent_count >= VISIT_RATE_LIMIT_PER_MIN:
        raise too_many_requests(
            "تعداد درخواست‌های ثبت رویداد بیش از حد مجاز است.",
            code="ANALYTICS_RATE_LIMITED",
        )

    row = AnalyticsVisitEvent(
        event_id=event_id,
        visit_id=visit.id,
        install_key=visit.install_key,
        event_type=event_type,
        entry=entry,
        input_kind=input_kind,
        occurred_at=now,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        return False
    db.commit()
    return True


def bind_visit(db: Session, token: Optional[str], user_id: str) -> bool:
    """One-way binding of a valid visit token to ``user_id``.

    An already-bound visit can never be rebound to a different account.
    Writes ``AnalyticsAccountAttribution`` once per account using the first
    entry event observed on that visit when available.
    """
    if not token or not user_id:
        return False
    visit = db.execute(
        select(AnalyticsVisit).where(
            AnalyticsVisit.token_hash == hash_visit_token(token.strip())
        )
    ).scalar_one_or_none()
    if visit is None or _as_naive(visit.token_expires_at) < _utcnow():
        return False

    ukey = pseudonym(user_id)
    now = _utcnow()

    result = db.execute(
        update(AnalyticsVisit)
        .where(
            AnalyticsVisit.id == visit.id,
            AnalyticsVisit.user_key.is_(None),
        )
        .values(user_key=ukey, bound_at=now)
        .execution_options(synchronize_session=False)
    )
    db.flush()
    db.refresh(visit)
    if visit.user_key != ukey:
        db.commit()
        return False

    first_entry = (
        db.execute(
            select(AnalyticsVisitEvent.entry)
            .where(AnalyticsVisitEvent.visit_id == visit.id)
            .order_by(AnalyticsVisitEvent.occurred_at.asc())
            .limit(1)
        ).scalar_one_or_none()
    )
    try:
        with db.begin_nested():
            db.add(
                AnalyticsAccountAttribution(
                    user_key=ukey,
                    first_visit_id=visit.id,
                    install_key=visit.install_key,
                    channel=visit.channel,
                    app_version=visit.app_version,
                    first_entry=first_entry,
                    bound_at=now,
                )
            )
            db.flush()
    except IntegrityError:
        pass
    db.commit()
    return bool(result.rowcount == 1)


def visit_belongs_to_user(db: Session, visit_id: Optional[str], user_id: str) -> bool:
    """True when ``visit_id`` exists and is bound to ``user_id``."""
    if not visit_id or not user_id:
        return False
    visit = db.get(AnalyticsVisit, visit_id)
    return visit is not None and visit.user_key == pseudonym(user_id)
