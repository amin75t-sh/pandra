#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RAG Context Layer: run retrieval for a roadmap node and return a normalized
rag_context package. The LLM never retrieves; this service does, then the result
is handed to the stateless lesson generator.

Uses the project's existing retrieval stack: BGE-M3 embeddings (vector store) +
bge-reranker. BM25 is optional and disabled by default (no index in this project).
"""
from typing import Dict, Any, List, Optional
from ai.rag_clients import embed_texts, rerank
from ai.vector_store import get_store
from backend.app.config import settings

class RoadmapRagContextService:
    def __init__(self, store=None):
        self._store = store

    @property
    def store(self):
        if self._store is None:
            self._store = get_store()
        return self._store

    def _search(self, queries: List[str], where: Optional[dict], n_dense: int) -> Dict[str, dict]:
        """Embed each query, union ANN candidates, dedup by chunk id."""
        pool: Dict[str, dict] = {}
        for qv in embed_texts(queries):
            for c in self.store.query(qv, k=n_dense, where=where):
                pool[c["payload"]["id"]] = c
        return pool

    def retrieve(self, rag_task: Dict[str, Any], content_types: Optional[List[str]] = None,
                 top_k: Optional[int] = None) -> Dict[str, Any]:
        top_k = min(top_k or settings.ROADMAP_RAG_TOP_K, settings.ROADMAP_RAG_MAX_TOP_K)
        queries = rag_task.get("retrieval_queries") or [rag_task.get("retrieval_query", "")]
        queries = [q for q in queries if q] or [rag_task.get("retrieval_query", "")]
        rerank_q = rag_task.get("retrieval_query") or queries[0]
        filters = rag_task.get("filters") or {}

        # Build a chapter filter when present (most reliable metadata in this corpus).
        where = None
        chapter = filters.get("chapter")
        if chapter not in (None, ""):
            where = {"chapter": str(chapter)}

        method = "vector(bge-m3)"
        if settings.ROADMAP_ENABLE_RERANKER:
            method += "+rerank(bge-reranker)"
        if settings.ROADMAP_ENABLE_BM25:
            method += "+bm25"

        wanted = set(content_types or [])

        def ranked_for(where_filter):
            pool = self._search(queries, where_filter, n_dense=top_k * 2)
            cands = list(pool.values())
            if not cands:
                return []
            if settings.ROADMAP_ENABLE_RERANKER:
                docs = [c["payload"]["normalized_text"] for c in cands]
                scored = [(cands[r["index"]], float(r["score"])) for r in rerank(rerank_q, docs)]
            else:
                scored = sorted(((c, float(c.get("score", 0.0))) for c in cands),
                                key=lambda t: t[1], reverse=True)
            # soft preference: bump chunks whose type the node requested
            scored.sort(key=lambda t: t[1] + (0.05 if t[0]["payload"].get("type") in wanted
                                              else 0.0), reverse=True)
            return scored[:top_k]

        scored = ranked_for(where)
        # The planner's chapter guess can be wrong for this book. If a filtered search
        # is empty or weak, retry UNFILTERED and keep whichever has the stronger top hit.
        if where is not None:
            top_f = scored[0][1] if scored else 0.0
            if top_f < 0.5:
                unfiltered = ranked_for(None)
                top_u = unfiltered[0][1] if unfiltered else 0.0
                if top_u > top_f:
                    scored = unfiltered
                    filters = {**filters, "_chapter_filter_relaxed": True}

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
            "score": round(s, 4),
            "text": c["payload"].get("normalized_text", ""),
        } for c, s in scored]

        return {
            "retrieval_status": self._status(chunks),
            "retrieval_method": method,
            "queries_used": queries,
            "filters_used": filters,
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
