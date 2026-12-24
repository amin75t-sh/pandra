#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RAG Context Layer: run retrieval for a roadmap node and return a normalized
rag_context package. The LLM never retrieves; this service does, then the result
is handed to the stateless lesson generator.

Uses the project's existing BGE-M3 vector store. The reranker and BM25 are
optional; roadmap retrieval keeps the real dense score when they are disabled.
"""
from typing import Dict, Any, List, Optional
from ai.rag.clients import embed_texts, rerank, reranker_available
from ai.index.vector_store import get_store, COLLECTION
from ai.config import get_collection_for_subject
from ai.config.books import get_book_meta
from backend.app.config import settings


def canonical_source_filters(book_id: str, chapter: Optional[str] = None,
                             topic: Optional[str] = None) -> Dict[str, str]:
    """Translate an API-facing book id into the metadata stored in Chroma.

    Adaptive sessions persist canonical ids such as ``riazi_12`` while indexed
    chunks use the display book name (``ریاضی ۳``), grade and subject.
    Retrieval must use the latter, otherwise it falls back to the default
    collection and can silently ground a math session in chemistry chunks.
    """
    if str(book_id or "").startswith("primary_1405_"):
        raise ValueError(
            "primary book ids must use PrimaryLearning V2 scoped retrieval, not V1")
    book = get_book_meta(book_id=book_id)
    filters = {
        "subject": str(book.get("subject") or ""),
        "book": str(book.get("book") or ""),
        "grade": str(book.get("grade") or ""),
    }
    if chapter not in (None, ""):
        filters["chapter"] = str(chapter)
    if topic not in (None, ""):
        filters["topic"] = str(topic)
    return filters

class RoadmapRagContextService:
    def __init__(self, store=None):
        self._store = store               # injected store (tests) always wins
        self._store_cache: Dict[str, Any] = {}

    def _store_for(self, subject: Optional[str]):
        """Resolve the vector store for a subject's collection. Subjects live in
        separate collections (chemistry_books, math_books, ...) so unrelated
        subjects are never mixed. An injected store overrides this (tests)."""
        if self._store is not None:
            return self._store
        coll = get_collection_for_subject(subject) or COLLECTION
        if coll not in self._store_cache:
            self._store_cache[coll] = get_store(coll)
        return self._store_cache[coll]

    def _search(self, store, query_vecs: List[List[float]], where: Optional[dict],
                n_dense: int) -> Dict[str, dict]:
        """Union ANN candidates from pre-embedded query vectors, dedup by chunk id.

        Vectors are embedded once by the caller and reused across passes (the
        queries don't change, only the `where` filter does), so we never pay for
        the same embedding twice.
        """
        pool: Dict[str, dict] = {}
        for qv in query_vecs:
            for c in store.query(qv, k=n_dense, where=where):
                pool[c["payload"]["id"]] = c
        return pool

    @staticmethod
    def _build_where(subject=None, book=None, grade=None, chapter=None) -> Optional[dict]:
        """Compose a Chroma metadata filter from whichever fields are present.
        Single clause -> plain dict; multiple -> $and (Chroma requirement).

        `chapter` is matched against BOTH the stored chapter NUMBER (`chapter`,
        e.g. "2") and its TITLE (`chapter_title`, e.g. "مثلثات"), because the
        planner/LLM refers to chapters by title while the index stores the number.
        Without this, a filter like chapter="مثلثات" would match zero chunks.
        """
        clauses = []
        for key, val in (("subject", subject), ("book", book), ("grade", grade)):
            if val not in (None, ""):
                clauses.append({key: str(val)})
        if chapter not in (None, ""):
            c = str(chapter)
            clauses.append({"$or": [{"chapter": c}, {"chapter_title": c}]})
        if not clauses:
            return None
        if len(clauses) == 1:
            return clauses[0]
        return {"$and": clauses}

    def retrieve(self, rag_task: Dict[str, Any], content_types: Optional[List[str]] = None,
                 top_k: Optional[int] = None) -> Dict[str, Any]:
        # `cap` is the upper bound; the actual count is chosen dynamically by score.
        cap = min(top_k or settings.ROADMAP_RAG_MAX_TOP_K, settings.ROADMAP_RAG_MAX_TOP_K)
        threshold = settings.ROADMAP_RAG_SCORE_THRESHOLD
        min_k = settings.ROADMAP_RAG_MIN_K
        queries = rag_task.get("retrieval_queries") or [rag_task.get("retrieval_query", "")]
        queries = [q for q in queries if q] or [rag_task.get("retrieval_query", "")]
        rerank_q = rag_task.get("retrieval_query") or queries[0]
        filters = rag_task.get("filters") or {}

        # ---- mode selection -------------------------------------------------
        # STRICT  : the node pins a specific book/grade/chapter -> filter to it.
        # CONCEPT-WIDE: book/grade/chapter are unset -> search the whole subject
        #               (same concept across all books), never mixing subjects.
        subject = filters.get("subject")
        book = filters.get("book")
        grade = filters.get("grade")
        chapter = filters.get("chapter")
        narrowing = any(v not in (None, "") for v in (book, grade, chapter))
        mode = "strict" if narrowing else "concept_wide"

        # pick the subject's collection (chemistry_books, math_books, ...)
        store = self._store_for(subject)

        # primary filter for this pass
        strict_where = self._build_where(subject, book, grade, chapter)
        # broadening target keeps the subject (so we never bleed into other subjects)
        subject_where = self._build_where(subject=subject)

        use_reranker = settings.ROADMAP_ENABLE_RERANKER and reranker_available()
        method = "vector(bge-m3)"
        if use_reranker:
            method += "+rerank(bge-reranker)"
        if settings.ROADMAP_ENABLE_BM25:
            method += "+bm25"

        wanted = set(content_types or [])

        # Embed the queries ONCE; reuse the vectors for every pass below
        # (only the `where` filter differs between passes).
        query_vecs = embed_texts(queries)

        def ranked_for(where_filter):
            # recall generously (cap*3) so the reranker has enough to choose from
            pool = self._search(store, query_vecs, where_filter, n_dense=max(cap * 3, 30))
            cands = list(pool.values())
            if not cands:
                return []
            if use_reranker:
                docs = [c["payload"]["normalized_text"] for c in cands]
                scored = [(cands[r["index"]], float(r["score"])) for r in rerank(rerank_q, docs)]
            else:
                scored = sorted(((c, float(c.get("score", 0.0))) for c in cands),
                                key=lambda t: t[1], reverse=True)
            # soft preference: bump chunks whose type the node requested, then a
            # smaller authority tiebreaker so official textbooks win near-ties
            # (never overrides relevance; all official books share authority_rank 100).
            def _pref(t):
                p = t[0]["payload"]
                type_bump = 0.05 if p.get("type") in wanted else 0.0
                auth_bump = 0.02 * (float(p.get("authority_rank", 0) or 0) / 100.0)
                return t[1] + type_bump + auth_bump
            scored.sort(key=_pref, reverse=True)
            return scored                          # full sorted list (no fixed cut)

        scored = ranked_for(strict_where)

        # A chapter pin that matches NOTHING is missing metadata, not a weak pin:
        # books whose chapters were never stamped onto their chunks store
        # chapter="unknown". Drop only the chapter and keep book+grade; otherwise
        # the empty strict pass reads as "weak" below and broadens to the whole
        # subject, grounding a grade-11 session in grade-10/12 books.
        if not scored and chapter not in (None, "") and (book or grade):
            book_grade_where = self._build_where(subject, book, grade)
            if book_grade_where != strict_where:
                scored = ranked_for(book_grade_where)
                strict_where = book_grade_where
                chapter = None
                filters = {**filters, "_chapter_dropped": True}

        # An explicit chapter pin (book/grade + chapter) whose chunks actually exist
        # is AUTHORITATIVE: the student clicked a node that says "teach me THIS
        # chapter". Those chunks are the source of truth even if a vague node query
        # ("مفهوم هندسه") reranks them below threshold. So for a real pin we neither
        # broaden away from it nor let the relevance gate call it "insufficient".
        explicit_pin = (chapter not in (None, "")
                        and (book not in (None, "") or grade not in (None, "")))
        pinned = explicit_pin and len(scored) >= min_k
        if pinned:
            mode = "strict_pinned"

        # In strict mode the planner's book/grade/chapter guess can be wrong or the
        # concept may simply live in another book. So (unless this is an explicit
        # chapter pin) we ALSO probe the whole SUBJECT and keep the wider result when
        # it covers the concept better.
        #
        # Why probe even when the strict pass looks healthy by score: the pinned book
        # can return several chunks that merely PASS the threshold yet only
        # tangentially touch the concept -- a prerequisite that actually lives in
        # another grade's book. That was the جرم مولی/جرم اتمی bug: a grade-11 شیمی۲
        # roadmap pinned شیمی۲, whose mole-adjacent chunks scored >= 0.5, so the real
        # grade-10 شیمی۱ content was never retrieved. A score-only "top < 0.5" gate
        # can't see that; comparing against the subject-wide best can.
        if narrowing and not pinned and subject_where != strict_where:
            strict_above = [s for _, s in scored if s >= threshold]
            top_f = scored[0][1] if scored else 0.0
            broadened = ranked_for(subject_where)
            top_u = broadened[0][1] if broadened else 0.0
            # Flip to the wider result when EITHER the strict pass was too weak to
            # teach from (mediocre best hit or too few above-threshold chunks) and
            # the wider pass is at least as good, OR the wider pass covers the
            # concept clearly better. The margin guards a healthy in-book pin from
            # leaking into other books on a near-tie.
            strict_weak = top_f < 0.5 or len(strict_above) < min_k
            broaden_margin = 0.08
            if (strict_weak and top_u > top_f) or top_u >= top_f + broaden_margin:
                scored = broadened
                mode = "concept_wide"
                filters = {**filters, "_filter_relaxed": True}

        # ---- DYNAMIC-K selection: keep all chunks above the relevance threshold,
        # bounded by [min_k, cap]. So 15 strong chunks -> 15 kept; 1 strong -> at
        # least min_k (status will flag weak). No more fixed "always 8".
        above = [(c, s) for c, s in scored if s >= threshold]
        if pinned:
            # authoritative chapter: feed a full TEACHING set (top reranked chapter
            # chunks), at least TEACH_K, so the lesson can cover the whole node topic
            # (e.g. sine+cosine+tangent) instead of only the single best-scoring
            # sub-part. Strong hits are still kept if there are more than TEACH_K.
            keep = min(len(scored), cap, max(len(above), settings.ROADMAP_RAG_TEACH_K))
            scored = scored[:keep]
        elif len(above) >= min_k:
            scored = above[:cap]
        else:
            scored = scored[:min_k]            # not enough strong hits; keep a floor

        chunks = [{
            "chunk_id": c["payload"]["id"],
            "book": c["payload"].get("book"),
            "grade": c["payload"].get("grade"),
            "subject": c["payload"].get("subject"),
            "chapter": c["payload"].get("chapter"),
            "lesson": c["payload"].get("lesson"),
            "section_title": c["payload"].get("section_title"),
            "page_start": c["payload"].get("page_start"),
            "page_end": c["payload"].get("page_end"),
            "type": c["payload"].get("type"),
            # reconstructed LaTeX formula (math books) so the LLM can read/cite it
            "math_text": c["payload"].get("math_text"),
            # source authority (traceability + how much to trust this chunk)
            "source_kind": c["payload"].get("source_kind"),
            "authority_rank": c["payload"].get("authority_rank"),
            "canonical_book_id": c["payload"].get("canonical_book_id"),
            "is_official": c["payload"].get("is_official"),
            "score": round(s, 4),
            "text": c["payload"].get("normalized_text", ""),
        } for c, s in scored]

        status = self._status(chunks)
        if pinned and status == "insufficient" and len(chunks) >= min_k:
            # real chunks from an explicitly pinned chapter -> teach from them
            # (grounded). A low rerank score against a vague query must not read as
            # "no book content exists for this chapter".
            status = "partial"

        return {
            "retrieval_status": status,
            "retrieval_method": method,
            "queries_used": queries,
            "filters_used": {**filters, "_mode": mode},
            "chunks": chunks,
        }

    @staticmethod
    def _status(chunks: List[dict]) -> str:
        if not chunks:
            return "insufficient"
        top = chunks[0]["score"]
        strong = sum(1 for c in chunks if c["score"] >= 0.5)
        if top < 0.3:
            return "insufficient"
        if strong >= 2:
            return "sufficient"
        return "partial"

rag_context_service = RoadmapRagContextService()
