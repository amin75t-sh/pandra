#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Scoped hierarchical retrieval for Primary V2.

Order: validate education scope -> exact structural lookup (page/section/
exercise) -> hybrid Dense + BM25 with the SAME filter, RRF(k=60), scope
re-validation of every hit, parent + figure context within 6000 chars. No
fallback to V1 or to another grade/book/release is ever performed.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ai.primary.query import QueryIntent, fold_text, parse_query
from ai.primary.scope import Scope, validate_scope
from ai.rag.lexical import BM25Index
from ai.rag.where import matches as where_matches

RRF_K = 60
N_PER_CHANNEL = 20
TOP_K = 5
CONTEXT_BUDGET = 6000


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


def _scope_where(scope: Scope) -> Dict:
    where = {
        "grade": scope.grade,
        "subject_id": scope.subject_id,
        "release_id": scope.release_id,
    }
    if scope.book_id:
        where["book_id"] = scope.book_id
    return where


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
                   budget: int = CONTEXT_BUDGET) -> Tuple[List[Dict], bool, List[str]]:
    """Build full child + required parent + sibling parts + valid figure context.

    Every context row is re-validated against the release/scope and carries the
    real unit/page/figure identifiers. Nothing is truncated inside a row: if a
    required row cannot fit in the budget the result is marked truncated so
    the tutor refuses a definite answer instead of silently dropping it.
    Returns `(contexts, truncated, missing_visual_unit_ids)`.
    """
    contexts: List[Dict] = []
    used = 0
    truncated = False
    missing_visual_units: List[str] = []
    seen_units = set()
    seen_parents = set()
    seen_figures = set()

    def _add_unit(unit, role: str) -> bool:
        nonlocal used, truncated
        if unit is None or unit.unit_id in seen_units:
            return True
        raw = unit.raw_text or ""
        if used + len(raw) > budget:
            truncated = True
            return False
        row = {
            "role": role, "unit_id": unit.unit_id,
            "parent_id": unit.parent_id, "kind": unit.kind,
            "book_id": unit.book_id, "grade": str(unit.grade),
            "subject_id": unit.subject_id, "section": unit.section,
            "exercise_no": unit.exercise_no, "part": unit.part,
            "pdf_page": unit.pdf_page, "printed_page": unit.printed_page,
            "spans": unit.spans, "figure_ids": list(unit.figure_ids or []),
            "requires_visual": bool(unit.requires_visual), "raw_text": raw,
        }
        contexts.append(row)
        seen_units.add(unit.unit_id)
        used += len(raw)
        return True

    def _add_figure(fig_id: str, unit) -> bool:
        nonlocal used, truncated
        if not fig_id or fig_id in seen_figures:
            return True
        figure = release.figure(fig_id)
        if not _valid_figure(figure, scope, unit, release=release):
            return False
        fig_path = release.figure_file(fig_id) if hasattr(release, "figure_file") else None
        desc = str(figure.get("description") or "")
        cost = len(desc)
        if used + cost > budget:
            truncated = True
            return False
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
        return True

    for hit in hits:
        unit = release.unit(hit.unit_id)
        if unit is None:
            continue
        if not _add_unit(unit, "child"):
            # top hit did not fit: no context is better than partial context
            if not contexts:
                return [], True, missing_visual_units
            continue
        parent_id = unit.parent_id
        required_parent = bool(parent_id)
        if parent_id and parent_id not in seen_parents:
            seen_parents.add(parent_id)
            parent = release.unit(parent_id)
            if parent is not None and str(parent.grade) == scope.grade \
                    and parent.book_id == unit.book_id \
                    and parent.subject_id == scope.subject_id:
                same_lesson = (not parent.lesson_id or not unit.lesson_id
                               or parent.lesson_id == unit.lesson_id)
                if same_lesson:
                    if not _add_unit(parent, "parent"):
                        truncated = True
                elif required_parent:
                    truncated = True
            elif required_parent:
                truncated = True
        # Include sibling parts of the same multi-part exercise in full.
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
            for sibling in sorted(siblings, key=lambda u: (int(u.sequence or 0), u.unit_id)):
                if sibling.unit_id not in seen_units:
                    if not _add_unit(sibling, "part"):
                        truncated = True
        for fig_id in unit.figure_ids or []:
            if not _add_figure(fig_id, unit):
                if bool(unit.requires_visual):
                    truncated = True
        # required visual evidence must exist as a valid figure row
        if bool(unit.requires_visual):
            valid_fig = any(c.get("role") == "figure" and
                            any(fid in (c.get("figure_id"),) for fid in (unit.figure_ids or []))
                            for c in contexts)
            if not valid_fig:
                truncated = True
                missing_visual_units.append(unit.unit_id)
    return contexts, truncated, missing_visual_units


def _clarify(scope, query, reason) -> SearchResult:
    return SearchResult(action="clarify", hits=[], context=[], reason=reason,
                        query=query, scope=scope)


def _insufficient(scope, query, reason) -> SearchResult:
    return SearchResult(action="insufficient", hits=[], context=[], reason=reason,
                        query=query, scope=scope)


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
        context, truncated, missing_visual = _build_context(release, scope, hits)
        if not context:
            return _insufficient(scope, raw_query, "context_budget_exceeded")
        if len(matches) > 1 and intent.exercise_no is None and intent.page is not None:
            reason = "exact_page"
        else:
            reason = "exact_match"
        if missing_visual:
            return SearchResult(action="insufficient", hits=hits, context=context,
                                reason=f"{reason};missing_required_figure",
                                query=raw_query, scope=scope)
        if truncated:
            reason = f"{reason};context_truncated"
        return SearchResult(action="answer", hits=hits, context=context,
                            reason=reason, query=raw_query, scope=scope)

    # ---- topical hybrid path ---------------------------------------------
    if not intent.normalized:
        return _insufficient(scope, raw_query, "empty_query")
    where = _scope_where(scope)
    dense_results: List[Dict] = []
    dense_error = None
    try:
        vector = (query_embedder or embed_query)(intent.normalized)
        dim = getattr(release, "embedding_dimension", 0) or 0
        if dim and len(vector) != dim:
            raise ValueError(f"query vector dimension {len(vector)} != {dim}")
        dense_results = release.dense_search(
            scope.subject_id, vector, k=N_PER_CHANNEL, where=where) or []
    except Exception as exc:  # noqa: BLE001 -- lexical can still serve
        dense_error = f"{type(exc).__name__}: {exc}"
        dense_results = []

    lexical_results: List[Dict] = []
    try:
        index = _bm25_for(release, scope)
        lexical_results = index.search(intent.normalized, k=N_PER_CHANNEL, where=where) or []
    except Exception:  # noqa: BLE001
        lexical_results = []

    rrf: Dict[str, float] = {}
    ranks: Dict[str, Tuple[Optional[int], Optional[int]]] = {}
    payloads: Dict[str, Dict] = {}
    for rank, item in enumerate(dense_results[:N_PER_CHANNEL], start=1):
        payload = item.get("payload") or {}
        uid = payload.get("unit_id")
        if not uid:
            continue
        if not where_matches(payload, where):
            continue  # zero out-of-scope candidates from dense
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
    if not rrf:
        reason = "no_hits"
        if dense_error:
            reason = "no_hits;dense_unavailable"
        return _insufficient(scope, raw_query, reason)

    ranked = sorted(rrf.items(), key=lambda kv: (-kv[1], kv[0]))
    hits: List[SearchHit] = []
    for uid, score in ranked:
        if len(hits) >= TOP_K:
            break
        unit = release.unit(uid)
        if unit is None or not _in_scope(unit, scope):
            continue  # re-validate every source after fusion
        dr, lr = ranks.get(uid, (None, None))
        hits.append(_hit_from_unit(unit, score, dense_rank=dr, lexical_rank=lr))
    if not hits:
        return _insufficient(scope, raw_query, "no_in_scope_hits")
    context, truncated, missing_visual = _build_context(release, scope, hits)
    if not context:
        return _insufficient(scope, raw_query, "context_budget_exceeded")
    if missing_visual and (hits[0].unit_id in missing_visual or len(missing_visual) == len(hits)):
        reason = "hybrid_rrf;missing_required_figure"
        if dense_error:
            reason += ";dense_unavailable"
        return SearchResult(action="insufficient", hits=hits, context=context,
                            reason=reason, query=raw_query, scope=scope)
    reason = "hybrid_rrf" + (";context_truncated" if truncated else "")
    if dense_error:
        reason += ";dense_unavailable"
    return SearchResult(action="answer", hits=hits, context=context,
                        reason=reason, query=raw_query, scope=scope)
