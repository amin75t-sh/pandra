#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Sanitized telemetry for the AdaptiveLearning module.

Every event is a flat dict of IDs, durations, score bands, statuses, and
error codes — never a phone number, free-answer text, a prompt, or retrieved
textbook text. Callers pass explicit keyword fields (never a raw model/dict)
so a future field can't leak PII by accident.
"""
import json
import logging
from datetime import datetime, timezone
from typing import Any, Optional

log = logging.getLogger("adaptive_metrics")

_MAX_BUFFERED_EVENTS = 500


def _now() -> datetime:
    return datetime.now(timezone.utc)


def seconds_since(dt: datetime) -> float:
    """Seconds between `dt` and now — tolerates a naive `dt` (SQLite round-trips
    can drop tzinfo even though every model stamps UTC), treating it as UTC."""
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return (_now() - aware).total_seconds()


class AdaptiveMetrics:
    """Logs each event as a structured JSON line and keeps a small in-memory
    buffer so tests (and a future admin view) can inspect recent events
    without standing up a metrics backend."""

    def __init__(self) -> None:
        self._events: list[dict[str, Any]] = []

    def emit(self, name: str, **fields: Any) -> dict[str, Any]:
        event = {"event": name, "ts": _now().isoformat(), **fields}
        self._events.append(event)
        if len(self._events) > _MAX_BUFFERED_EVENTS:
            self._events.pop(0)
        log.info(json.dumps(event, ensure_ascii=False, default=str))
        return event

    def last(self, name: str) -> Optional[dict[str, Any]]:
        for event in reversed(self._events):
            if event["event"] == name:
                return event
        return None

    def clear(self) -> None:
        self._events.clear()


metrics = AdaptiveMetrics()
