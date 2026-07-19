"""Roadmap library + detail + AI generation.

  GET   /api/app/roadmaps?state=active|done      -> [summary]
  POST  /api/app/roadmaps        {goal}           -> detail (created)
  GET   /api/app/roadmaps/<id>                     -> detail
"""
from __future__ import annotations

from flask import Blueprint, g, jsonify, request
from sqlalchemy import select

from ..auth import auth_required
from ..errors import bad_request, not_found
from ..models import Roadmap, RoadmapStep
from ..serialize import roadmap_detail, roadmap_summary
from ..services.ai_stubs import get_provider

bp = Blueprint("roadmaps", __name__, url_prefix="/api/app/roadmaps")


@bp.get("")
@auth_required
def list_roadmaps():
    user = g.user
    db = g.db
    state = (request.args.get("state") or "").strip()
    q = select(Roadmap).where(Roadmap.user_id == user.id).order_by(Roadmap.created_at.desc())
    if state in {"active", "done"}:
        q = q.where(Roadmap.state == state)
    rows = db.execute(q).scalars().all()
    return jsonify({"roadmaps": [roadmap_summary(r) for r in rows]})


@bp.post("")
@auth_required
def generate_roadmap():
    user = g.user
    db = g.db
    body = request.get_json(silent=True) or {}
    goal = (body.get("goal") or body.get("topic") or "").strip()
    if not goal:
        raise bad_request("هدف نقشهٔ راه را بنویس.")

    plan = get_provider().plan_roadmap(goal)
    rm = Roadmap(
        user_id=user.id,
        title=plan.title,
        subtitle=plan.subtitle,
        goal_title=plan.goal_title,
        source_book=plan.book,
        source_kind="chat",
        state="active",
    )
    db.add(rm)
    db.flush()
    for i, step in enumerate(plan.steps, start=1):
        db.add(
            RoadmapStep(
                roadmap_id=rm.id,
                order=i,
                title=step.title,
                meta=step.meta,
                state="active" if i == 1 else "locked",
                progress=0,
                minutes=step.minutes,
                xp=step.xp,
                reward=step.reward,
            )
        )
    db.commit()
    # Re-fetch with steps loaded for the detail serializer.
    rm = db.execute(select(Roadmap).where(Roadmap.id == rm.id)).scalar_one()
    return jsonify(roadmap_detail(rm))


@bp.get("/<roadmap_id>")
@auth_required
def get_roadmap(roadmap_id: str):
    db = g.db
    rm = db.execute(select(Roadmap).where(Roadmap.id == roadmap_id, Roadmap.user_id == g.user.id)).scalars().first()
    if rm is None:
        raise not_found("نقشهٔ راه پیدا نشد.")
    return jsonify(roadmap_detail(rm))
