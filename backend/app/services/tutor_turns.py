#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Idempotent turn receipt lifecycle and crash/timeout reconciliation."""
import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.errors import conflict
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.models.tutor_turn import TutorTurn
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.entitlement_service import EntitlementService

TurnOutcome = Literal["claimed", "processing", "waiting", "done", "deleted"]


@dataclass
class TurnClaim:
    outcome: TurnOutcome
    turn: TutorTurn
    session: Optional[TutorSession] = None
    user: Optional[TutorMessage] = None
    ai: Optional[TutorMessage] = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _req_str(request_id: UUID | str) -> str:
    return str(request_id).strip().lower()


def payload_hash_for(payload: dict[str, Any]) -> str:
    """Stable SHA-256 fingerprint of a turn payload (ignores visit_id/transport)."""
    cleaned = {
        k: v
        for k, v in payload.items()
        if k not in ("visit_id", "transport", "stream")
    }
    encoded = json.dumps(cleaned, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def next_charge_ref(turn: TutorTurn) -> str:
    """Stable unique ledger ref for this turn's current attempt."""
    return f"turn:{turn.id}:a{int(turn.attempt or 1)}"


def get_turn_for_owner(db: Session, user_id: str, request_id: UUID | str) -> Optional[TutorTurn]:
    return db.execute(
        select(TutorTurn).where(
            TutorTurn.user_id == user_id,
            TutorTurn.request_id == _req_str(request_id),
        )
    ).scalar_one_or_none()


def _load_done_result(db: Session, user_id: str, turn: TutorTurn) -> TurnClaim:
    """Resolve a done receipt against persisted owner rows without resurrecting deletes."""
    if not turn.session_id or not turn.user_message_id or not turn.ai_message_id:
        return TurnClaim(outcome="deleted", turn=turn)
    session = db.get(TutorSession, turn.session_id)
    if session is None or session.user_id != user_id:
        return TurnClaim(outcome="deleted", turn=turn)
    user_msg = db.get(TutorMessage, turn.user_message_id)
    ai_msg = db.get(TutorMessage, turn.ai_message_id)
    if (
        user_msg is None
        or ai_msg is None
        or user_msg.session_id != session.id
        or ai_msg.session_id != session.id
    ):
        return TurnClaim(outcome="deleted", turn=turn)
    return TurnClaim(outcome="done", turn=turn, session=session, user=user_msg, ai=ai_msg)


def claim_turn(
    db: Session,
    user_id: str,
    request_id: UUID | str,
    payload_hash: str,
    *,
    attachment_id: Optional[str] = None,
    voice_id: Optional[str] = None,
    session_id: Optional[str] = None,
    allow_waiting_update: bool = False,
) -> TurnClaim:
    """Atomically claim ``(user_id, request_id)`` before any billable/LLM work."""
    rid = _req_str(request_id)
    now = _utcnow()
    fresh = TutorTurn(
        user_id=user_id,
        request_id=rid,
        payload_hash=payload_hash,
        status="processing",
        attempt=1,
        session_id=session_id,
        attachment_id=attachment_id,
        voice_id=voice_id,
        created_at=now,
        updated_at=now,
    )
    try:
        with db.begin_nested():
            db.add(fresh)
            db.flush()
        db.commit()
        db.refresh(fresh)
        return TurnClaim(outcome="claimed", turn=fresh)
    except IntegrityError:
        db.rollback()

    existing = get_turn_for_owner(db, user_id, rid)
    if existing is None:
        raise conflict("TURN_STATE_CONFLICT", "وضعیت درخواست نامشخص است؛ دوباره تلاش کنید.")

    if existing.status == "waiting" and allow_waiting_update:
        result = db.execute(
            update(TutorTurn)
            .where(TutorTurn.id == existing.id, TutorTurn.status == "waiting")
            .values(
                status="processing",
                payload_hash=payload_hash,
                attempt=(existing.attempt or 1) + 1,
                error_code=None,
                updated_at=_utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        db.commit()
        db.refresh(existing)
        if result.rowcount == 1:
            return TurnClaim(outcome="claimed", turn=existing)
        return TurnClaim(outcome="processing", turn=existing)

    if existing.payload_hash != payload_hash:
        raise conflict("REQUEST_ID_CONFLICT", "این شناسه درخواست با محتوای متفاوت ثبت شده است.")

    if existing.status == "done":
        return _load_done_result(db, user_id, existing)
    if existing.status == "processing":
        return TurnClaim(outcome="processing", turn=existing)
    if existing.status == "waiting":
        return TurnClaim(outcome="waiting", turn=existing)

    # failed -> allow controlled retry with a fresh attempt/charge_ref
    result = db.execute(
        update(TutorTurn)
        .where(TutorTurn.id == existing.id, TutorTurn.status == "failed")
        .values(
            status="processing",
            attempt=(existing.attempt or 1) + 1,
            error_code=None,
            charge_feature=None,
            charge_ref=None,
            charge_day=None,
            updated_at=_utcnow(),
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.refresh(existing)
    if result.rowcount == 1:
        return TurnClaim(outcome="claimed", turn=existing)
    return TurnClaim(outcome="processing", turn=existing)


def record_charge(
    db: Session,
    turn_id: str,
    feature_key: str,
    charge_ref: str,
    charge_day: date,
) -> None:
    """Persist the reserved charge coordinates so crash recovery can refund day D."""
    db.execute(
        update(TutorTurn)
        .where(TutorTurn.id == turn_id)
        .values(
            charge_feature=feature_key,
            charge_ref=charge_ref,
            charge_day=charge_day,
            updated_at=_utcnow(),
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()


def mark_waiting(
    db: Session,
    turn_id: str,
    *,
    waiting_payload: dict[str, Any],
    cached_reading: Optional[dict[str, Any]] = None,
) -> None:
    """Pause the turn awaiting explicit subject choice or mismatch confirmation."""
    values: dict[str, Any] = {
        "status": "waiting",
        "waiting_payload": waiting_payload,
        "updated_at": _utcnow(),
    }
    if cached_reading is not None:
        values["cached_reading"] = cached_reading
    db.execute(
        update(TutorTurn)
        .where(TutorTurn.id == turn_id)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    db.commit()


def complete_turn(
    db: Session,
    turn: TutorTurn | str,
    user_msg: TutorMessage,
    ai_msg: TutorMessage,
    *,
    session_id: Optional[str] = None,
    commit: bool = True,
) -> None:
    """Atomically bind both messages and mark the receipt done in the current tx."""
    turn_id = turn.id if isinstance(turn, TutorTurn) else turn
    db.flush()
    db.execute(
        update(TutorTurn)
        .where(TutorTurn.id == turn_id)
        .values(
            status="done",
            session_id=session_id or user_msg.session_id,
            user_message_id=user_msg.id,
            ai_message_id=ai_msg.id,
            waiting_payload=None,
            error_code=None,
            updated_at=_utcnow(),
        )
        .execution_options(synchronize_session=False)
    )
    if commit:
        db.commit()


def fail_turn(db: Session, turn_id: str, error_code: str) -> None:
    db.execute(
        update(TutorTurn)
        .where(TutorTurn.id == turn_id, TutorTurn.status != "done")
        .values(
            status="failed",
            error_code=(error_code or "ERROR")[:64],
            updated_at=_utcnow(),
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()


def reconcile_abandoned_turn(db: Session, turn_id: str) -> str:
    """Reconcile a turn stuck in ``processing`` against persisted messages and ledger.

    - If both owner messages exist in the DB: promote to ``done`` with no refund.
    - Otherwise: refund the recorded charge once (using the captured Tehran
      ``charge_day`` and ``charge_ref``) and mark ``failed`` so a retry gets a
      fresh ``charge_ref``.
    """
    turn = db.get(TutorTurn, turn_id)
    if turn is None:
        return "missing"
    if turn.status != "processing":
        return turn.status

    # Did both messages commit before the worker stopped?
    if turn.session_id and turn.user_message_id and turn.ai_message_id:
        u_msg = db.get(TutorMessage, turn.user_message_id)
        a_msg = db.get(TutorMessage, turn.ai_message_id)
        session = db.get(TutorSession, turn.session_id)
        if (
            session is not None
            and session.user_id == turn.user_id
            and u_msg is not None
            and a_msg is not None
            and u_msg.session_id == session.id
            and a_msg.session_id == session.id
        ):
            db.execute(
                update(TutorTurn)
                .where(TutorTurn.id == turn.id, TutorTurn.status == "processing")
                .values(status="done", error_code=None, updated_at=_utcnow())
                .execution_options(synchronize_session=False)
            )
            db.commit()
            return "done"

    if turn.charge_ref and turn.charge_feature:
        credits = CreditService(db)
        if not credits.has_refund(turn.user_id, turn.charge_ref):
            EntitlementService(db).refund(
                turn.user_id,
                turn.charge_feature,
                day=turn.charge_day,
                ref=turn.charge_ref,
            )

    db.execute(
        update(TutorTurn)
        .where(TutorTurn.id == turn.id, TutorTurn.status == "processing")
        .values(status="failed", error_code="RECONCILED_ABANDONED", updated_at=_utcnow())
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return "failed"
