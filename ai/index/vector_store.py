#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ChromaDB vector store.

We pass our OWN embeddings in (BGE-M3 via EMBED_URL), so Chroma is used purely as a
persistent store/index -- no Chroma embedding function involved.
"""
import os
import threading
from typing import List, Dict, Optional

from ai.config.paths import OUTPUT_DIR

# Where the Chroma store lives. Prefer an explicit CHROMA_PERSIST_DIR (set by
# docker-compose so the container never depends on __file__ resolution or the
# cwd); otherwise anchor to ai/output relative to this package.
PERSIST_DIR = os.environ.get("CHROMA_PERSIST_DIR") or os.path.join(OUTPUT_DIR, "chroma_db")
# grade-agnostic collection: holds all chemistry books (was "shimi3", single-book)
COLLECTION = "chemistry_books"

class ChromaStore:
    def __init__(self, persist_dir=PERSIST_DIR, collection=COLLECTION):
        import chromadb
        self.client = chromadb.PersistentClient(path=persist_dir)
        # cosine space; we supply embeddings ourselves (no embedding_function)
        self.col = self.client.get_or_create_collection(
            name=collection, metadata={"hnsw:space": "cosine"})

    def upsert(self, ids: List[str], vectors: List[List[float]],
               payloads: List[Dict]):
        # Chroma metadata values must be scalars; keep the text in `documents`.
        docs = [p.get("normalized_text", "") for p in payloads]
        metas = [{k: v for k, v in p.items()
                  if k != "normalized_text" and isinstance(v, (str, int, float, bool))}
                 for p in payloads]
        B = 256
        for i in range(0, len(ids), B):
            self.col.upsert(ids=ids[i:i+B], embeddings=vectors[i:i+B],
                            documents=docs[i:i+B], metadatas=metas[i:i+B])

    def query(self, vector: List[float], k: int = 20,
              where: Optional[Dict] = None) -> List[Dict]:
        res = self.col.query(query_embeddings=[vector], n_results=k,
                             where=where or None,
                             include=["documents", "metadatas", "distances"])
        out = []
        for cid, doc, meta, dist in zip(res["ids"][0], res["documents"][0],
                                        res["metadatas"][0], res["distances"][0]):
            payload = dict(meta); payload["id"] = cid; payload["normalized_text"] = doc
            out.append({"payload": payload, "score": 1.0 - dist})  # cosine sim
        return out

    def count(self) -> int:
        return self.col.count()

    def get_payloads(self, ids: Optional[List[str]] = None,
                     where: Optional[Dict] = None) -> List[Dict]:
        """Return stored chunks in the same payload shape exposed by query()."""
        res = self.col.get(ids=ids, where=where,
                           include=["documents", "metadatas"])
        out = []
        for cid, doc, meta in zip(res.get("ids", []), res.get("documents", []),
                                  res.get("metadatas", [])):
            payload = dict(meta or {})
            payload["id"] = cid
            payload["normalized_text"] = doc or ""
            out.append(payload)
        return out

    def get_embeddings(self, ids: List[str]) -> Dict[str, List[float]]:
        """Stored vectors for `ids`, keyed by id (missing ids are omitted).

        Used by MMR, which needs doc-to-doc similarity and therefore the vectors
        themselves. Fetched for the final shortlist only — including embeddings
        in every query() result would ship ~1024 floats per candidate per query
        for vectors that are usually never used.
        """
        if not ids:
            return {}
        out: Dict[str, List[float]] = {}
        B = 256
        for i in range(0, len(ids), B):
            res = self.col.get(ids=ids[i:i + B], include=["embeddings"])
            embeddings = res.get("embeddings")
            if embeddings is None:
                continue
            for cid, vec in zip(res.get("ids", []), embeddings):
                if vec is not None and len(vec):
                    out[cid] = list(vec)
        return out

    def existing_ids(self, ids: List[str]) -> set:
        """Return the subset of `ids` already present in the collection."""
        found = set()
        B = 1000
        for i in range(0, len(ids), B):
            res = self.col.get(ids=ids[i:i+B], include=[])
            found.update(res["ids"])
        return found

# Process-wide store cache. ChromaDB's SharedSystemClient keeps a *class-level*
# system keyed by persist path, refcounted across every PersistentClient for that
# path. Building a fresh client per request (and letting it be GC'd) drives that
# refcount to zero and evicts the shared system — while a concurrent threadpool
# request is still using it. That poisons the whole process: KeyError in
# _identifier_to_system, then "RustBindingsAPI has no attribute 'bindings'" /
# "Could not connect to tenant default_tenant". Holding one permanent store per
# collection keeps the refcount pinned so the system is never torn down + rebuilt.
_STORE_CACHE: Dict[str, "ChromaStore"] = {}
_STORE_LOCK = threading.Lock()


def get_store(collection: str = COLLECTION):
    """Open (once per process) the store for a subject collection, e.g.
    chemistry_books / math_books. Cached + thread-safe: repeated calls return the
    same long-lived ChromaStore, which is required for stability under the
    threadpool that serves API requests. Defaults to the chemistry collection."""
    store = _STORE_CACHE.get(collection)
    if store is None:
        with _STORE_LOCK:
            store = _STORE_CACHE.get(collection)   # double-checked under lock
            if store is None:
                store = ChromaStore(collection=collection)
                _STORE_CACHE[collection] = store
    return store
