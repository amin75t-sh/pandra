#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evaluate a Chroma-style metadata filter against one payload.

The dense channel hands its `where` to Chroma; the lexical channel (BM25) has to
apply the SAME filter in Python, or the two channels search different scopes and
fusion quietly mixes them. The old lexical check compared each top-level key for
equality, so any compound filter — `$and`, `$in` — matched nothing at all
(RAG-011).

Supported, matching Chroma's semantics: implicit AND across top-level keys,
`$and`, `$or`, and per-field `$eq`, `$ne`, `$in`, `$nin`. Anything else raises:
an operator this module does not understand must fail loudly, because failing
quietly is precisely the bug it replaces.
"""
from typing import Any, Dict, Optional

_FIELD_OPS = {
    "$eq": lambda v, arg: v == arg,
    "$ne": lambda v, arg: v != arg,
    "$in": lambda v, arg: v in arg,
    "$nin": lambda v, arg: v not in arg,
}


def _field(payload: Dict, key: str, cond: Any) -> bool:
    if key not in payload:
        # Chroma never matches a document on a key it does not carry, even $ne.
        return False
    value = payload[key]
    if not isinstance(cond, dict):
        return value == cond
    for op, arg in cond.items():
        fn = _FIELD_OPS.get(op)
        if fn is None:
            raise ValueError(f"unsupported where operator {op!r} on {key!r}")
        if not fn(value, arg):
            return False
    return True


def matches(payload: Dict, where: Optional[Dict]) -> bool:
    """Whether `payload` satisfies `where`. An empty/None filter matches all."""
    if not where:
        return True
    for key, cond in where.items():
        if key == "$and":
            if not all(matches(payload, sub) for sub in cond):
                return False
        elif key == "$or":
            if not any(matches(payload, sub) for sub in cond):
                return False
        elif key.startswith("$"):
            raise ValueError(f"unsupported where operator {key!r}")
        elif not _field(payload, key, cond):
            return False
    return True
