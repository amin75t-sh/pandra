#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Immutable evidence contract produced before roadmap planning."""
from typing import Literal

from pydantic import BaseModel, ConfigDict


class SourceAnchor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    chunk_id: str
    content_hash: str
    text: str
    subject: str
    book_id: str
    book: str
    grade: str | None = None
    chapter: str | None = None
    section_title: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    chunk_type: str | None = None
    is_official: bool = True
    dense_score: float = 0.0
    lexical_score: float = 0.0


class EvidenceGroup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    canonical_topic: str
    book_id: str
    book: str
    grade: str | None = None
    chapter: str | None = None
    chunk_ids: list[str]
    coverage_score: float
    coverage_status: Literal["supported", "partial"]


class CoverageManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int = 1
    subject: str
    requested_topic: str
    retrieval_method: str = "lexical+dense(cosine)"
    anchors: list[SourceAnchor]
    evidence_groups: list[EvidenceGroup]
