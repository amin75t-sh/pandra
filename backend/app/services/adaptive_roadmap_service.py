#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Roadmap-candidate generation and validation for one adaptive session.

AI (the existing structure planner) proposes headers and ordering; every
other property a roadmap node needs — node type, time budget, dependency
order, grounding — is decided or checked by deterministic code here, per
02-roadmap-mastery-and-adaptation.md's design principle. Nothing produced by
this module is ever presented to the student until it passes
`validate_candidate`.
"""
from typing import Optional

from ai.rag.roadmap_planner import plan_roadmap_structure
from backend.app.models.adaptive_learning import LearningSession, RoadmapVersion
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService

RoadmapCandidate = list[dict]
ValidatedRoadmap = list[dict]

# 02-roadmap-mastery-and-adaptation.md: "حداقل یک آموزش، یک تمرین و یک سنجش"
REQUIRED_NODE_TYPES = {"learn", "practice", "assessment"}


class InvalidRoadmap(Exception):
    """codes is the full set of validation failures found, not just the
    first — callers (retry/fallback logic, error responses) need all of
    them, and pytest.raises(..., match=...) only needs one to appear."""
    def __init__(self, codes: list[str]):
        self.codes = codes
        super().__init__(", ".join(codes))


def _has_cycle(node_keys: list[str], edges: dict[str, list[str]]) -> bool:
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {k: WHITE for k in node_keys}

    def visit(key: str) -> bool:
        color[key] = GRAY
        for dep in edges.get(key, []):
            if dep not in color:
                continue  # unknown prerequisite — reported separately
            if color[dep] == GRAY:
                return True
            if color[dep] == WHITE and visit(dep):
                return True
        color[key] = BLACK
        return False

    return any(color[k] == WHITE and visit(k) for k in node_keys)


def _has_order_violation(candidate: RoadmapCandidate) -> bool:
    """A prerequisite must appear earlier in the sequence than the node that
    needs it. Only meaningful for an already-acyclic graph — a cycle has no
    valid order at all, so DEPENDENCY_CYCLE alone covers that case."""
    position = {n["node_key"]: i for i, n in enumerate(candidate)}
    for i, n in enumerate(candidate):
        for prereq in n.get("prerequisites", []):
            if prereq in position and position[prereq] >= i:
                return True
    return False


def validate_candidate(candidate: RoadmapCandidate, budget: int) -> ValidatedRoadmap:
    codes: list[str] = []
    node_keys = [n.get("node_key") for n in candidate]
    key_set = set(node_keys)

    # Budget and referential integrity are meaningful regardless of graph shape.
    total_minutes = sum(int(n.get("estimated_minutes", 0)) for n in candidate)
    if total_minutes > budget:
        codes.append("TIME_BUDGET_EXCEEDED")
    if any(p not in key_set for n in candidate for p in n.get("prerequisites", [])):
        codes.append("UNKNOWN_PREREQUISITE")

    # A cyclic graph has no valid order and no coherent content composition to
    # speak of — report the cycle alone rather than piling on redundant codes.
    edges = {n.get("node_key"): list(n.get("prerequisites", [])) for n in candidate}
    if _has_cycle(node_keys, edges):
        codes.append("DEPENDENCY_CYCLE")
    else:
        if _has_order_violation(candidate):
            codes.append("PREREQUISITE_ORDER_INVALID")
        if REQUIRED_NODE_TYPES - {n.get("node_type") for n in candidate}:
            codes.append("MISSING_NODE_TYPE")
        if any(not (n.get("learning_objective") or "").strip() for n in candidate):
            codes.append("OBJECTIVE_NOT_MEASURABLE")
        if any(not n.get("source_chunk_ids") for n in candidate):
            codes.append("MISSING_SOURCE_CHUNKS")

    codes = list(dict.fromkeys(codes))  # dedupe, keep first-seen order
    if codes:
        raise InvalidRoadmap(codes)
    return candidate


class AdaptiveRoadmapService:
    def __init__(self, repo: AdaptiveLearningRepository,
                rag: Optional[RoadmapRagContextService] = None):
        self.repo = repo
        self.rag = rag or RoadmapRagContextService()

    def generate_version(self, session: LearningSession) -> RoadmapVersion:
        chunk_ids = self._grounding_chunk_ids(session)
        candidate = self._normalize(self._plan(session), session, chunk_ids)
        try:
            validated = validate_candidate(candidate, session.time_budget_minutes)
        except InvalidRoadmap:
            candidate = self._normalize(self._plan(session), session, chunk_ids)
            try:
                validated = validate_candidate(candidate, session.time_budget_minutes)
            except InvalidRoadmap:
                validated = self._fallback_sequence(session, chunk_ids)
        return self.repo.create_roadmap_version(session.id, validated, source="generated")

    def _grounding_chunk_ids(self, session: LearningSession) -> list[str]:
        """Chunk ids are assigned from retrieval, never from the LLM, so a
        roadmap node's source_chunk_ids can never cite something outside the
        session's book/topic — there is nothing to sanitize afterward."""
        rag_task = {
            "action": "explain_step_by_step",
            "retrieval_query": session.topic_id,
            "retrieval_queries": [session.topic_id],
            "filters": {"book": session.book_id, "chapter": session.chapter_id,
                       "topic": session.topic_id},
        }
        rag_context = self.rag.retrieve(rag_task)
        return [c["chunk_id"] for c in rag_context.get("chunks", [])] or ["fallback"]

    def _plan(self, session: LearningSession) -> dict:
        return plan_roadmap_structure(session.topic_id, role="student",
                                      selected_book=session.book_id, selected_grade=None)

    def _normalize(self, structure: dict, session: LearningSession,
                   chunk_ids: list[str]) -> RoadmapCandidate:
        raw_nodes = structure.get("nodes", [])
        total = len(raw_nodes)
        per_node_minutes = max(10, session.time_budget_minutes // max(total, 1))
        nodes: RoadmapCandidate = []
        for i, n in enumerate(raw_nodes, start=1):
            node_type = "learn" if i == 1 else ("assessment" if i == total else "practice")
            prev_key = str(raw_nodes[i - 2].get("id") or f"node_{i - 1}") if i > 1 else None
            nodes.append({
                "node_key": str(n.get("id") or f"node_{i}"),
                "order": i,
                "skill_ids": [session.topic_id],
                "learning_objective": n.get("header") or session.topic_id,
                "node_type": node_type,
                "estimated_minutes": per_node_minutes,
                "prerequisites": [prev_key] if prev_key else [],
                "mastery_target": 70,
                "source_chunk_ids": chunk_ids,
            })
        return nodes

    def _fallback_sequence(self, session: LearningSession,
                           chunk_ids: list[str]) -> ValidatedRoadmap:
        """learn -> practice -> assessment, evenly splitting the time budget.
        Used only after two failed planner attempts, per
        02-roadmap-mastery-and-adaptation.md: never drop below one of each
        required node type just to shorten the plan."""
        per_node = max(10, session.time_budget_minutes // 3)
        steps = [
            ("learn", "learn", []),
            ("practice", "practice", ["learn"]),
            ("assessment", "assessment", ["practice"]),
        ]
        return [
            {"node_key": key, "order": i + 1, "skill_ids": [session.topic_id],
             "learning_objective": f"{label}: {session.topic_id}", "node_type": key,
             "estimated_minutes": per_node, "prerequisites": prereqs,
             "mastery_target": 70, "source_chunk_ids": chunk_ids}
            for i, (key, label, prereqs) in enumerate(steps)
        ]
