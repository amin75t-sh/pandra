#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Demo driver that SIMULATES THE BACKEND for the stateless lesson generator:
  roadmap_planner -> retrieval (vector store + rerank) -> build rag_context
  -> lesson_generator.generate_lesson  (the pure module under test)

Usage:
  python3 lesson_demo.py "فصل ۱ رو از صفر یادم بده"        # uses node 1
  python3 lesson_demo.py --node 3 "فصل ۱ ..."             # click node 3
"""
import sys, json
from ai.rag.roadmap_planner import plan_roadmap
from ai.rag.retrieve import retrieve_multi
from ai.index.vector_store import get_store
from ai.rag.lesson_generator import generate_lesson
from ai.config import BOOK_META

def build_rag_context(node, store):
    """Backend's job: run retrieval for the clicked node, package chunks."""
    rt = node.get("rag_task", {})
    queries = rt.get("retrieval_queries") or [rt.get("retrieval_query", "")]
    rerank_q = rt.get("retrieval_query") or queries[0]
    where = None
    ch = (rt.get("filters") or {}).get("chapter")
    if ch:
        where = {"chapter": str(ch)}
    hits = retrieve_multi(queries, store, rerank_query=rerank_q, k=6, where=where)
    chunks = [{
        "chunk_id": h["payload"]["id"],
        "book": h["payload"].get("book"),
        "chapter": h["payload"].get("chapter"),
        "section_title": h["payload"].get("section_title"),
        "page_start": h["payload"].get("page_start"),
        "page_end": h["payload"].get("page_end"),
        "type": h["payload"].get("type"),
        "text": h["payload"].get("normalized_text"),
    } for h in hits]
    return {
        "retrieval_status": "sufficient" if chunks else "insufficient",
        "retrieval_method": "dense(bge-m3)+rerank(bge-reranker)",
        "queries_used": queries,
        "chunks": chunks,
    }

def main():
    args = sys.argv[1:]
    node_no = 1
    if "--node" in args:
        i = args.index("--node"); node_no = int(args[i + 1]); del args[i:i + 2]
    req = " ".join(args) or "فصل ۱ رو از صفر یادم بده"

    roadmap = plan_roadmap(req)
    nodes = roadmap.get("nodes", [])
    node = next((n for n in nodes if n.get("order") == node_no), nodes[0] if nodes else {})
    print(f"# روی گره کلیک شد: {node.get('order')}. {node.get('header')}",
          file=sys.stderr)

    store = get_store()
    rag_context = build_rag_context(node, store)

    payload = {
        "role": "student",
        "user_request": req,
        "selected_book": BOOK_META["book"],
        "selected_grade": BOOK_META["grade"],
        "roadmap_item": node,
        "rag_context": rag_context,
    }
    lesson = generate_lesson(payload)
    print(json.dumps(lesson, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
