#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build lesson context from immutable roadmap node anchors."""
from __future__ import annotations

import logging

from backend.app.errors import APIError
from backend.app.schemas.roadmap_coverage import CoverageManifest, SourceAnchor
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService


log = logging.getLogger("anchored_lesson_context")


def _anchor_to_chunk(anchor: SourceAnchor) -> dict:
    return {
        "chunk_id": anchor.chunk_id,
        "book": anchor.book,
        "grade": anchor.grade,
        "subject": anchor.subject,
        "chapter": anchor.chapter,
        "lesson": None,
        "section_title": anchor.section_title,
        "page_start": anchor.page_start,
        "page_end": anchor.page_end,
        "type": anchor.chunk_type,
        "canonical_book_id": anchor.book_id,
        "is_official": anchor.is_official,
        "score": round(max(anchor.lexical_score, anchor.dense_score), 4),
        "score_provenance": {
            "lexical": anchor.lexical_score,
            "dense_cosine": anchor.dense_score,
        },
        "text": anchor.text,
        "anchored": True,
    }


class AnchoredLessonContextService:
    def __init__(self, repository, secondary_rag=None):
        self.repository = repository
        self.secondary_rag = secondary_rag or RoadmapRagContextService()

    @staticmethod
    def _secondary_in_scope(chunk: dict, scope: dict) -> bool:
        if chunk.get("is_official") is not True:
            return False
        subject = scope.get("subject")
        if subject and chunk.get("subject") != subject:
            return False
        book_ids = set(scope.get("book_ids") or [])
        books = set(scope.get("books") or [])
        if book_ids or books:
            candidate_id = chunk.get("canonical_book_id") or chunk.get("book_id")
            if candidate_id not in book_ids and chunk.get("book") not in books:
                return False
        return True

    def build(self, roadmap_id: str, node, top_k=None) -> dict:
        snapshot = self.repository.get_coverage_snapshot(roadmap_id)
        if snapshot is None:
            raise APIError(409, "ROADMAP_SOURCE_UNAVAILABLE",
                           "نمایهٔ شواهد این درسنامه در دسترس نیست.")
        manifest = CoverageManifest.model_validate(snapshot.manifest_json)
        anchor_by_id = {anchor.chunk_id: anchor for anchor in manifest.anchors}
        try:
            anchors = [anchor_by_id[chunk_id] for chunk_id in node.source_chunk_ids]
        except KeyError as exc:
            raise APIError(
                409, "ROADMAP_SOURCE_UNAVAILABLE",
                "یکی از منابع ذخیره‌شدهٔ این مرحله دیگر در snapshot موجود نیست.",
                {"chunk_id": str(exc.args[0])},
            ) from exc
        if not anchors:
            raise APIError(409, "ROADMAP_SOURCE_UNAVAILABLE",
                           "این مرحله منبع کتابی ذخیره‌شده ندارد.")

        chunks = [_anchor_to_chunk(anchor) for anchor in anchors]
        seen = {chunk["chunk_id"] for chunk in chunks}
        is_primary = False
        getter = getattr(self.repository, "get_roadmap", None)
        if callable(getter):
            try:
                roadmap = getter(roadmap_id)
                is_primary = bool(getattr(roadmap, "primary_scope", None))
            except Exception:  # noqa: BLE001
                is_primary = False
        if is_primary:
            # primary roadmaps never use the general/V1 secondary retrieval
            secondary_context = {"chunks": []}
        else:
            try:
                secondary_context = self.secondary_rag.retrieve(
                    node.rag_task or {},
                    content_types=node.content_types_to_retrieve,
                    top_k=top_k,
                )
            except Exception as exc:  # optional enrichment must not discard valid anchors
                log.warning("secondary lesson retrieval skipped: %s: %s",
                            type(exc).__name__, exc)
                secondary_context = {"chunks": []}
        for chunk in secondary_context.get("chunks", []):
            chunk_id = chunk.get("chunk_id")
            if not chunk_id or chunk_id in seen:
                continue
            if not self._secondary_in_scope(chunk, node.source_scope or {}):
                continue
            appended = dict(chunk)
            appended["anchored"] = False
            appended.setdefault("score_provenance", {"dense_cosine": chunk.get("score")})
            chunks.append(appended)
            seen.add(chunk_id)

        return {
            "retrieval_status": (
                "partial" if getattr(node, "coverage_status", None) == "partial"
                else "sufficient"
            ),
            "retrieval_method": manifest.retrieval_method + "+anchored",
            "queries_used": (node.rag_task or {}).get("retrieval_queries", []),
            "filters_used": node.source_scope or {"subject": manifest.subject},
            "coverage_version": node.coverage_version,
            "anchor_chunk_ids": list(node.source_chunk_ids),
            "chunks": chunks,
        }
