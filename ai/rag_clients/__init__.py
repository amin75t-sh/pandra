#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Thin clients for the self-hosted RAG services declared in .env:
  EMBED_URL   BGE-M3 dense embeddings (1024-dim)
  RERANK_URL  bge-reranker-base
  CHAT_URL    OpenAI-compatible chat (Qwen3.5-35B)
No API key required. Uses only the std lib (urllib) so there are no deps.
"""
import os, json, urllib.request, urllib.error
from typing import List, Dict

# anchor .env to the ai/ directory (parent of this package) so it resolves
# regardless of the current working directory (CLI runs from ai/, API from repo root)
_AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def _load_env(path=None):
    path = path or os.path.join(_AI_DIR, ".env")
    if not os.path.exists(path) and os.path.exists(".env"):
        path = ".env"
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())
_load_env()

EMBED_URL = os.environ["EMBED_URL"]
RERANK_URL = os.environ["RERANK_URL"]
CHAT_URL = os.environ["CHAT_URL"]
MODEL_NAME = os.environ.get("MODEL_NAME")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")
EMBED_DIM = 1024

def _post(url: str, payload: dict, timeout=120, headers=None) -> dict:
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))

def embed_texts(texts: List[str], batch: int = 32) -> List[List[float]]:
    """BGE-M3 dense embeddings. Batched to keep requests small."""
    out: List[List[float]] = []
    for i in range(0, len(texts), batch):
        chunk = texts[i:i + batch]
        resp = _post(EMBED_URL, {"embedding_type": "dense", "sentences_1": chunk})
        out.extend(resp["embeddings_1"])
    return out

def rerank(query: str, docs: List[str]) -> List[Dict]:
    """Return [{index, document, score}] sorted by score desc."""
    resp = _post(RERANK_URL, {"query": query, "docs": docs})
    data = resp.get("data", [])
    return sorted(data, key=lambda d: d["score"], reverse=True)

def chat(messages: List[Dict], max_tokens: int = 700, temperature: float = 0.2) -> str:
    payload = {"messages": messages, "max_tokens": max_tokens,
               "temperature": temperature}
    if MODEL_NAME:
        payload["model"] = MODEL_NAME
    headers = {}
    if OPENROUTER_API_KEY:
        headers["Authorization"] = f"Bearer {OPENROUTER_API_KEY}"
    resp = _post(CHAT_URL, payload, headers=headers)
    return resp["choices"][0]["message"]["content"]
