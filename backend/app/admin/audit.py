#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Writes the panel's audit rows (PRD §8.2).

Two properties this module is built around.

*Isolated session.* An audit row is written on its own session, never the one
starlette_admin opened for the request. Sharing that session would mean a failed
audit `flush()` poisons the transaction carrying the action itself, and the
rollback that cleans it up would undo the very edit we were trying to record. It
also means a `read` audit survives a request that later errors — which is what
you want: the transcript was still shown to that person.

*Best effort.* An audit failure must never be the reason a staff member cannot do
their job, and must never turn a refused request into a 500. The write is
wrapped, the failure is logged loudly, the request continues. Failing closed here
takes the whole panel down exactly when the audit table is the broken thing.
"""
import logging

from starlette.requests import Request

from backend.app.admin.roles import Role, Tier
from backend.app.models.admin_audit import AdminAuditLog

log = logging.getLogger("admin.audit")

# Set once by `build_admin`; the panel's routes live outside FastAPI's dependency
# graph, so there is no `Depends(get_db)` to reach for here.
_session_factory = None


def configure(session_factory) -> None:
    global _session_factory
    _session_factory = session_factory


def _client_ip(request: Request) -> str | None:
    """Prefer the proxy's first hop; the panel sits behind one in production."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:45]
    return getattr(getattr(request, "client", None), "host", None)


def record(request: Request, action: str, *,
           view_identity: str | None = None,
           tier: Tier | None = None,
           row_pk=None,
           detail: str | None = None) -> None:
    """Append one row. Never raises."""
    if _session_factory is None:
        log.warning("audit not configured; dropped: %s %s", action, view_identity)
        return

    role = getattr(request.state, "admin_role", None)
    db = None
    try:
        db = _session_factory()
        db.add(AdminAuditLog(
            actor_user_id=str(getattr(request.state, "admin_user_id", "") or "unknown"),
            actor_phone=getattr(request.state, "admin_phone", None),
            actor_role=role.value if isinstance(role, Role) else None,
            action=action,
            view_identity=view_identity,
            tier=tier.value if isinstance(tier, Tier) else None,
            row_pk=None if row_pk is None else str(row_pk)[:64],
            client_ip=_client_ip(request),
            detail=str(detail)[:500] if detail else None,
        ))
        db.commit()
    except Exception:  # noqa: BLE001 - see module docstring
        log.exception("failed to write audit row: %s %s", action, view_identity)
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:  # noqa: BLE001
                pass
