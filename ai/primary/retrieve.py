#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Scoped hierarchical retrieval for Primary V2.

Order: validate education scope -> exact structural lookup (page/section/
exercise) -> hybrid Dense + BM25 with the SAME filter, RRF(k=60), scope
re-validation of every hit, parent + figure context within 10000 chars. No
fallback to V1 or to another grade/book/release is ever performed.
"""
from dataclasses import dataclass, field
import logging
import os
import re
from typing import Dict, List, Optional, Tuple

from ai.primary.outline import (
    chapter_id_for_number, lesson_id_for_number, outline_for_book, outline_rows)
from ai.primary.query import (
    QueryIntent, SUBJECT_KEYWORDS, _CHAPTER_RE, _LESSON_RE, fold_text, parse_query)
from ai.primary.scope import Scope, validate_scope
from ai.rag.lexical import BM25Index
from ai.rag.where import matches as where_matches

log = logging.getLogger("ai.primary.retrieve")

RRF_K = 60
N_PER_CHANNEL = 20
TOP_K = 5
CONTEXT_BUDGET = 10000
PROMPT_SOURCE_BUDGET = CONTEXT_BUDGET + 1000
# Chroma cosine distance above which a dense candidate is treated as noise.
# Calibrated on BGE-M3 over the primary corpus: relevant hits sit ~0.35-0.56,
# clearly off-topic strings ~0.56-0.66; 0.78 only drops extreme outliers.
DENSE_MAX_DISTANCE = float(os.environ.get("PRIMARY_DENSE_MAX_DISTANCE", "0.78"))


@dataclass
class SearchHit:
    unit_id: str
    score: float
    kind: str
    section: Optional[str]
    exercise_no: Optional[str]
    part: Optional[str]
    printed_page: Optional[int]
    pdf_page: int
    parent_id: Optional[str]
    raw_text: str
    search_text: str
    figure_ids: List[str]
    requires_visual: bool
    sequence: int
    dense_rank: Optional[int] = None
    lexical_rank: Optional[int] = None

    def to_dict(self) -> Dict:
        return dict(vars(self))


@dataclass
class SearchResult:
    action: str                       # "answer" | "clarify" | "insufficient"
    hits: List[SearchHit] = field(default_factory=list)
    context: List[Dict] = field(default_factory=list)
    reason: Optional[str] = None
    query: str = ""
    scope: Optional[Scope] = None

    def to_dict(self) -> Dict:
        return {
            "action": self.action,
            "hits": [h.to_dict() for h in self.hits],
            "context": self.context,
            "reason": self.reason,
            "query": self.query,
            "scope": self.scope.to_dict() if self.scope else None,
        }


def embed_query(text: str) -> List[float]:
    """Default query embedder; tests inject/replace this function."""
    from ai.rag.clients import embed_texts
    vectors = embed_texts([text])
    if not vectors or not isinstance(vectors[0], list):
        raise ValueError("embedder returned no vector")
    return [float(v) for v in vectors[0]]


def _hit_from_unit(unit, score: float, dense_rank=None, lexical_rank=None) -> SearchHit:
    return SearchHit(
        unit_id=unit.unit_id, score=round(float(score), 6), kind=unit.kind,
        section=unit.section, exercise_no=unit.exercise_no, part=unit.part,
        printed_page=unit.printed_page, pdf_page=unit.pdf_page,
        parent_id=unit.parent_id, raw_text=unit.raw_text,
        search_text=unit.search_text, figure_ids=list(unit.figure_ids or []),
        requires_visual=bool(unit.requires_visual), sequence=int(unit.sequence or 0),
        dense_rank=dense_rank, lexical_rank=lexical_rank,
    )


def _scope_where(scope: Scope, extra_clauses: Optional[List[Dict]] = None) -> Dict:
    clauses = [
        {"grade": scope.grade},
        {"subject_id": scope.subject_id},
        {"release_id": scope.release_id},
    ]
    if scope.book_id:
        clauses.append({"book_id": scope.book_id})
    if extra_clauses:
        clauses.extend(extra_clauses)
    # Chroma requires exactly ONE top-level operator in `where`.
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


def _in_scope(unit, scope: Scope) -> bool:
    return (
        unit is not None
        and unit.kind != "section"
        and str(unit.grade) == scope.grade
        and unit.subject_id == scope.subject_id
        and (scope.book_id is None or unit.book_id == scope.book_id)
    )


def _scope_children(release, scope: Scope) -> List:
    return [u for u in release.units(book_id=scope.book_id, subject_id=scope.subject_id)
            if _in_scope(u, scope)]


# BM25 index cache: key includes release + grade + book + subject + collection
_BM25_CACHE: Dict[Tuple[str, str, str, str], BM25Index] = {}


def _bm25_for(release, scope: Scope) -> BM25Index:
    key = (release.release_id, scope.grade, scope.book_id or "", scope.subject_id)
    cached = _BM25_CACHE.get(key)
    if cached is not None:
        return cached
    payloads = []
    for unit in _scope_children(release, scope):
        payloads.append({
            "unit_id": unit.unit_id,
            "book_id": unit.book_id,
            "grade": str(unit.grade),
            "subject_id": unit.subject_id,
            "release_id": scope.release_id,
            "chapter_id": unit.chapter_id or "",
            "lesson_id": unit.lesson_id or "",
            "normalized_text": unit.search_text or unit.raw_text or "",
        })
    index = BM25Index(payloads)
    _BM25_CACHE[key] = index
    return index


def _unit_on_page(unit, page: int, page_kind: str) -> bool:
    if not unit.spans and page_kind == "printed" and unit.printed_page == page:
        return True
    if not unit.spans and page_kind == "pdf" and unit.pdf_page == page:
        return True
    for span in unit.spans or []:
        if page_kind == "pdf" and span.get("pdf_page") == page:
            return True
        if page_kind == "printed" and span.get("printed_page") == page:
            return True
    return False


def _section_matches(unit, wanted: Optional[str]) -> bool:
    if wanted is None:
        return True
    return fold_text(unit.section or "") == fold_text(wanted)


def _valid_figure(figure, scope: Scope, unit, release=None) -> bool:
    if not isinstance(figure, dict):
        return False
    if figure.get("review_status") == "needs_review":
        return False
    bbox = figure.get("bbox")
    if not isinstance(bbox, list) or len(bbox) != 4:
        return False
    try:
        if not all(0.0 <= float(v) <= 1.0 for v in bbox):
            return False
    except (TypeError, ValueError):
        return False
    if figure.get("book_id") and str(figure.get("book_id")) != str(unit.book_id):
        return False
    unit_pages = {
        int(s.get("pdf_page"))
        for s in (getattr(unit, "spans", None) or [])
        if s.get("pdf_page") is not None
    }
    if not unit_pages and getattr(unit, "pdf_page", None) is not None:
        unit_pages.add(int(unit.pdf_page))
    cross_ok = bool(figure.get("cross_page_ref") and figure.get("cross_page_evidence"))
    if figure.get("pdf_page") is not None and not cross_ok:
        if int(figure.get("pdf_page")) not in unit_pages:
            return False
    if release is not None and hasattr(release, "figure_file"):
        fid = figure.get("figure_id")
        if release.figure_file(fid) is None:
            return False
    return True


def _build_context(release, scope: Scope, hits: List[SearchHit],
                   budget: int = CONTEXT_BUDGET):
    """Bundle-based context assembly (rank order, atomic hit bundles).

    Each hit's required context — child + same-scope parent + sibling parts of
    the same exercise + valid figures — is costed and committed as one bundle.
    A later bundle that does not fit is skipped without invalidating the
    answer; a returned answer only fails on budget when the best-ranked hit's
    own bundle cannot fit. Missing required visuals of the best-ranked hit are
    reported so the caller asks for a photo instead of answering ungrounded.
    Returns ``(contexts, kept_hits, truncated, missing_visual_unit_ids)``.
    """
    contexts: List[Dict] = []
    kept_hits: List[SearchHit] = []
    used = 0
    truncated = False
    missing_visual_units: List[str] = []
    seen_units = set()
    seen_parents = set()
    seen_figures = set()

    def _unit_plan(unit):
        items = []
        cost = 0
        if unit.unit_id not in seen_units:
            items.append((unit, "child"))
            cost += len(unit.raw_text or "")
        parent_id = unit.parent_id
        if parent_id and parent_id not in seen_parents:
            parent = release.unit(parent_id)
            # Same book/grade/subject is enough: a section parent that spans a
            # lesson boundary is still the right container, not a reason to
            # refuse the whole answer.
            if (parent is not None and str(parent.grade) == scope.grade
                    and parent.book_id == unit.book_id
                    and parent.subject_id == scope.subject_id
                    and parent.unit_id not in seen_units):
                items.append((parent, "parent"))
                cost += len(parent.raw_text or "")
        if parent_id and unit.exercise_no:
            try:
                siblings = [u for u in release.units(book_id=unit.book_id,
                                                     subject_id=scope.subject_id)
                            if u.parent_id == parent_id and u.unit_id != unit.unit_id
                            and str(u.grade) == scope.grade
                            and str(u.exercise_no or "") == str(unit.exercise_no)
                            and u.kind != "section"]
            except Exception:  # noqa: BLE001
                siblings = []
            planned = {it[0].unit_id for it in items}
            for sibling in sorted(siblings, key=lambda u: (int(u.sequence or 0), u.unit_id)):
                if sibling.unit_id in seen_units or sibling.unit_id in planned:
                    continue
                items.append((sibling, "part"))
                planned.add(sibling.unit_id)
                cost += len(sibling.raw_text or "")
        return items, cost

    def _figure_plan(unit):
        rows = []
        planned = set()
        for fig_id in unit.figure_ids or []:
            if not fig_id or fig_id in seen_figures or fig_id in planned:
                continue
            figure = release.figure(fig_id)
            if not _valid_figure(figure, scope, unit, release=release):
                continue
            fig_path = (release.figure_file(fig_id)
                        if hasattr(release, "figure_file") else None)
            desc = str(figure.get("description") or "")
            # An image-only figure still occupies prompt tokens.
            cost = len(desc) if desc else (100 if fig_path else 0)
            rows.append((fig_id, figure, desc, fig_path, cost))
            planned.add(fig_id)
        return rows

    def _commit_unit(unit, role):
        nonlocal used
        raw = unit.raw_text or ""
        contexts.append({
            "role": role, "unit_id": unit.unit_id,
            "parent_id": unit.parent_id, "kind": unit.kind,
            "book_id": unit.book_id, "grade": str(unit.grade),
            "subject_id": unit.subject_id, "section": unit.section,
            "exercise_no": unit.exercise_no, "part": unit.part,
            "pdf_page": unit.pdf_page, "printed_page": unit.printed_page,
            "spans": unit.spans, "figure_ids": list(unit.figure_ids or []),
            "requires_visual": bool(unit.requires_visual), "raw_text": raw,
        })
        seen_units.add(unit.unit_id)
        if role == "parent":
            seen_parents.add(unit.unit_id)
        used += len(raw)

    def _commit_figure(fig_id, figure, desc, fig_path, cost):
        nonlocal used
        contexts.append({
            "role": "figure", "figure_id": fig_id,
            "book_id": figure.get("book_id"), "pdf_page": figure.get("pdf_page"),
            "printed_page": figure.get("printed_page"), "bbox": figure.get("bbox"),
            "description": desc,
            "image_path": str(fig_path) if fig_path else None,
            "unit_ids": list(figure.get("unit_ids") or []),
            "review_status": figure.get("review_status") or "auto",
        })
        seen_figures.add(fig_id)
        used += cost

    for hit in hits:
        unit = release.unit(hit.unit_id)
        if unit is None:
            continue
        fig_rows = _figure_plan(unit)
        has_visual = bool(fig_rows) or any(
            fid in seen_figures for fid in (unit.figure_ids or []))
        missing_req_visual = bool(unit.requires_visual) and not has_visual
        if missing_req_visual and kept_hits:
            # A lower-ranked hit without its required picture is skipped, not
            # allowed to poison the whole turn.
            continue
        unit_items, unit_cost = _unit_plan(unit)
        bundle_cost = unit_cost + sum(row[4] for row in fig_rows)
        if used + bundle_cost > budget:
            if not kept_hits:
                return [], [], True, missing_visual_units
            continue
        for item, role in unit_items:
            _commit_unit(item, role)
        for fig_id, figure, desc, fig_path, cost in fig_rows:
            _commit_figure(fig_id, figure, desc, fig_path, cost)
        kept_hits.append(hit)
        if missing_req_visual:
            # Best-ranked hit lacks a required picture: keep its context/hit so
            # the caller can turn this into the photo-upload prompt.
            missing_visual_units.append(unit.unit_id)
    return contexts, kept_hits, truncated, missing_visual_units


def _clarify(scope, query, reason) -> SearchResult:
    return SearchResult(action="clarify", hits=[], context=[], reason=reason,
                        query=query, scope=scope)


def _insufficient(scope, query, reason) -> SearchResult:
    return SearchResult(action="insufficient", hits=[], context=[], reason=reason,
                        query=query, scope=scope)


_BROAD_QUERY_STOPWORDS = frozenset({
    "چیه", "چیست", "چی", "درباره", "راجب", "راجع", "من", "از", "امتحان",
    "دارم", "بهم", "به", "برام", "درسش", "درس", "فصل", "بده", "توضیح",
    "بگو", "یاد", "کامل", "خلاصه", "موضوع", "محتوا", "محتوای", "میگه",
    "می", "گوید", "است", "هست", "رو", "را", "این", "کتاب", "توی", "در",
    "و", "چه", "ی", "های", "ها", "بخش", "آن",
})
_PUNCT_STRIP_RE = re.compile(r"[^\w\u0600-\u06FF]+", re.UNICODE)


def _is_broad_structure_query(intent: QueryIntent) -> bool:
    """True when a query only asks to introduce or teach a whole chapter/lesson."""
    if intent.chapter_no is None and intent.lesson_no is None:
        return False
    text = intent.normalized.replace("\u200c", " ")
    text = _CHAPTER_RE.sub(" ", text)
    text = _LESSON_RE.sub(" ", text)
    for keyword in sorted(SUBJECT_KEYWORDS, key=len, reverse=True):
        text = text.replace(keyword.replace("\u200c", " "), " ")
    tokens = [t for t in _PUNCT_STRIP_RE.split(text) if t]
    meaningful = [t for t in tokens if t not in _BROAD_QUERY_STOPWORDS]
    return not meaningful


def _hit_from_outline(row: Dict, score: float = 1.0) -> SearchHit:
    return SearchHit(
        unit_id=row["unit_id"], score=round(float(score), 6), kind="outline",
        section=row.get("section"), exercise_no=None, part=None,
        printed_page=row.get("printed_page"), pdf_page=int(row.get("pdf_page") or 0),
        parent_id=None, raw_text=row.get("raw_text") or "",
        search_text=row.get("raw_text") or "", figure_ids=[],
        requires_visual=False, sequence=0,
    )


def search(release, scope: Scope, query: str, *, query_embedder=None) -> SearchResult:
    """Scoped exact-first hybrid retrieval. Returns action/hits/context/reason."""
    raw_query = str(query or "")
    errors = validate_scope(scope, release)
    if errors:
        return _insufficient(scope, raw_query, ";".join(errors))
    intent: QueryIntent = parse_query(raw_query)

    if intent.grade_mentioned and intent.grade_mentioned != scope.grade:
        return _clarify(scope, raw_query, "grade_mismatch")
    if intent.subject_mentioned and intent.subject_mentioned != scope.subject_id:
        return _clarify(scope, raw_query, "subject_mismatch")

    children = _scope_children(release, scope)

    # ---- exact structural path -------------------------------------------
    if intent.is_exact:
        matches = children
        if intent.page is not None:
            matches = [u for u in matches
                       if _unit_on_page(u, intent.page, intent.page_kind)]
        if intent.section is not None:
            matches = [u for u in matches if _section_matches(u, intent.section)]
        if intent.exercise_no is not None:
            matches = [u for u in matches
                       if str(u.exercise_no) == str(intent.exercise_no)]
        if not matches:
            return _insufficient(scope, raw_query, "exact_not_found")
        if intent.exercise_no is not None and len(matches) > 1:
            sections = {fold_text(u.section or "") for u in matches}
            if intent.section is None or len(sections) > 1 or intent.page is None:
                return _clarify(scope, raw_query, "ambiguous_exercise")
        matches.sort(key=lambda u: (int(u.sequence or 0), u.unit_id))
        matched = matches[:TOP_K]
        hits = [_hit_from_unit(u, 1.0) for u in matched]
        context, kept_hits, truncated, missing_visual = _build_context(release, scope, hits)
        if len(matches) > 1 and intent.exercise_no is None and intent.page is not None:
            reason = "exact_page"
        else:
            reason = "exact_match"
        if missing_visual:
            return SearchResult(action="insufficient", hits=kept_hits, context=context,
                                reason=f"{reason};missing_required_figure",
                                query=raw_query, scope=scope)
        if not context:
            return _insufficient(scope, raw_query, "context_budget_exceeded")
        if truncated:
            reason = f"{reason};context_truncated"
        return SearchResult(action="answer", hits=kept_hits, context=context,
                            reason=reason, query=raw_query, scope=scope)

    # ---- book outline path -----------------------------------------------
    if intent.is_outline:
        book_outline = outline_for_book(release, scope.book_id)
        if intent.chapter_no is not None or intent.lesson_no is not None:
            rows = outline_rows(
                book_outline, scope,
                chapter_no=intent.chapter_no if intent.lesson_no is None else None,
                lesson_no=intent.lesson_no)
            if not rows:
                rows = outline_rows(book_outline, scope)
        else:
            rows = outline_rows(book_outline, scope)
        if rows:
            hits = [_hit_from_outline(row, 1.0) for row in rows]
            return SearchResult(action="answer", hits=hits, context=rows,
                                reason="outline", query=raw_query, scope=scope)

    # ---- topical hybrid path ---------------------------------------------
    if not intent.normalized:
        return _insufficient(scope, raw_query, "empty_query")

    # Chapter/lesson mention: first search INSIDE that chapter/lesson (dense +
    # lexical with the same extra where clauses); if nothing is found there,
    # fall back to the whole book.
    chapter_filter = None
    lesson_filter = None
    book_outline = (outline_for_book(release, scope.book_id)
                    if (intent.chapter_no is not None or intent.lesson_no is not None)
                    else {})
    if intent.chapter_no is not None:
        candidates = [chapter_id_for_number(book_outline, intent.chapter_no),
                      f"ch{intent.chapter_no}", str(intent.chapter_no)]
        for candidate in candidates:
            if candidate and any(str(u.chapter_id) == candidate for u in children):
                chapter_filter = candidate
                break
    if intent.lesson_no is not None:
        candidates = [lesson_id_for_number(book_outline, intent.lesson_no),
                      f"ls{intent.lesson_no}", str(intent.lesson_no)]
        for candidate in candidates:
            if candidate and any(str(u.lesson_id) == candidate for u in children):
                lesson_filter = candidate
                break
    scoped_units: List = []
    if chapter_filter or lesson_filter:
        scoped_units = [
            u for u in children
            if (not chapter_filter or str(u.chapter_id) == chapter_filter)
            and (not lesson_filter or str(u.lesson_id) == lesson_filter)
        ]
        scoped_units.sort(key=lambda u: (int(u.sequence or 0), u.unit_id))

    filter_clauses: List[Dict] = []
    if chapter_filter:
        filter_clauses.append({"chapter_id": chapter_filter})
    if lesson_filter:
        filter_clauses.append({"lesson_id": lesson_filter})
    where_candidates: List[Dict] = []
    if filter_clauses:
        where_candidates.append(_scope_where(scope, filter_clauses))
    where_candidates.append(_scope_where(scope))

    dense_error = None
    vector = None
    try:
        vector = (query_embedder or embed_query)(intent.normalized)
        dim = getattr(release, "embedding_dimension", 0) or 0
        if dim and len(vector) != dim:
            raise ValueError(f"query vector dimension {len(vector)} != {dim}")
    except Exception as exc:  # noqa: BLE001 -- lexical can still serve
        dense_error = f"{type(exc).__name__}: {exc}"
        log.warning("primary dense search failed: %s: %s",
                    type(exc).__name__, exc)
        vector = None

    rrf: Dict[str, float] = {}
    ranks: Dict[str, Tuple[Optional[int], Optional[int]]] = {}
    payloads: Dict[str, Dict] = {}
    used_where = where_candidates[-1]
    for where in where_candidates:
        dense_results: List[Dict] = []
        if vector is not None:
            try:
                dense_results = release.dense_search(
                    scope.subject_id, vector, k=N_PER_CHANNEL, where=where) or []
                dense_error = None
            except Exception as exc:  # noqa: BLE001 -- lexical can still serve
                dense_error = f"{type(exc).__name__}: {exc}"
                log.warning("primary dense search failed: %s: %s",
                            type(exc).__name__, exc)
                dense_results = []
        dense_results = [
            item for item in (dense_results or [])
            if not (isinstance(item.get("distance"), (int, float))
                    and float(item["distance"]) > DENSE_MAX_DISTANCE)
        ]
        lexical_results: List[Dict] = []
        try:
            index = _bm25_for(release, scope)
            lexical_results = index.search(intent.normalized, k=N_PER_CHANNEL,
                                           where=where) or []
        except Exception:  # noqa: BLE001
            lexical_results = []

        rrf, ranks, payloads = {}, {}, {}
        for rank, item in enumerate(dense_results[:N_PER_CHANNEL], start=1):
            payload = item.get("payload") or {}
            uid = payload.get("unit_id")
            if not uid:
                continue
            if not where_matches(payload, where):
                continue  # zero out-out-of-scope candidates from dense
            rrf[uid] = rrf.get(uid, 0.0) + 1.0 / (RRF_K + rank)
            dr, lr = ranks.get(uid, (None, None))
            ranks[uid] = (dr if dr is not None else rank, lr)
            payloads.setdefault(uid, payload)
        for rank, item in enumerate(lexical_results[:N_PER_CHANNEL], start=1):
            payload = item.get("payload") or {}
            uid = payload.get("unit_id")
            if not uid:
                continue
            if not where_matches(payload, where):
                continue  # same filter as dense
            rrf[uid] = rrf.get(uid, 0.0) + 1.0 / (RRF_K + rank)
            dr, lr = ranks.get(uid, (None, None))
            ranks[uid] = (dr, lr if lr is not None else rank)
            payloads.setdefault(uid, payload)
        if rrf:
            used_where = where
            break
        if filter_clauses and scoped_units:
            # Stay inside the requested chapter/lesson instead of leaking hits
            # from other chapters.
            used_where = where
            break

    fallback_to_scoped = False
    if not rrf:
        if scoped_units:
            hits = [_hit_from_unit(u, 1.0) for u in scoped_units[:TOP_K]]
            fallback_to_scoped = True
        else:
            reason = "no_hits"
            if dense_error:
                reason = "no_hits;dense_unavailable"
            return _insufficient(scope, raw_query, reason)
    else:
        ranked = sorted(rrf.items(), key=lambda kv: (-kv[1], kv[0]))
        applied_filter = bool(filter_clauses) and used_where == where_candidates[0]
        hits = []
        for uid, score in ranked:
            if len(hits) >= TOP_K:
                break
            unit = release.unit(uid)
            if unit is None or not _in_scope(unit, scope):
                continue  # re-validate every source after fusion
            if applied_filter and chapter_filter and str(unit.chapter_id) != chapter_filter:
                continue
            if applied_filter and lesson_filter and str(unit.lesson_id) != lesson_filter:
                continue
            dr, lr = ranks.get(uid, (None, None))
            hits.append(_hit_from_unit(unit, score, dense_rank=dr, lexical_rank=lr))
        if not hits:
            if scoped_units:
                hits = [_hit_from_unit(u, 1.0) for u in scoped_units[:TOP_K]]
                fallback_to_scoped = True
            else:
                return _insufficient(scope, raw_query, "no_in_scope_hits")
        elif scoped_units and _is_broad_structure_query(intent):
            hits = [_hit_from_unit(u, 1.0) for u in scoped_units[:TOP_K]]

    outline_prefix: List[Dict] = []
    if intent.chapter_no is not None or intent.lesson_no is not None:
        outline_prefix = outline_rows(
            book_outline or outline_for_book(release, scope.book_id), scope,
            chapter_no=intent.chapter_no if intent.chapter_no is not None and not lesson_filter else None,
            lesson_no=intent.lesson_no if lesson_filter else None)
    outline_chars = sum(len(r.get("raw_text") or "") for r in outline_prefix)
    context_budget = max(1000, CONTEXT_BUDGET - outline_chars)
    context, kept_hits, truncated, missing_visual = _build_context(
        release, scope, hits, budget=context_budget)
    base_reason = "structure_fallback" if fallback_to_scoped else "hybrid_rrf"
    if missing_visual:
        reason = f"{base_reason};missing_required_figure"
        if dense_error:
            reason += ";dense_unavailable"
        return SearchResult(action="insufficient", hits=kept_hits, context=context,
                            reason=reason, query=raw_query, scope=scope)
    if not context:
        return _insufficient(scope, raw_query, "context_budget_exceeded")
    if outline_prefix:
        context = list(outline_prefix) + list(context)
    reason = base_reason + (";context_truncated" if truncated else "")
    if dense_error:
        reason += ";dense_unavailable"
    return SearchResult(action="answer", hits=kept_hits, context=context,
                        reason=reason, query=raw_query, scope=scope)
