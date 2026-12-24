#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Orchestrate coverage-first planning, validation, and atomic persistence."""
from __future__ import annotations

import copy
import logging
import re
from typing import Literal

from ai.config.books import get_book_meta
from ai.rag.roadmap_planner import (
    plan_roadmap,
    plan_roadmap_stream,
    plan_roadmap_structure,
)
from ai.rag.subject_router import route as route_subject
from backend.app.errors import APIError
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.schemas.roadmap_coverage import CoverageManifest
from backend.app.services.roadmap_coverage_service import RoadmapCoverageService


_CHAR_TRANSLATION = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه"})
_TOKEN_RE = re.compile(r"[\w\u0600-\u06ff‌]+", re.UNICODE)
_TITLE_STOPWORDS = {"از", "به", "در", "را", "و", "یا", "یک", "برای", "مفهوم", "آموزش"}
_SAFE_TITLE_WORDS = {
    "چیست", "تعریف", "کاربرد", "کاربردهای", "آشنایی", "شناخت", "بررسی", "مرور", "مقدمه",
}
log = logging.getLogger("evidence_first_roadmap")


def _tokens(value: object) -> set[str]:
    normalized = str(value or "").translate(_CHAR_TRANSLATION).replace("\u200c", " ").casefold()
    tokens = {token.strip("؟،؛:!.()[]{}«»\"'") for token in _TOKEN_RE.findall(normalized)}
    return {token for token in tokens if len(token) > 1 and token not in _TITLE_STOPWORDS}


_DISPLAY_TITLE_MAX_CHARS = 60


def _clean_display_title(value: object, fallback: str) -> str:
    """Sanitize the model's freeform display_title: not grounding-validated (by
    design — see EVIDENCE_RULES/SYS prompt), but still capped to a sane length
    at a word boundary so a runaway completion can't hand the UI a paragraph.
    Falls back to `fallback` (the already-resolved header) when empty."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        return fallback
    if len(text) <= _DISPLAY_TITLE_MAX_CHARS:
        return text
    truncated = text[:_DISPLAY_TITLE_MAX_CHARS]
    boundary = truncated.rfind(" ")
    if boundary > 0:
        truncated = truncated[:boundary]
    return truncated.rstrip("؟،؛:!.") + "…"


class EvidenceFirstRoadmapService:
    def __init__(
        self,
        repository: RoadmapRepository,
        coverage_service: RoadmapCoverageService | None = None,
        structure_planner=plan_roadmap_structure,
        full_planner=plan_roadmap,
        stream_planner=plan_roadmap_stream,
    ):
        self.repository = repository
        self.coverage = coverage_service or RoadmapCoverageService()
        self.structure_planner = structure_planner
        self.full_planner = full_planner
        self.stream_planner = stream_planner

    @staticmethod
    def _resolve_subject(request) -> str:
        explicit = getattr(request, "subject", None) or (getattr(request, "metadata", {}) or {}).get("subject")
        if explicit:
            return str(explicit)
        selected_book = getattr(request, "selected_book", None)
        if selected_book:
            book = get_book_meta(book_id=selected_book, book=selected_book)
            if book.get("subject"):
                return str(book["subject"])
        routed = route_subject(
            getattr(request, "user_request", ""),
            user_selected_book=selected_book,
            user_selected_grade=getattr(request, "selected_grade", None),
        )
        if routed.get("status") == "ready" and routed.get("detected_subject"):
            return str(routed["detected_subject"])
        raise APIError(422, "TOPIC_NOT_COVERED_BY_TEXTBOOKS",
                       "درس مربوط به این موضوع مشخص نشد.")

    def _discover(self, request) -> CoverageManifest:
        primary_scope = getattr(request, "_primary_scope", None)
        if primary_scope:
            from ai.primary.scope import Scope
            from backend.app.services.primary.learning import PrimaryLearning
            learning = PrimaryLearning()
            manifest = learning.evidence(Scope(**primary_scope), request.user_request)
            log.info("primary_roadmap_coverage_discovered anchors=%d groups=%d",
                     len(manifest.anchors), len(manifest.evidence_groups))
            return manifest
        manifest = self.coverage.discover(
            user_request=request.user_request,
            subject=self._resolve_subject(request),
            selected_book_id=getattr(request, "selected_book", None),
            selected_grade=getattr(request, "selected_grade", None),
        )
        log.info(
            "roadmap_coverage_discovered subject=%s anchors=%d groups=%d",
            manifest.subject, len(manifest.anchors), len(manifest.evidence_groups),
        )
        return manifest

    @staticmethod
    def validate_structure(planned: dict, manifest: CoverageManifest) -> dict:
        groups = {group.id: group for group in manifest.evidence_groups}
        accepted = []
        seen_group_sets = set()
        for raw_node in planned.get("nodes", []):
            group_ids = list(dict.fromkeys(raw_node.get("evidence_group_ids") or []))
            if not group_ids or any(group_id not in groups for group_id in group_ids):
                continue
            duplicate_key = tuple(sorted(group_ids))
            if duplicate_key in seen_group_sets:
                continue
            seen_group_sets.add(duplicate_key)

            node = copy.deepcopy(raw_node)
            canonical_topics = list(dict.fromkeys(groups[group_id].canonical_topic for group_id in group_ids))
            canonical_title = " و ".join(canonical_topics)
            allowed_terms = set().union(*(_tokens(topic) for topic in canonical_topics))
            header_terms = _tokens(node.get("header"))
            unsupported_terms = header_terms - allowed_terms - _SAFE_TITLE_WORDS
            if not (header_terms & allowed_terms) or unsupported_terms:
                node["header"] = canonical_title
            # display_title is presentation-only: the model writes it freely
            # (no word-overlap check against canonical_topic), so a garbled
            # section_title never leaks into the UI as-is. Falls back to the
            # already-resolved header — never to the raw canonical_topic —
            # so the visible title is never worse than the grounded one.
            node["display_title"] = _clean_display_title(node.get("display_title"), node["header"])
            node["canonical_topic"] = canonical_title
            node["evidence_group_ids"] = group_ids
            node.pop("filters", None)
            if node.get("rag_task"):
                node["rag_task"]["filters"] = {"subject": manifest.subject}
            accepted.append(node)

        if not accepted:
            raise APIError(
                422,
                "ROADMAP_HAS_NO_SUPPORTED_NODES",
                "هیچ مرحله‌ای از خروجی برنامه‌ریز به شواهد کتابی متصل نبود.",
            )
        for order, node in enumerate(accepted, 1):
            node["order"] = order
            node.setdefault("id", f"node_{order}")

        log.info(
            "roadmap_nodes_validated accepted=%d rejected=%d",
            len(accepted), max(0, len(planned.get("nodes", [])) - len(accepted)),
        )

        validated = copy.deepcopy(planned)
        validated["nodes"] = accepted
        validated["detected_subject"] = manifest.subject
        validated["detected_book"] = None
        validated["detected_grade"] = None
        scope = validated.get("detected_scope") or {}
        scope["topic"] = manifest.requested_topic
        validated["detected_scope"] = scope
        return validated

    def create(self, request, mode: Literal["structure", "full"] = "structure",
               replacement=None):
        manifest = self._discover(request)
        planner = self.structure_planner if mode == "structure" else self.full_planner
        planned = planner(
            request.user_request,
            role=request.role,
            selected_book=request.selected_book,
            selected_grade=request.selected_grade,
            coverage_manifest=manifest.model_dump(mode="json"),
        )
        if planned.get("error"):
            raise ValueError(f"planner_failed: {planned['error']}")
        validated = self.validate_structure(planned, manifest)
        return self.repository.create_evidence_roadmap(
            req=request, structure=validated, manifest=manifest,
            replacement=replacement)

    def create_stream(self, request):
        """Hold raw node events until the final output is validated and saved."""
        manifest = self._discover(request)
        final = None
        for event in self.stream_planner(
            request.user_request,
            role=request.role,
            selected_book=request.selected_book,
            selected_grade=request.selected_grade,
            coverage_manifest=manifest.model_dump(mode="json"),
        ):
            event_type = event.get("event")
            if event_type == "header":
                yield event
            elif event_type == "error":
                yield event
                return
            elif event_type == "done":
                final = event.get("final") or {}

        if final is None:
            raise ValueError("planner_stream_finished_without_final_output")
        validated = self.validate_structure(final, manifest)
        roadmap = self.repository.create_evidence_roadmap(
            req=request, structure=validated, manifest=manifest)
        for node in validated["nodes"]:
            yield {"event": "node", "order": node["order"], "node": node}
        yield {
            "event": "done",
            "roadmap_id": roadmap.id,
            "total": len(validated["nodes"]),
            "final": validated,
        }
