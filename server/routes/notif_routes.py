"""Notifications (lock-screen style center).

  GET    /api/app/notifications          -> [notification]
  DELETE /api/app/notifications/<id>     -> {dismissed: true}
"""
from __future__ import annotations

from flask import Blueprint, g, jsonify
from sqlalchemy import select

from ..auth import auth_required
from ..errors import not_found
from ..models import Notification
from ..serialize import notification_dict

bp = Blueprint("notifications", __name__, url_prefix="/api/app/notifications")


@bp.get("")
@auth_required
def list_notifications():
    rows = (
        g.db.execute(
            select(Notification)
            .where(Notification.user_id == g.user.id, Notification.dismissed.is_(False))
            .order_by(Notification.created_at.desc())
        )
        .scalars()
        .all()
    )
    return jsonify({"notifications": [notification_dict(n) for n in rows]})


@bp.delete("/<nid>")
@auth_required
def dismiss(nid: str):
    n = g.db.execute(
        select(Notification).where(Notification.id == nid, Notification.user_id == g.user.id)
    ).scalars().first()
    if n is None:
        raise not_found("اعلان پیدا نشد.")
    n.dismissed = True
    g.db.commit()
    return jsonify({"dismissed": True})
