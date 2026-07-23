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

BATCH = 16       # smaller requests: gentler on the embed service, finer resume granularity
MAX_CHARS = 3000 # cap embedding input: the BGE-M3 server 500s on very long texts.
                 # Only the rare oversized chunk is truncated; the FULL text is still
                 # kept in the payload, so retrieval/display are unaffected.

def _embed_batch(rows):
    """Embed a batch resiliently. embed_texts already retries transient 5xx; if the
    whole batch still fails (one poison chunk repeatedly 500s the server), fall back
    to embedding each text alone so one bad chunk can't block the rest. Returns a
    list of vectors aligned to `rows`, with None for any chunk that still fails."""
    texts = [r["normalized_text"][:MAX_CHARS] for r in rows]
    try:
        return embed_texts(texts, batch=BATCH)
    except Exception as e:
        print(f"  batch of {len(rows)} failed ({type(e).__name__}); retrying per-chunk")
        out = []
        for r, t in zip(rows, texts):
            try:
                out.append(embed_texts([t])[0])
            except Exception as e2:
                print(f"  ⚠ skipping chunk {r['id']} (p{r.get('page_start')}): {e2}")
                out.append(None)
        return out

def _row_out(r, v):
    return {"id": r["id"], "vector": v,
            "payload": {k: r[k] for k in (
                "book_id", "book", "grade", "subject", "chapter", "chapter_title",
                "section_title", "page_start", "page_end", "type",
                "normalized_text", "math_text", "equation_text", "extraction_method",
                "extraction_confidence", "needs_vision", "source_file",
                # source-authority (traceability + retrieval trust)
                "source_kind", "authority_rank", "canonical_book_id",
                "is_official") if k in r}}

def main():
    records = [json.loads(l) for l in open(IN, encoding="utf-8")]
    done = load_existing_ids(OUT)
    new = [r for r in records if r["id"] not in done]      # idempotent re-runs
    print(f"{len(records)} chunks, {len(new)} new to embed, {len(done)} already done")

    # Embed + persist per batch so a mid-run failure keeps prior progress; a
    # re-run then resumes from where it stopped (ids already written are skipped).
    written = skipped = 0
    with open(OUT, "a", encoding="utf-8") as f:
        for i in range(0, len(new), BATCH):
            batch = new[i:i + BATCH]
            vecs = _embed_batch(batch)
            for r, v in zip(batch, vecs):
                if v is None:                  # unembeddable chunk -> skip, don't abort
                    skipped += 1
                    continue
                f.write(json.dumps(_row_out(r, v), ensure_ascii=False) + "\n")
                written += 1
            f.flush()
            print(f"  embedded {written}/{len(new)}" + (f" (skipped {skipped})" if skipped else ""))
    print(f"wrote {written} vectors -> {OUT}" + (f", skipped {skipped}" if skipped else ""))

if __name__ == "__main__":
    main()
