#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Thin clients for the self-hosted RAG services declared in .env:
  EMBED_URL   BGE-M3 dense embeddings (1024-dim)  [auth: EMBED_API_KEY]
  RERANK_URL  bge-reranker-base                   [no auth]
  CHAT_URL    OpenAI-compatible chat              [auth: CHAT_API_KEY]
Auth is optional per service: when the *_API_KEY is set it is sent as
`Authorization: Bearer <key>`, otherwise the request goes out unauthenticated
(self-hosted services that don't check tokens keep working untouched).
Uses only the std lib (urllib) so there are no deps.
"""
import os, json, time, itertools, urllib.request, urllib.error
import http.client
from typing import List, Dict, Optional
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

class AnswerIncomplete(RuntimeError):
    """An answer that did not end the way a finished answer ends (RAG-005).

    Raised instead of returning quietly, because each of these used to reach the
    caller as success and was saved as a complete (often `grounded`) answer.
    ``reason`` is a stable code for logs and tests. ``user_message`` is the only
    text meant for a learner — the provider's own error body can carry anything
    (upstream hostnames, key prefixes), so it never goes there.
    """

    USER_MESSAGE = "پاسخ کامل دریافت نشد. لطفاً دوباره تلاش کنید."

    def __init__(self, reason: str, detail: str = "", url=None):
        super().__init__(f"answer incomplete: {reason}" + (f" ({detail})" if detail else ""))
        self.reason = reason
        self.url = url
        self.user_message = self.USER_MESSAGE


class StreamIncomplete(AnswerIncomplete):
    """The streamed case: the connection closing before ``[DONE]``, a frame that
    is not JSON, the token budget (``length``), an error object on an HTTP 200, or
    no text at all. A subclass so one ``except AnswerIncomplete`` covers both
    transports."""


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
# Bearer token for CHAT_URL. OPENROUTER_API_KEY is the legacy name (still honored
# so existing ai/.env files keep working); CHAT_API_KEY wins when both are set.
CHAT_API_KEY = os.environ.get("CHAT_API_KEY") or os.environ.get("OPENROUTER_API_KEY")
# Embedding provider shape. Default "raw" = the self-hosted BGE-M3 service
# ({"embedding_type","sentences_1"} -> {"embeddings_1"}). Set EMBED_FORMAT=openai
# to talk to an OpenAI-compatible /v1/embeddings gateway (e.g. ArvanCloud):
# {"model","input"} -> {"data":[{"index","embedding"}]}, Bearer-authed. Both serve
# BGE-M3 @ 1024-dim L2-normalized, so stored vectors stay compatible either way.
EMBED_FORMAT = os.environ.get("EMBED_FORMAT", "raw").lower()
EMBED_MODEL = os.environ.get("EMBED_MODEL", "bge-m3")
EMBED_API_KEY = os.environ.get("EMBED_API_KEY")
# Kill-switch for the reranker (e.g. when the rerank service is down/slow):
# retrieval falls back to dense-only order. Any of 1/true/yes enables it.
RERANK_DISABLED = os.environ.get("RERANK_DISABLED", "").strip().lower() in {"1", "true", "yes"}
# Some gateways front reasoning models that spend the whole token budget on
# hidden chain-of-thought, leaving `content` empty. Set CHAT_REASONING_EFFORT
# (e.g. "none") to disable reasoning so the answer comes back directly. Omitted
# from the payload when unset, so non-reasoning providers are unaffected.
CHAT_REASONING_EFFORT = os.environ.get("CHAT_REASONING_EFFORT")
EMBED_DIM = 1024
# Jev (TypeSafe's decision model), the retrieval reranker: it returns a calibrated
# yes-probability per passage instead of generated text. Called on TypeSafe's own
# System One API. JEV_PROXY (http://host:port), when set, routes ONLY these
# requests through a proxy; embeddings and chat keep their direct routes.
JEV_URL = os.environ.get("JEV_URL", "https://api.typesafe.ai/v1/systemone")
JEV_MODEL = os.environ.get("JEV_MODEL", "jev-latest")
JEV_API_KEY = os.environ.get("JEV_API_KEY")
JEV_PROXY = os.environ.get("JEV_PROXY")
JEV_TIMEOUT = int(os.environ.get("JEV_TIMEOUT", "15"))


def reranker_available() -> bool:
    """Return whether the reranker is enabled in this process."""
    return not RERANK_DISABLED

# Transient upstream failures (self-hosted embed/rerank/chat services 500/502/503
# under load) are retried with backoff. 429 stays distinct (RateLimitError) and
# 4xx client errors are NOT retried — they won't fix themselves.
_RETRY_STATUS = {500, 502, 503, 504}
# Overridable so a test suite whose dummy URLs resolve to a host that RESETS the
# connection (rather than refusing it) doesn't pay four backoffs per call.
_MAX_ATTEMPTS = int(os.environ.get("RAG_HTTP_MAX_ATTEMPTS", "4"))

def _post(url: str, payload: dict, timeout=120, headers=None, proxy=None,
          attempts=None) -> dict:
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    body = json.dumps(payload).encode("utf-8")
    rid = next(_req_seq)
    log.info("HTTP req #%d POST %s (%d bytes)", rid, url, len(body))
    if LOG_BODY:
        log.debug("HTTP req #%d body: %s", rid, json.dumps(payload, ensure_ascii=False)[:1000])
    max_attempts = min(attempts, _MAX_ATTEMPTS) if attempts else _MAX_ATTEMPTS
    # A per-request proxy, so routing one provider through it never drags the
    # others (embeddings, chat) along the way a process-wide HTTPS_PROXY would.
    opener = (urllib.request.build_opener(
                  urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
              if proxy else None)
    t0 = time.perf_counter()
    for attempt in range(1, max_attempts + 1):
        req = urllib.request.Request(url, data=body, headers=hdrs, method="POST")
        try:
            with (opener.open(req, timeout=timeout) if opener
                  else urllib.request.urlopen(req, timeout=timeout)) as r:
                raw = r.read().decode("utf-8")
                status = r.status
            break
        except urllib.error.HTTPError as e:
            dt = (time.perf_counter() - t0) * 1000
            detail = ""
            try:
                detail = e.read().decode("utf-8")[:500]
            except Exception:
                pass
            log.error("HTTP req #%d FAILED %d (%.0f ms) attempt %d/%d %s :: %s",
                      rid, e.code, dt, attempt, max_attempts, url, detail)
            if e.code == 429:                   # rate limited -> distinct, surfaceable error
                raise RateLimitError(url=url) from e
            if e.code in _RETRY_STATUS and attempt < max_attempts:
                time.sleep(0.5 * 2 ** (attempt - 1))   # 0.5s, 1s, 2s backoff
                continue
            raise
        # ConnectionError covers http.client.RemoteDisconnected (a ConnectionResetError),
        # which urlopen raises unwrapped when a gateway drops the socket mid-request —
        # it is not a URLError, so it used to escape the retry loop and kill the run.
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            dt = (time.perf_counter() - t0) * 1000
            log.error("HTTP req #%d ERROR (%.0f ms) attempt %d/%d %s :: %s: %s",
                      rid, dt, attempt, max_attempts, url, type(e).__name__, e)
            if attempt < max_attempts:         # transient network blip -> retry
                time.sleep(0.5 * 2 ** (attempt - 1))
                continue
            raise
    dt = (time.perf_counter() - t0) * 1000
    log.info("HTTP req #%d -> %d (%.0f ms, %d bytes)", rid, status, dt, len(raw))
    if LOG_BODY:
        log.debug("HTTP req #%d resp: %s", rid, raw[:1000])
    # Some OpenAI-compatible gateways append an SSE terminator ("data: [DONE]")
    # even to non-streaming responses, so json.loads(raw) would raise "Extra
    # data". raw_decode parses just the leading JSON object and ignores the rest.
    body = raw.lstrip()
    if body.startswith("data:"):
        # ...and some routes (the gateway's ag/gemini-* ones) answer a
        # non-streaming request with SSE frames anyway. The body then starts with
        # "data:", raw_decode fails on character 0, and every chat() caller —
        # lesson, quiz, normalizer, subject router — sees a JSONDecodeError on a
        # perfectly good HTTP 200. Fold the frames back into the plain response
        # shape those callers expect.
        assembled = _completion_from_sse(body)
        if assembled is not None:
            log.info("HTTP req #%d: SSE body folded into a completion object", rid)
            return assembled
    obj, _ = json.JSONDecoder().raw_decode(body)
    return obj


def _completion_from_sse(body: str) -> Optional[dict]:
    """Rebuild a chat.completion object from `data:` frames, or None if the body
    holds no usable frame (so the caller can raise the original parse error).

    Accepts both streaming deltas (``choices[].delta.content``) and whole
    messages (``choices[].message.content``), since a gateway that streams
    unasked may send either.
    """
    parts, finish, usage, ident, model, seen = [], None, None, None, None, False
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            frame = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if not isinstance(frame, dict):
            continue
        seen = True
        ident = ident or frame.get("id")
        model = model or frame.get("model")
        usage = frame.get("usage") or usage
        for choice in frame.get("choices") or []:
            piece = ((choice.get("delta") or {}).get("content")
                     or (choice.get("message") or {}).get("content"))
            if piece:
                parts.append(piece)
            if choice.get("finish_reason"):
                finish = choice["finish_reason"]
    if not seen:
        return None
    content = "".join(parts)
    if not content:
        # Gemini-class routes spend most of the budget on hidden reasoning; an
        # empty join means the answer never arrived, which is worth saying out
        # loud rather than handing the caller an empty string to choke on.
        log.warning("SSE body carried no content (%d frames, finish_reason=%s)",
                    body.count("data:"), finish)
    return {"id": ident, "object": "chat.completion", "model": model,
            "choices": [{"index": 0, "finish_reason": finish,
                         "message": {"role": "assistant", "content": content}}],
            "usage": usage or {}}

def embed_texts(texts: List[str], batch: int = 32) -> List[List[float]]:
    """BGE-M3 dense embeddings. Batched to keep requests small. Speaks either the
    self-hosted "raw" shape or an OpenAI-compatible /v1/embeddings gateway,
    selected by EMBED_FORMAT."""
    log.info("embed: %d texts in %d batch(es)", len(texts), (len(texts) + batch - 1) // batch)
    out: List[List[float]] = []
    for i in range(0, len(texts), batch):
        chunk = texts[i:i + batch]
        if EMBED_FORMAT == "openai":
            headers = {"Authorization": f"Bearer {EMBED_API_KEY}"} if EMBED_API_KEY else None
            resp = _post(EMBED_URL, {"model": EMBED_MODEL, "input": chunk}, headers=headers)
            # keep provider order deterministic regardless of how data is returned
            rows = sorted(resp["data"], key=lambda d: d.get("index", 0))
            out.extend(r["embedding"] for r in rows)
        else:
            resp = _post(EMBED_URL, {"embedding_type": "dense", "sentences_1": chunk})
            out.extend(resp["embeddings_1"])
    return out

def decide(state, questions: Dict[str, Dict]) -> Dict[str, Dict]:
    """One Jev call: `questions` is {key: {type, instructions,
    criteria}}, the result is the response's `answers` ({key: {type, noul, ...}}).
    Raises when the key is missing or the call fails; callers fall back.

    Two attempts, not the usual four: this sits in the middle of a chat turn and
    has a fallback ranker, so a dead route should give up fast.
    """
    if not JEV_API_KEY:
        raise RuntimeError("JEV_API_KEY is not set")
    resp = _post(JEV_URL, {"model": JEV_MODEL, "state": state, "questions": questions},
                 timeout=JEV_TIMEOUT, proxy=JEV_PROXY, attempts=2,
                 headers={"Authorization": f"Bearer {JEV_API_KEY}"})
    answers = resp.get("answers")
    if not isinstance(answers, dict):
        raise ValueError(f"jev: response has no answers: {str(resp)[:200]!r}")
    return answers

def rerank(query: str, docs: List[str]) -> List[Dict]:
    """Return [{index, document, score}] sorted by score desc.

    When RERANK_DISABLED is set, skip the rerank service and pass candidates
    through in their incoming (dense-similarity) order with synthetic descending
    scores — a graceful dense-only fallback that keeps every caller's contract."""
    if RERANK_DISABLED:
        log.info("rerank: DISABLED -> dense-only passthrough (%d docs)", len(docs))
        return [{"index": i, "document": d, "score": 1.0 - i * 1e-6}
                for i, d in enumerate(docs)]
    log.info("rerank: %d docs", len(docs))
    resp = _post(RERANK_URL, {"query": query, "docs": docs})
    data = resp.get("data", [])
    return sorted(data, key=lambda d: d["score"], reverse=True)

def chat(messages: List[Dict], max_tokens: int = 700, temperature: float = 0.2,
         timeout: int = 120, stream: bool | None = None, strict: bool = False) -> str:
    """One completion, as text.

    ``strict=True`` checks that the answer actually finished: a ``finish_reason``
    of ``length``/``content_filter``, or no text at all, raises
    ``AnswerIncomplete`` instead of returning the fragment. Off by default — the
    JSON-producing callers (lesson, quiz, routers, planner) have their own parse
    and fallback paths — and turned on by the tutor's answer builders, whose
    output is saved and shown as the answer.
    """
    payload = {"messages": messages, "max_tokens": max_tokens,
               "temperature": temperature}
    if stream is not None:
        payload["stream"] = stream
    if MODEL_NAME:
        payload["model"] = MODEL_NAME
    if CHAT_REASONING_EFFORT:
        payload["reasoning_effort"] = CHAT_REASONING_EFFORT
    headers = {}
    if CHAT_API_KEY:
        headers["Authorization"] = f"Bearer {CHAT_API_KEY}"
    log.info("chat: model=%s msgs=%d max_tokens=%d temp=%s timeout=%s",
             MODEL_NAME or "default", len(messages), max_tokens, temperature, timeout)
    resp = _post(CHAT_URL, payload, headers=headers, timeout=timeout)
    choice = resp["choices"][0]
    content = choice["message"].get("content") or ""
    finish_reason = choice.get("finish_reason")
    if finish_reason in ("length", "content_filter") or not content.strip():
        reason = finish_reason if finish_reason in ("length", "content_filter") else "empty"
        (log.error if strict else log.warning)(
            "chat: answer INCOMPLETE (%s, %d chars)", reason, len(content))
        if strict:
            raise AnswerIncomplete(reason, url=CHAT_URL)
    usage = resp.get("usage") or {}
    if usage:
        log.info("chat: done tokens prompt=%s completion=%s total=%s reply_chars=%d",
                 usage.get("prompt_tokens"), usage.get("completion_tokens"),
                 usage.get("total_tokens"), len(content))
    return content


def chat_stream(messages: List[Dict], max_tokens: int = 700, temperature: float = 0.2,
                timeout: int = 120, strict: bool = True):
    """Yield content-string deltas from the chat model as they arrive.

    Uses the OpenAI-compatible SSE protocol (``stream: true``):
    ``data: {"choices":[{"delta":{"content":"..."}}]}`` chunks, terminated by
    ``data: [DONE]``. Raises RateLimitError on HTTP 429 just like ``chat()``.

    The caller is responsible for the transport (e.g. yielding into a FastAPI
    StreamingResponse) — this function stays transport-agnostic so it can be
    unit-tested with a fake urllib that yields canned SSE lines.

    Completion is checked, not assumed. A stream is finished when it ends with
    ``[DONE]`` or a ``finish_reason`` of ``stop``; anything else — a cut
    connection, a malformed frame, ``length``/``content_filter``, an error object,
    no text at all — raises ``StreamIncomplete`` AFTER the deltas already yielded,
    so the caller must not persist what it has collected as a finished answer.

    ``strict=False`` keeps the old tolerant behaviour (skip bad frames, return on
    a cut) for callers that deliberately salvage partial output; the breakage is
    still logged.
    """
    payload = {"messages": messages, "max_tokens": max_tokens,
               "temperature": temperature, "stream": True}
    if MODEL_NAME:
        payload["model"] = MODEL_NAME
    if CHAT_REASONING_EFFORT:
        payload["reasoning_effort"] = CHAT_REASONING_EFFORT
    hdrs = {"Content-Type": "application/json"}
    if CHAT_API_KEY:
        hdrs["Authorization"] = f"Bearer {CHAT_API_KEY}"
    body = json.dumps(payload).encode("utf-8")
    rid = next(_req_seq)
    log.info("HTTP req #%d POST(stream) %s (%d bytes)", rid, CHAT_URL, len(body))
    req = urllib.request.Request(CHAT_URL, data=body, headers=hdrs, method="POST")
    t0 = time.perf_counter()
    n_deltas = 0
    saw_done = False
    finish_reason = None
    problem = None          # (reason, detail) of the first breakage seen

    def _fail(reason, detail=""):
        dt_ = (time.perf_counter() - t0) * 1000
        log.error("HTTP req #%d stream INCOMPLETE (%.0f ms, %d deltas): %s %s",
                  rid, dt_, n_deltas, reason, detail[:200])
        if strict:
            raise StreamIncomplete(reason, detail[:200], url=CHAT_URL)

    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            for raw_line in r:
                line = raw_line.decode("utf-8", errors="replace").rstrip("\n\r")
                if not line.startswith("data:"):
                    continue            # SSE comments / keep-alives (": ...")
                data = line[len("data:"):].strip()
                if not data:
                    continue
                if data == "[DONE]":
                    saw_done = True
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    # A dropped frame is dropped words: never silently continue.
                    problem = problem or ("malformed_frame", data)
                    _fail("malformed_frame", data)
                    continue
                if isinstance(chunk, dict) and chunk.get("error"):
                    problem = problem or ("provider_error", json.dumps(chunk["error"])[:200])
                    _fail("provider_error", json.dumps(chunk["error"], ensure_ascii=False))
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                reason = choices[0].get("finish_reason")
                if reason:
                    finish_reason = reason
                delta = (choices[0].get("delta") or {}).get("content")
                if delta:
                    n_deltas += 1
                    yield delta
    except urllib.error.HTTPError as e:
        dt = (time.perf_counter() - t0) * 1000
        if e.code == 429:
            log.error("HTTP req #%d 429 (%.0f ms) %s", rid, dt, CHAT_URL)
            raise RateLimitError(url=CHAT_URL) from e
        log.error("HTTP req #%d FAILED %d (%.0f ms) %s", rid, e.code, dt, CHAT_URL)
        raise
    except http.client.IncompleteRead as e:
        # The body was cut mid-chunk. Not a URLError, so without this it reached
        # the route as an anonymous 500 with the exception text in the message.
        _fail("transport_cut", repr(e))
        return

    if finish_reason in ("length", "content_filter"):
        _fail(finish_reason)
    elif not saw_done and finish_reason != "stop":
        _fail("no_terminal_marker")
    elif n_deltas == 0 and problem is None:
        _fail("empty")
    dt = (time.perf_counter() - t0) * 1000
    log.info("HTTP req #%d -> stream done (%.0f ms, %d deltas, finish=%s)",
             rid, dt, n_deltas, finish_reason or ("[DONE]" if saw_done else "-"))
