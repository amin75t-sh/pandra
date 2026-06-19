#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Grounding/validation helpers enforcing that the LLM never invents sources/pages."""
from typing import List, Dict, Any

def validate_roadmap_node_queries(nodes: List[Dict[str, Any]]) -> None:
    """Every node needs a rag_task with a non-empty retrieval_query + queries."""
    for n in nodes:
        rt = n.get("rag_task") or {}
        if not rt.get("retrieval_query"):
            raise ValueError(f"node {n.get('id')} missing retrieval_query")
        if not rt.get("retrieval_queries"):
            raise ValueError(f"node {n.get('id')} has empty retrieval_queries")

def allowed_chunk_ids(rag_context: Dict[str, Any]) -> set:
    return {c.get("chunk_id") for c in (rag_context.get("chunks") or [])}

def validate_sources_against_rag_context(lesson: Dict[str, Any],
                                         rag_context: Dict[str, Any]) -> None:
    allowed = allowed_chunk_ids(rag_context)
    for s in lesson.get("sources", []):
        if s.get("chunk_id") not in allowed:
            raise ValueError(f"source cites unknown chunk_id: {s.get('chunk_id')}")
    for st in lesson.get("lesson_steps", []):
        for cid in st.get("source_chunk_ids", []):
            if cid not in allowed:
                raise ValueError(f"lesson step cites unknown chunk_id: {cid}")

def validate_evidence_map_against_rag_context(lesson: Dict[str, Any],
                                              rag_context: Dict[str, Any]) -> None:
    allowed = allowed_chunk_ids(rag_context)
    for e in lesson.get("evidence_map", []):
        for cid in e.get("supported_by_chunk_ids", []):
            if cid not in allowed:
                raise ValueError(f"evidence_map cites unknown chunk_id: {cid}")

def validate_no_fake_page_numbers(lesson: Dict[str, Any],
                                  rag_context: Dict[str, Any]) -> None:
    """Page numbers in sources must match a chunk's real metadata."""
    pages = {}
    for c in rag_context.get("chunks", []):
        pages[c.get("chunk_id")] = (c.get("page_start"), c.get("page_end"))
    for s in lesson.get("sources", []):
        cid = s.get("chunk_id")
        if cid in pages and s.get("page_start") is not None:
            real_start, real_end = pages[cid]
            ok = {real_start, real_end}
            if s.get("page_start") not in ok and real_start is not None:
                raise ValueError(f"source page_start {s.get('page_start')} not from chunk {cid}")

def sanitize_lesson_grounding(lesson: Dict[str, Any], rag_context: Dict[str, Any],
                              roadmap_item_id: str) -> Dict[str, Any]:
    """
    Defense-in-depth: drop any source/evidence/step id that is NOT in rag_context,
    and force roadmap_item_id to the clicked item. Returns the cleaned lesson.
    This guarantees grounding even if the model strays.
    """
    allowed = allowed_chunk_ids(rag_context)
    lesson["roadmap_item_id"] = roadmap_item_id
    lesson["sources"] = [s for s in lesson.get("sources", [])
                         if s.get("chunk_id") in allowed]
    for st in lesson.get("lesson_steps", []):
        st["source_chunk_ids"] = [i for i in st.get("source_chunk_ids", []) if i in allowed]
    lesson["evidence_map"] = [
        {**e, "supported_by_chunk_ids": [i for i in e.get("supported_by_chunk_ids", [])
                                         if i in allowed]}
        for e in lesson.get("evidence_map", [])]
    return lesson
