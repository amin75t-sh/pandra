#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stage 9 — embedding preparation (run only AFTER extraction passes validation).

- Reads chunks_clean.jsonl
- Embeds `normalized_text` (NOT raw text), keeping all metadata
- Stable ids => re-running does not duplicate (upsert by id)
- Writes embeddings_ready.jsonl (loaded into ChromaDB by load_vectordb.py)

Embedding backend is pluggable. Default is a deterministic OFFLINE stub so the
pipeline runs without network/keys; swap `embed_texts` for a real model:

  multilingual (good for Persian): BAAI/bge-m3, intfloat/multilingual-e5-large,
  or Cohere embed-multilingual-v3. Generation/answering: Claude (claude-opus-4-8
  for quality, claude-haiku-4-5 for cost).
"""
import json, os
from typing import List
from ai.rag.clients import embed_texts        # real BGE-M3 (1024-dim) via EMBED_URL in .env
from ai.config import OUTPUT_DIR

IN = os.path.join(OUTPUT_DIR, "chunks_clean.jsonl")
OUT = os.path.join(OUTPUT_DIR, "embeddings_ready.jsonl")

def load_existing_ids(path: str) -> set:
    if not os.path.exists(path):
        return set()
    return {json.loads(l)["id"] for l in open(path, encoding="utf-8")}

def main():
    records = [json.loads(l) for l in open(IN, encoding="utf-8")]
    done = load_existing_ids(OUT)
    new = [r for r in records if r["id"] not in done]      # idempotent re-runs
    print(f"{len(records)} chunks, {len(new)} new to embed, {len(done)} already done")

    vecs = embed_texts([r["normalized_text"] for r in new]) if new else []
    with open(OUT, "a", encoding="utf-8") as f:
        for r, v in zip(new, vecs):
            f.write(json.dumps({
                "id": r["id"],
                "vector": v,
                "payload": {k: r[k] for k in (
                    "book_id", "book", "grade", "subject", "chapter", "chapter_title",
                    "section_title", "page_start", "page_end", "type",
                    "normalized_text", "math_text", "equation_text", "extraction_method",
                    "extraction_confidence", "needs_vision", "source_file",
                    # source-authority (traceability + retrieval trust)
                    "source_kind", "authority_rank", "canonical_book_id",
                    "is_official") if k in r},
            }, ensure_ascii=False) + "\n")
    print(f"wrote {len(new)} vectors -> {OUT}")

if __name__ == "__main__":
    main()
