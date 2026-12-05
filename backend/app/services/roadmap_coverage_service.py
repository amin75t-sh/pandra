#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Discover official textbook evidence before asking the roadmap planner."""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from typing import Callable

from ai.config import get_collection_for_subject
from ai.index.vector_store import COLLECTION, get_store
from ai.rag.clients import embed_texts
from backend.app.config import settings
from backend.app.errors import APIError
from backend.app.schemas.roadmap_coverage import (
    CoverageManifest,
    EvidenceGroup,
    SourceAnchor,
)


_CHAR_TRANSLATION = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه"})
_REQUEST_WORDS = {
    "از", "به", "برای", "با", "در", "را", "رو", "و", "یا", "یک", "یه",
    "پایه", "کامل", "خیلی", "خوب", "ساده", "مرحله", "مرحله‌ای", "جامع",
    "توضیح", "توضیحات", "بده", "بگو", "بگویم", "بدهید", "یاد", "یادگیری",
    "درس", "آموزش", "درسنامه", "درسنامه‌ها", "نقشه", "راه", "رودمپ", "roadmap", "چیست", "چیه",
    "مفهوم", "مفاهیم", "جزئیات", "قاعده", "قانون", "خواص", "ساختار",
}
_TOKEN_RE = re.compile(r"[\w\u0600-\u06ff‌]+", re.UNICODE)


def _normalize(value: object) -> str:
    text = str(value or "").translate(_CHAR_TRANSLATION).replace("\u200c", " ")
    return " ".join(text.casefold().split())


def _topic_terms(user_request: str) -> list[str]:
    terms = []
    for token in _TOKEN_RE.findall(_normalize(user_request)):
        token = token.strip("_-")
        if len(token) > 1 and token not in _REQUEST_WORDS and not token.isdigit():
            terms.append(token)
    return list(dict.fromkeys(terms))


def _stable_hash(parts: list[object]) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class RoadmapCoverageService:
    def __init__(self, store=None, embedder: Callable = embed_texts):
        self._store = store
        self._embedder = embedder

    def _store_for(self, subject: str):
        if self._store is not None:
            return self._store
        collection = get_collection_for_subject(subject) or COLLECTION
        return get_store(collection)

    @staticmethod
    def _is_in_scope(payload: dict, subject: str, selected_book_id: str | None,
                     selected_grade: str | None) -> bool:
        # if payload.get("is_official") is not True:
        #     return False
        if _normalize(payload.get("subject")) != _normalize(subject):
            return False
        book_id = payload.get("canonical_book_id") or payload.get("book_id")
        if selected_book_id and selected_book_id not in {book_id, payload.get("book")}:
            return False
        if selected_grade and str(payload.get("grade") or "") != str(selected_grade):
            return False
        return True

    @staticmethod
    def _lexical_score(payload: dict, terms: list[str]) -> float:
        haystack = _normalize(" ".join([
            str(payload.get("section_title") or ""),
            str(payload.get("normalized_text") or payload.get("text") or ""),
        ]))
        if not haystack or not terms:
            return 0.0
        return sum(1 for term in terms if term in haystack) / len(terms)

    def discover(self, user_request: str, subject: str,
                 selected_book_id: str | None = None,
                 selected_grade: str | None = None) -> CoverageManifest:
        terms = _topic_terms(user_request)
        if not terms:
            raise APIError(422, "TOPIC_NOT_COVERED_BY_TEXTBOOKS",
                           "موضوع قابل جست‌وجویی در درخواست پیدا نشد.")
        requested_topic = " ".join(terms)
        official_subject_where = {
            "$and": [{"subject": subject}, {"is_official": True}],
        }
        store = self._store_for(subject)

        scanned = store.get_payloads(ids=None, where=official_subject_where)
        vectors = self._embedder([requested_topic])
        dense_rows = store.query(
            vectors[0],
            k=settings.ROADMAP_COVERAGE_DENSE_TOP_K,
            where=official_subject_where,
        ) if vectors else []

        candidates: dict[str, dict] = {}
        dense_scores: dict[str, float] = {}
        for payload in scanned:
            if self._is_in_scope(payload, subject, selected_book_id, selected_grade):
                candidates[str(payload.get("id"))] = payload
        for row in dense_rows:
            payload = row.get("payload") or {}
            if not self._is_in_scope(payload, subject, selected_book_id, selected_grade):
                continue
            chunk_id = str(payload.get("id") or "")
            if not chunk_id:
                continue
            candidates.setdefault(chunk_id, payload)
            dense_scores[chunk_id] = max(dense_scores.get(chunk_id, 0.0),
                                         float(row.get("score", 0.0)))

        grouped: dict[tuple[str, str, str], list[tuple[dict, float, float]]] = defaultdict(list)
        for chunk_id, payload in candidates.items():
            lexical = self._lexical_score(payload, terms)
            dense = dense_scores.get(chunk_id, 0.0)
            if (lexical < settings.ROADMAP_COVERAGE_LEXICAL_MIN_SCORE
                    and dense < settings.ROADMAP_COVERAGE_DENSE_MIN_SCORE):
                continue
            book_id = str(payload.get("canonical_book_id") or payload.get("book_id") or "")
            key = (
                book_id,
                str(payload.get("chapter") or ""),
                str(payload.get("section_title") or ""),
            )
            grouped[key].append((payload, lexical, dense))

        supported_groups = []
        for key, rows in grouped.items():
            best_lexical = max(row[1] for row in rows)
            if best_lexical < settings.ROADMAP_COVERAGE_LEXICAL_MIN_SCORE:
                continue
            supported_groups.append((key, rows, best_lexical))

        if not supported_groups:
            raise APIError(
                422,
                "TOPIC_NOT_COVERED_BY_TEXTBOOKS",
                "برای این موضوع محتوای کافی در کتاب‌های درسی رسمی پیدا نشد.",
                {"subject": subject, "topic": requested_topic},
            )

        anchors: list[SourceAnchor] = []
        evidence_groups: list[EvidenceGroup] = []
        for key, rows, best_lexical in sorted(supported_groups, key=lambda item: item[0]):
            rows = sorted(rows, key=lambda row: str(row[0].get("id") or ""))
            group_chunk_ids = []
            for payload, lexical, dense in rows:
                if lexical <= 0 and dense < settings.ROADMAP_COVERAGE_DENSE_MIN_SCORE:
                    continue
                chunk_id = str(payload.get("id"))
                text = str(payload.get("normalized_text") or payload.get("text") or "")
                book_id = str(payload.get("canonical_book_id") or payload.get("book_id") or "")
                content_hash = str(payload.get("content_hash") or _stable_hash([
                    text,
                    payload.get("subject"),
                    book_id,
                    payload.get("chapter"),
                    payload.get("section_title"),
                    payload.get("page_start"),
                    payload.get("page_end"),
                ]))
                anchors.append(SourceAnchor(
                    chunk_id=chunk_id,
                    content_hash=content_hash,
                    text=text,
                    subject=str(payload.get("subject") or ""),
                    book_id=book_id,
                    book=str(payload.get("book") or ""),
                    grade=str(payload.get("grade")) if payload.get("grade") is not None else None,
                    chapter=str(payload.get("chapter")) if payload.get("chapter") is not None else None,
                    section_title=payload.get("section_title"),
                    page_start=payload.get("page_start"),
                    page_end=payload.get("page_end"),
                    chunk_type=payload.get("type"),
                    is_official=True,
                    dense_score=round(dense, 6),
                    lexical_score=round(lexical, 6),
                ))
                group_chunk_ids.append(chunk_id)

            first = rows[0][0]
            group_id = "evg_" + _stable_hash([*key, sorted(group_chunk_ids)])[:20]
            canonical_topic = str(first.get("section_title") or "").strip() or requested_topic
            evidence_groups.append(EvidenceGroup(
                id=group_id,
                canonical_topic=canonical_topic,
                book_id=key[0],
                book=str(first.get("book") or ""),
                grade=str(first.get("grade")) if first.get("grade") is not None else None,
                chapter=str(first.get("chapter")) if first.get("chapter") is not None else None,
                chunk_ids=group_chunk_ids,
                coverage_score=round(max(best_lexical, max(row[2] for row in rows)), 6),
                coverage_status="supported" if best_lexical >= 0.5 else "partial",
            ))

        anchors = sorted(anchors, key=lambda anchor: anchor.chunk_id)
        if len(anchors) > settings.ROADMAP_COVERAGE_MAX_ANCHORS:
            allowed = {anchor.chunk_id for anchor in anchors[:settings.ROADMAP_COVERAGE_MAX_ANCHORS]}
            anchors = anchors[:settings.ROADMAP_COVERAGE_MAX_ANCHORS]
            evidence_groups = [
                group.model_copy(update={
                    "chunk_ids": [chunk_id for chunk_id in group.chunk_ids if chunk_id in allowed],
                })
                for group in evidence_groups
                if any(chunk_id in allowed for chunk_id in group.chunk_ids)
            ]

        return CoverageManifest(
            subject=subject,
            requested_topic=requested_topic,
            anchors=anchors,
            evidence_groups=sorted(evidence_groups, key=lambda group: group.id),
        )
