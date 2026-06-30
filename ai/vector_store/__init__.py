#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ChromaDB vector store.

We pass our OWN embeddings in (BGE-M3 via EMBED_URL), so Chroma is used purely as a
persistent store/index -- no Chroma embedding function involved.
"""
import os
from typing import List, Dict, Optional

# anchor the chroma dir to ai/output so it resolves regardless of cwd
_AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PERSIST_DIR = os.path.join(_AI_DIR, "output", "chroma_db")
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

    def existing_ids(self, ids: List[str]) -> set:
        """Return the subset of `ids` already present in the collection."""
        found = set()
        B = 1000
        for i in range(0, len(ids), B):
            res = self.col.get(ids=ids[i:i+B], include=[])
            found.update(res["ids"])
        return found

def get_store(collection: str = COLLECTION):
    """Open a store for a specific subject collection (e.g. chemistry_books,
    math_books). Defaults to the chemistry collection for backward compatibility."""
    return ChromaStore(collection=collection)
