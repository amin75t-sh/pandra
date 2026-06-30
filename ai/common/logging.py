#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Lightweight logging + timing for the ai/ package.

Goal: see every outbound request (chat/embed/rerank) and every high-level step
(plan_roadmap, generate_lesson, rag query) with elapsed milliseconds, without
pulling in any dependency.

Config (env):
  AI_LOG_LEVEL   DEBUG|INFO|WARNING|ERROR   (default INFO)
  AI_LOG_FILE    path to also write logs to (default: stderr only)
  AI_LOG_BODY    1 to log request/response bodies (truncated)  (default 0)

Usage:
  from ai.common.logging import get_logger, step, timed
  log = get_logger(__name__)
  with step("plan_roadmap", user_request=req):   # logs start + done + ms
      ...
"""
import os, sys, time, json, logging
from contextlib import contextmanager
from functools import wraps

_LEVEL = os.environ.get("AI_LOG_LEVEL", "INFO").upper()
_LOG_FILE = os.environ.get("AI_LOG_FILE")
LOG_BODY = os.environ.get("AI_LOG_BODY", "0") in ("1", "true", "True", "yes")

_FMT = "%(asctime)s %(levelname)-5s [%(name)s] %(message)s"
_DATEFMT = "%H:%M:%S"

_configured = False

def _configure():
    global _configured
    if _configured:
        return
    root = logging.getLogger("ai")
    root.setLevel(getattr(logging, _LEVEL, logging.INFO))
    fmt = logging.Formatter(_FMT, datefmt=_DATEFMT)
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(fmt)
    root.addHandler(sh)
    if _LOG_FILE:
        fh = logging.FileHandler(_LOG_FILE, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    root.propagate = False
    _configured = True

def get_logger(name: str = "ai") -> logging.Logger:
    """Return a namespaced logger under the configured 'ai' root."""
    _configure()
    if not name.startswith("ai"):
        name = "ai." + name.split(".")[-1]
    return logging.getLogger(name)

def _short(value, limit: int = 300) -> str:
    """Compact, truncated repr for log fields (handles dicts/lists/str)."""
    try:
        s = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    except Exception:
        s = str(value)
    s = " ".join(s.split())
    return s if len(s) <= limit else s[:limit] + "…(%d chars)" % len(s)

def _kv(fields: dict) -> str:
    return " ".join(f"{k}={_short(v)}" for k, v in fields.items() if v is not None)

@contextmanager
def step(name: str, _logger: logging.Logger = None, **fields):
    """Log 'START name <fields>' then 'DONE name (NN.N ms)' / 'FAIL name'."""
    log = _logger or get_logger("ai.step")
    extra = _kv(fields)
    log.info("START %s%s", name, (" " + extra) if extra else "")
    t0 = time.perf_counter()
    try:
        yield
    except Exception as e:
        dt = (time.perf_counter() - t0) * 1000
        log.error("FAIL  %s (%.1f ms) %s: %s", name, dt, type(e).__name__, e)
        raise
    else:
        dt = (time.perf_counter() - t0) * 1000
        log.info("DONE  %s (%.1f ms)", name, dt)

def timed(name: str = None):
    """Decorator: time a function and log start/done/fail with elapsed ms."""
    def deco(fn):
        label = name or fn.__name__
        @wraps(fn)
        def wrapper(*args, **kwargs):
            with step(label):
                return fn(*args, **kwargs)
        return wrapper
    return deco
