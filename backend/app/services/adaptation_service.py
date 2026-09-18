#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic roadmap-adaptation proposals.

Every operation is derived purely from mastery thresholds (02-roadmap-
mastery-and-adaptation.md) — no LLM call in this module at all. AI may only
generate the *content* of a remedial node after the student has selected it
(a later, separate lesson-generation call), never the decision to propose or
apply a change.
"""
from typing import Optional
from uuid import uuid4

from backend.app.models.adaptive_learning import (
    AdaptationProposal, AdaptiveRoadmapNode, LearningSession, RoadmapVersion)
from backend.app.repositories.adaptive_learning_repository import (
    AdaptiveLearningRepository, VersionConflict)
from backend.app.services.adaptive_roadmap_service import InvalidRoadmap, validate_candidate
from backend.app.services.mastery_service import MasteryState, classify_mastery

# per-operation extra time this rule typically adds/removes, shown to the
# student as the proposal's time-impact before they approve anything
_REMEDIATION_MINUTES = 15
_PRACTICE_BONUS_MINUTES = 10
_REVIEW_TRIM_MINUTES = -10

# Score bands from «قواعد اصلاح مسیر» in 02-roadmap-mastery-and-adaptation.md.
# Deliberately NOT the classification bands in mastery_service: the spec draws
# the remediation line at 50, while `weak` ends at 39. A skill at 42 is labelled
# `learning` yet still needs remediation, so branching on the label silently
# dropped that whole 40–49 band.
_REMEDIATION_BELOW = 50.0
_PRACTICE_BELOW = 70.0


class InvalidSelection(Exception):
    """A selected operation subset produces an invalid roadmap (e.g. removes
    a node another selected/kept node still depends on)."""


class NoActiveRoadmap(Exception):
    pass


def _node_to_dict(n: AdaptiveRoadmapNode) -> dict:
    return {"node_key": n.node_key, "order": n.order, "skill_ids": list(n.skill_ids or []),
            "target_skill_id": n.target_skill_id,
            "prerequisite_skill_ids": list(n.prerequisite_skill_ids or []),
            "learning_objective": n.learning_objective, "node_type": n.node_type,
            "estimated_minutes": n.estimated_minutes,
            "prerequisites": list(n.prerequisites or []), "mastery_target": n.mastery_target,
            "source_chunk_ids": list(n.source_chunk_ids or [])}


def apply_operations(candidate: list[dict], operations: list[dict]) -> list[dict]:
    """Pure transform: candidate roadmap nodes + selected operations -> a new
    candidate. Does not validate the result — the caller re-validates with
    adaptive_roadmap_service.validate_candidate."""
    result = [dict(n) for n in candidate]
    for op in operations:
        kind = op["type"]
        if kind == "add_node":
            idx = next((i for i, n in enumerate(result)
                       if n["node_key"] == op.get("before_node_id")), len(result))
            result.insert(idx, dict(op["node"]))
        elif kind == "remove_node":
            result = [n for n in result if n["node_key"] != op.get("node_id")]
        elif kind == "move_node":
            node = next((n for n in result if n["node_key"] == op.get("node_id")), None)
            if node is not None:
                result.remove(node)
                new_index = min(max(op.get("new_order", 1) - 1, 0), len(result))
                result.insert(new_index, node)
        elif kind == "change_duration":
            for n in result:
                if n["node_key"] == op.get("node_id"):
                    n["estimated_minutes"] = max(
                        5, n["estimated_minutes"] + op.get("delta_minutes", 0))
    for i, n in enumerate(result, start=1):
        n["order"] = i
    return result


class AdaptationService:
    def __init__(self, repo: AdaptiveLearningRepository):
        self.repo = repo

    def build_proposal(self, session: LearningSession,
                       mastery: Optional[dict[str, MasteryState]] = None) -> AdaptationProposal:
        if not session.current_roadmap_version_id:
            raise NoActiveRoadmap(f"session {session.id} has no active roadmap")
        version = self.repo.db.get(RoadmapVersion, session.current_roadmap_version_id)
        nodes = self.repo.get_nodes(version.id)

        operations: list[dict] = []
        remaining_minutes = max(0, session.time_budget_minutes - version.total_minutes)
        remediation_added = False
        seen: set[tuple[str, str]] = set()

        # First spend the reserve on the highest-priority case: one weak
        # prerequisite. Target-skill practice must not consume the reserve
        # before a later dependent node gets its required remediation.
        for node in nodes:
            for skill_id in (node.prerequisite_skill_ids or []):
                state = (mastery or {}).get(skill_id)
                if state is None:
                    state = self.repo.get_mastery_state(session.id, skill_id)
                if state.evidence_count == 0:
                    continue
                if (state.score < _REMEDIATION_BELOW and not remediation_added
                        and remaining_minutes >= _REMEDIATION_MINUTES):
                    operations.extend(self._operations_for(node, skill_id, state))
                    remaining_minutes -= _REMEDIATION_MINUTES
                    remediation_added = True
                    seen.add(("add_node", skill_id))
                    break
            if remediation_added:
                break

        # Then use any remaining reserve for developing prerequisites/targets.
        for node in nodes:
            for skill_id in (node.prerequisite_skill_ids or []):
                state = (mastery or {}).get(skill_id)
                if state is None:
                    state = self.repo.get_mastery_state(session.id, skill_id)
                if state.evidence_count == 0:
                    continue
                if (_REMEDIATION_BELOW <= state.score < _PRACTICE_BELOW
                        and remaining_minutes >= _PRACTICE_BONUS_MINUTES):
                    key = ("change_duration", node.node_key)
                    if key not in seen:
                        operations.extend(self._operations_for(node, skill_id, state))
                        remaining_minutes -= _PRACTICE_BONUS_MINUTES
                        seen.add(key)

            target_skill_id = node.target_skill_id
            if not target_skill_id:
                continue
            state = (mastery or {}).get(target_skill_id)
            if state is None:
                state = self.repo.get_mastery_state(session.id, target_skill_id)
            if state.evidence_count == 0:
                continue
            if state.score < _PRACTICE_BELOW and remaining_minutes >= _PRACTICE_BONUS_MINUTES:
                key = ("change_duration", node.node_key)
                if key not in seen:
                    operations.append({"type": "change_duration", "node_id": node.node_key,
                                      "delta_minutes": _PRACTICE_BONUS_MINUTES,
                                      "reason": f"تمرین بیشتر برای {target_skill_id} پیشنهاد می‌شود.",
                                      "skill_id": target_skill_id,
                                      "time_delta_minutes": _PRACTICE_BONUS_MINUTES})
                    remaining_minutes -= _PRACTICE_BONUS_MINUTES
                    seen.add(key)
            elif classify_mastery(state) == "mastered" and node.node_type == "review":
                operations.extend(self._operations_for(node, target_skill_id, state))
                remaining_minutes += node.estimated_minutes

        for i, op in enumerate(operations, start=1):
            op["id"] = f"op{i}"
        return self.repo.create_adaptation_proposal(session.id, version.id, operations)

    def _operations_for(self, node: AdaptiveRoadmapNode, skill_id: str,
                        state: MasteryState) -> list[dict]:
        if state.score < _REMEDIATION_BELOW:
            remediation = {
                "node_key": f"remediation-{skill_id}-{uuid4().hex[:8]}",
                "order": 0, "skill_ids": [skill_id],
                "learning_objective": f"جبران پیش‌نیاز {skill_id}", "node_type": "practice",
                "estimated_minutes": _REMEDIATION_MINUTES, "prerequisites": [],
                "mastery_target": 70, "source_chunk_ids": list(node.source_chunk_ids or []),
            }
            return [{"type": "add_node", "before_node_id": node.node_key,
                    "node": remediation, "reason": f"تسلط بر پیش‌نیاز {skill_id} پایین است.",
                    "skill_id": skill_id, "time_delta_minutes": _REMEDIATION_MINUTES}]
        if state.score < _PRACTICE_BELOW:
            return [{"type": "change_duration", "node_id": node.node_key,
                    "delta_minutes": _PRACTICE_BONUS_MINUTES,
                    "reason": f"تمرین بیشتر برای {skill_id} پیشنهاد می‌شود.",
                    "skill_id": skill_id, "time_delta_minutes": _PRACTICE_BONUS_MINUTES}]
        if classify_mastery(state) == "mastered" and node.node_type == "review":
            return [{"type": "remove_node", "node_id": node.node_key,
                    "reason": f"مرور {skill_id} با تسلط بالا لازم نیست.", "skill_id": skill_id,
                    "time_delta_minutes": -node.estimated_minutes}]
        return []  # "acceptable", or "mastered" on a non-review node: keep as is

    def apply_proposal(self, session: LearningSession, proposal: AdaptationProposal,
                       operation_ids: list[str], expected_version: int
                       ) -> Optional[RoadmapVersion]:
        if not operation_ids:
            self.repo.resolve_proposal(proposal, "rejected")
            return None

        by_id = {op["id"]: op for op in proposal.operations}
        try:
            selected = [by_id[oid] for oid in operation_ids]
        except KeyError as e:
            raise InvalidSelection(f"unknown operation id: {e.args[0]}") from e

        base_version = self.repo.db.get(RoadmapVersion, proposal.base_roadmap_version_id)
        candidate = [_node_to_dict(n) for n in self.repo.get_nodes(base_version.id)]
        adapted = apply_operations(candidate, selected)
        try:
            validated = validate_candidate(adapted, session.time_budget_minutes)
        except InvalidRoadmap as e:
            raise InvalidSelection(", ".join(e.codes)) from e

        new_version = self.repo.create_roadmap_version(session.id, validated, source="adapted")
        try:
            activated = self.repo.activate_roadmap(session.id, new_version.id, expected_version)
        except VersionConflict:
            raise
        self.repo.resolve_proposal(proposal, "applied")
        return activated
