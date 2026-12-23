#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Content-addressed baseline fingerprints and (later) offline evaluation.

T01 freezes the V1 semantic snapshot as `(collection, id, hash(text +
metadata))`. The fingerprint is order-independent and changes whenever any
text or metadata value changes, even if the document count is identical.
"""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

_SAFE_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SECRET_FIELD = re.compile(
    r"(KEY|SECRET|TOKEN|PASSWORD|PASSWD|DSN|URL|PHONE|WEBHOOK|CREDENTIAL)", re.I)

# Only these prefixes carry non-secret model/retrieval configuration.
_SAFE_PREFIXES = (
    "ROADMAP_", "TUTOR_RAG_", "TUTOR_MEMORY", "ADAPTIVE_", "PRIMARY_V2_",
    "RAG_", "EMBED_", "BM25_", "FINAL_EXAM_MODEL", "OTP_SENDER",
)


def validate_run_id(run_id: str) -> str:
    """A run id is a single safe path segment (no slashes, no '..')."""
    if not isinstance(run_id, str) or not _SAFE_RUN_ID.match(run_id) or ".." in run_id:
        raise ValueError(f"unsafe run_id: {run_id!r}")
    return run_id


def _canonical(value: Any) -> Any:
    """Make arbitrary metadata JSON-stable: dict keys sorted, sets sorted."""
    if isinstance(value, dict):
        return {str(k): _canonical(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (set, frozenset)):
        return sorted((_canonical(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False))
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value]
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return value.item()
        except Exception:  # noqa: BLE001
            return str(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _record_parts(record: Dict) -> tuple:
    collection = str(record.get("collection") or record.get("collection_name") or "")
    rid = str(record.get("id") or record.get("chunk_id") or record.get("unit_id") or "")
    text = record.get("text")
    if text is None:
        text = record.get("normalized_text")
    if text is None:
        text = record.get("document")
    if text is None:
        text = record.get("search_text")
    text = "" if text is None else str(text)
    meta = record.get("metadata")
    if meta is None:
        meta = record.get("meta")
    if meta is None:
        meta = {k: v for k, v in record.items()
                if k not in ("collection", "collection_name", "id", "chunk_id",
                             "unit_id", "text", "normalized_text", "document",
                             "search_text", "metadata", "meta")}
    payload = json.dumps(
        {"text": text, "metadata": _canonical(meta)},
        sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return collection, rid, hashlib.sha256(payload.encode("utf-8")).hexdigest()


def fingerprint(records: Iterable[Dict]) -> Dict:
    """Aggregate content fingerprint over `(collection, id, hash(text+meta))`.

    Returns count, overall sha256, per-collection counts and duplicate id count
    (an id repeated inside the same collection is ambiguous and must surface).
    """
    items: List[tuple] = []
    for record in records:
        items.append(_record_parts(record))
    items.sort(key=lambda t: (t[0], t[1], t[2]))
    joined = "\n".join(f"{c}\t{i}\t{h}" for c, i, h in items)
    total = hashlib.sha256(joined.encode("utf-8")).hexdigest()
    collections = Counter(c for c, _, _ in items)
    ids = Counter((c, i) for c, i, _ in items)
    duplicates = sum(v - 1 for v in ids.values() if v > 1)
    return {
        "count": len(items),
        "sha256": total,
        "collections": dict(sorted(collections.items())),
        "duplicate_ids": duplicates,
    }


def load_records(path: Path) -> List[Dict]:
    """Load snapshot records from JSONL or a JSON array / `{records:[...]}`."""
    path = Path(path)
    raw = path.read_text(encoding="utf-8")
    stripped = raw.strip()
    if not stripped:
        return []
    if stripped.startswith("[") or stripped.startswith("{"):
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, list):
            return [r for r in data if isinstance(r, dict)]
        if isinstance(data, dict):
            for key in ("records", "documents", "chunks"):
                if isinstance(data.get(key), list):
                    return [r for r in data[key] if isinstance(r, dict)]
    out: List[Dict] = []
    for line in raw.splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def safe_settings() -> Dict[str, Any]:
    """Non-secret, allow-listed configuration values for the baseline report."""
    values: Dict[str, Any] = {}
    try:
        from backend.app.config import settings
        dumped = settings.model_dump() if hasattr(settings, "model_dump") else dict(settings.__dict__)
    except Exception:  # noqa: BLE001 -- baseline must work without backend env
        dumped = {}
    for key, value in sorted(dumped.items()):
        if not key.startswith(_SAFE_PREFIXES):
            continue
        if _SECRET_FIELD.search(key):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            values[key] = value
    import os
    for key in ("EMBED_MODEL", "RERANK_MODEL", "RAG_RERANKER", "BM25_K1", "BM25_B"):
        if key in os.environ and not _SECRET_FIELD.search(key):
            values[key] = os.environ[key]
    return values


def load_v1_scenarios(path: Optional[Path] = None) -> List[Dict]:
    """The authored 90-scenario V1 guard fixture (30 per grade, 10 per major)."""
    if path is None:
        path = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "primary" / "v1_scenarios.json"
    return json.loads(Path(path).read_text(encoding="utf-8"))
