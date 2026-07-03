#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Thin clients for the self-hosted RAG services declared in .env:
  EMBED_URL   BGE-M3 dense embeddings (1024-dim)
  RERANK_URL  bge-reranker-base
  CHAT_URL    OpenAI-compatible chat (Qwen3.5-35B)
No API key required. Uses only the std lib (urllib) so there are no deps.
"""
import os, json, time, itertools, urllib.request, urllib.error
from typing import List, Dict
from ai.common.logging import get_logger, LOG_BODY
from ai.config.paths import ENV_FILE

log = get_logger("ai.rag.clients")
_req_seq = itertools.count(1)


class RateLimitError(RuntimeError):
    """Raised when the LLM/embedding provider returns HTTP 429 (rate limited).
    Callers surface this distinctly instead of treating it as 'no context'."""
    def __init__(self, message="LLM provider rate-limited (HTTP 429)", url=None):
        super().__init__(message)
        self.url = url

def _load_env(path=None):
    # ENV_FILE points at ai/.env regardless of cwd or where this module lives
    path = path or ENV_FILE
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
    body = json.dumps(payload).encode("utf-8")
    rid = next(_req_seq)
    log.info("HTTP req #%d POST %s (%d bytes)", rid, url, len(body))
    if LOG_BODY:
        log.debug("HTTP req #%d body: %s", rid, json.dumps(payload, ensure_ascii=False)[:1000])
    req = urllib.request.Request(url, data=body, headers=hdrs, method="POST")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
            status = r.status
    except urllib.error.HTTPError as e:
        dt = (time.perf_counter() - t0) * 1000
        detail = ""
        try:
            detail = e.read().decode("utf-8")[:500]
        except Exception:
            pass
        log.error("HTTP req #%d FAILED %d (%.0f ms) %s :: %s", rid, e.code, dt, url, detail)
        if e.code == 429:                       # rate limited -> distinct, surfaceable error
            raise RateLimitError(url=url) from e
        raise
    except Exception as e:
        dt = (time.perf_counter() - t0) * 1000
        log.error("HTTP req #%d ERROR (%.0f ms) %s :: %s: %s",
                  rid, dt, url, type(e).__name__, e)
        raise
    dt = (time.perf_counter() - t0) * 1000
    log.info("HTTP req #%d -> %d (%.0f ms, %d bytes)", rid, status, dt, len(raw))
    if LOG_BODY:
        log.debug("HTTP req #%d resp: %s", rid, raw[:1000])
    return json.loads(raw)

def embed_texts(texts: List[str], batch: int = 32) -> List[List[float]]:
    """BGE-M3 dense embeddings. Batched to keep requests small."""
    log.info("embed: %d texts in %d batch(es)", len(texts), (len(texts) + batch - 1) // batch)
    out: List[List[float]] = []
    for i in range(0, len(texts), batch):
        chunk = texts[i:i + batch]
        resp = _post(EMBED_URL, {"embedding_type": "dense", "sentences_1": chunk})
        out.extend(resp["embeddings_1"])
    return out

def rerank(query: str, docs: List[str]) -> List[Dict]:
    """Return [{index, document, score}] sorted by score desc."""
    log.info("rerank: %d docs", len(docs))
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
    log.info("chat: model=%s msgs=%d max_tokens=%d temp=%s",
             MODEL_NAME or "default", len(messages), max_tokens, temperature)
    resp = _post(CHAT_URL, payload, headers=headers)
    content = resp["choices"][0]["message"]["content"]
    usage = resp.get("usage") or {}
    if usage:
        log.info("chat: done tokens prompt=%s completion=%s total=%s reply_chars=%d",
                 usage.get("prompt_tokens"), usage.get("completion_tokens"),
                 usage.get("total_tokens"), len(content))
    return content
