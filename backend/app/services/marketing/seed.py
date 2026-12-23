#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Seed the win-back flows once, additively.

Idempotent by `marketing_flows.key` and `(flow, step_index)`: a re-run creates
only what is missing and never overwrites an edit made in the panel (mode,
copy, thresholds). All flows start `off`; activation is an operator action.
"""
from sqlalchemy.orm import Session

from backend.app.models.billing import FeatureCreditPrice
from backend.app.models.marketing import MarketingFlow, MarketingStep
from backend.app.services.marketing.copy import FLOW_SEEDS
from backend.app.services.marketing.campaign_service import LEGACY_TEMPLATE_MAP


def _credits_per_tutor_message(db: Session) -> int:
    row = db.get(FeatureCreditPrice, "tutor.message")
    return row.credits if row is not None and row.credits > 0 else 1


def seed_marketing_flows(db: Session) -> list[str]:
    """Create missing flows/steps; return the human-readable actions taken."""
    actions: list[str] = []
    changed = False
    per_question = _credits_per_tutor_message(db)

    for spec in FLOW_SEEDS:
        flow = db.query(MarketingFlow).filter_by(key=spec["key"]).one_or_none()
        if flow is None:
            flow = MarketingFlow(
                key=spec["key"], title_fa=spec["title_fa"],
                priority=spec["priority"], mode="off",
                template_key=LEGACY_TEMPLATE_MAP.get(spec["key"]))
            db.add(flow)
            db.flush()
            actions.append(f"flow {spec['key']}: created")
        elif not flow.template_key:
            flow.template_key = LEGACY_TEMPLATE_MAP.get(spec["key"])
            changed = True

        for step_spec in spec["steps"]:
            exists = (db.query(MarketingStep)
                      .filter_by(flow_id=flow.id, step_index=step_spec["step_index"])
                      .one_or_none())
            if exists is not None:
                continue
            db.add(MarketingStep(
                flow_id=flow.id,
                step_index=step_spec["step_index"],
                delay_days=step_spec["delay_days"],
                push_title=step_spec["push_title"],
                push_body=step_spec["push_body"],
                inbox_title=step_spec["inbox_title"],
                inbox_body=step_spec["inbox_body"],
                path=step_spec["path"],
                grant_credits=step_spec.get("grant_questions", 0) * per_question,
            ))
            actions.append(f"flow {spec['key']} step {step_spec['step_index']}: created")

    if actions or changed:
        db.commit()
    return actions
