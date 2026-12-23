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


# ---------------------------------------------------------------------------
# T08 — evaluation metrics, split isolation and gates
# ---------------------------------------------------------------------------
from dataclasses import dataclass, field  # noqa: E402
from typing import Tuple  # noqa: E402

_PRIMARY_GRADES = {"3", "4", "5", "6"}
_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه", "‌": " "})


def _book_code(value) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.startswith("primary_1405_"):
        return text.rsplit("_", 1)[-1]
    if "_" in text and text.split("_")[-1].isdigit():
        return text.split("_")[-1]
    return text


def _fold(value) -> str:
    return " ".join(str(value or "").translate(_FOLD).split())


def _ratio(num: int, den: int) -> Optional[float]:
    if den <= 0:
        return None
    return num / den


def _hit_matches_span(hit: Dict, span: Dict) -> bool:
    if not isinstance(hit, dict) or not isinstance(span, dict):
        return False
    for key in ("book_code", "book_id"):
        if span.get(key):
            hit_book = hit.get(key) or hit.get("book_id") or hit.get("book_code")
            if _book_code(hit_book) != _book_code(span.get(key)):
                return False
    if span.get("printed_page") is not None:
        if hit.get("printed_page") != span.get("printed_page"):
            return False
    if span.get("pdf_page") is not None:
        if hit.get("pdf_page") != span.get("pdf_page"):
            return False
    if span.get("section"):
        if _fold(hit.get("section")) != _fold(span.get("section")):
            return False
    if span.get("exercise_no") is not None:
        if str(hit.get("exercise_no")) != str(span.get("exercise_no")):
            return False
    if span.get("part") is not None:
        if str(hit.get("part")) != str(span.get("part")):
            return False
    return True


def _matches_acceptance(hit: Dict, case: Dict) -> bool:
    spans = case.get("accepted_spans") or []
    return any(_hit_matches_span(hit, span) for span in spans)


def _is_child_hit(hit: Dict) -> bool:
    if not isinstance(hit, dict):
        return False
    if hit.get("role") in ("parent", "section"):
        return False
    if hit.get("kind") == "section":
        return False
    return True


def _is_exact_case(case: Dict) -> bool:
    if "exact" in case:
        return bool(case["exact"])
    kind = str(case.get("kind") or "").lower()
    channel = str(case.get("channel") or "").lower()
    if kind in ("topical", "visual_text", "negative") or channel == "topical":
        return False
    return True


def validate_cases(cases: List[Dict]) -> None:
    """Reject tuning/acceptance overlap by whole lesson or repeated prompt."""
    lesson_splits: Dict[str, set] = {}
    prompt_splits: Dict[str, set] = {}
    for case in cases:
        if not isinstance(case, dict):
            continue
        split = str(case.get("split") or "acceptance")
        lesson_key = case.get("lesson_key")
        if lesson_key:
            lesson_splits.setdefault(str(lesson_key), set()).add(split)
        prompt = _fold(case.get("prompt"))
        if prompt:
            prompt_splits.setdefault(prompt, set()).add(split)
    overlaps = sorted(k for k, v in lesson_splits.items() if len(v) > 1)
    if overlaps:
        raise ValueError(f"lesson split overlap between tune/acceptance: {overlaps[:5]}")
    dup_prompts = sorted(k for k, v in prompt_splits.items() if len(v) > 1)
    if dup_prompts:
        raise ValueError(f"prompt repeated across splits: {dup_prompts[:3]}")


@dataclass
class Metrics:
    total_cases: int = 0
    answerable_cases: int = 0
    negative_cases: int = 0
    top5_hits: int = 0
    top5_before_parent: Optional[float] = None
    exact_cases: int = 0
    exact_hits: int = 0
    exact_first: Optional[float] = None
    visual_cases: int = 0
    visual_hits: int = 0
    visual_accuracy: Optional[float] = None
    required_figure_missing: int = 0
    answers_accepted: int = 0
    answer_ok_rate: Optional[float] = None
    empty_answers: int = 0
    negatives_ok: int = 0
    negative_ok_rate: Optional[float] = None
    cross_scope_hits: int = 0
    cross_level_hits: int = 0
    parent_only_hits: int = 0
    missing_results: int = 0
    baseline_missing: bool = True
    baseline: Optional[Dict] = None
    per_grade: Dict[str, Dict] = field(default_factory=dict)
    per_book: Dict[str, Dict] = field(default_factory=dict)
    failures: List[Dict] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "total_cases": self.total_cases,
            "answerable_cases": self.answerable_cases,
            "negative_cases": self.negative_cases,
            "top5_hits": self.top5_hits,
            "top5_before_parent": self.top5_before_parent,
            "exact_cases": self.exact_cases,
            "exact_hits": self.exact_hits,
            "exact_first": self.exact_first,
            "visual_cases": self.visual_cases,
            "visual_hits": self.visual_hits,
            "visual_accuracy": self.visual_accuracy,
            "required_figure_missing": self.required_figure_missing,
            "answers_accepted": self.answers_accepted,
            "answer_ok_rate": self.answer_ok_rate,
            "empty_answers": self.empty_answers,
            "negatives_ok": self.negatives_ok,
            "negative_ok_rate": self.negative_ok_rate,
            "cross_scope_hits": self.cross_scope_hits,
            "cross_level_hits": self.cross_level_hits,
            "parent_only_hits": self.parent_only_hits,
            "missing_results": self.missing_results,
            "baseline_missing": self.baseline_missing,
            "baseline": self.baseline,
            "per_grade": self.per_grade,
            "per_book": self.per_book,
            "failures": self.failures,
        }


def score(cases: Iterable[Dict], results: Iterable[Dict], *,
          baseline: Optional[Dict] = None) -> Metrics:
    """Score retrieval/answer results against authored cases (Hit@5 etc.)."""
    cases = [c for c in cases]
    validate_cases(cases)
    result_map = {str(r.get("case_id")): r for r in results if isinstance(r, dict)}
    metrics = Metrics(total_cases=len(cases))
    metrics.baseline_missing = baseline is None or bool(
        isinstance(baseline, dict) and baseline.get("missing"))
    metrics.baseline = baseline

    groups: Dict[str, Dict] = {"per_grade": {}, "per_book": {}}

    def _bump(bucket_key: str, key: str, field_name: str, value: int = 1):
        bucket = groups[bucket_key].setdefault(key, {
            "total": 0, "answerable": 0, "top5_hits": 0, "exact_cases": 0,
            "exact_hits": 0, "visual_cases": 0, "visual_hits": 0,
        })
        bucket[field_name] += value

    for case in cases:
        cid = str(case.get("case_id"))
        grade = str(case.get("grade") or "")
        book = str(case.get("book_code") or "")
        expected = str(case.get("expected_action") or "answer")
        answerable = expected == "answer"
        result = result_map.get(cid)
        _bump("per_grade", grade, "total")
        _bump("per_book", book, "total")
        if answerable:
            metrics.answerable_cases += 1
            _bump("per_grade", grade, "answerable")
            _bump("per_book", book, "answerable")
        else:
            metrics.negative_cases += 1

        if result is None:
            metrics.missing_results += 1
            metrics.failures.append({"case_id": cid, "reason": "missing_result"})
            if answerable:
                metrics.failures.append({"case_id": cid, "reason": "empty_retrieval"})
            continue

        hits = [h for h in (result.get("hits") or []) if isinstance(h, dict)]
        context = [c for c in (result.get("context") or []) if isinstance(c, dict)]
        action = result.get("action")

        # forbidden/out-of-level scope contamination (G0)
        forbidden = {_book_code(x) for x in (case.get("forbidden_scopes") or [])}
        for hit in hits + [c for c in context if c.get("role") != "figure"]:
            hit_book = hit.get("book_id") or hit.get("book_code") or hit.get("book")
            hit_code = _book_code(hit_book)
            hit_grade = str(hit.get("grade") or "")
            if hit_code and hit_code in forbidden:
                metrics.cross_scope_hits += 1
                metrics.failures.append({"case_id": cid, "reason": "cross_scope_hit",
                                         "book": hit_code})
            if hit_grade and hit_grade not in _PRIMARY_GRADES:
                metrics.cross_level_hits += 1
                metrics.failures.append({"case_id": cid, "reason": "cross_level_hit",
                                         "grade": hit_grade})
            elif hit_book and str(hit_book).startswith(("shimi_", "riazi_", "physics_",
                                                         "biology_", "farsi_", "arabic_")) \
                    and not str(hit_book).startswith("primary_1405_"):
                metrics.cross_level_hits += 1
                metrics.failures.append({"case_id": cid, "reason": "cross_level_hit",
                                         "book": str(hit_book)})
            if answerable and hit_grade and grade and hit_grade != grade:
                metrics.cross_scope_hits += 1
                metrics.failures.append({"case_id": cid, "reason": "cross_grade_hit",
                                         "grade": hit_grade})
            if answerable and hit_code and book and hit_code != book and hit_code not in forbidden:
                metrics.cross_scope_hits += 1
                metrics.failures.append({"case_id": cid, "reason": "wrong_book_hit",
                                         "book": hit_code})

        if not answerable:
            if action == expected:
                metrics.negatives_ok += 1
            else:
                metrics.failures.append({"case_id": cid, "reason": "negative_wrong_action",
                                         "action": action, "expected": expected})
            continue

        children = [h for h in hits if _is_child_hit(h)][:5]
        top5_ok = any(_matches_acceptance(h, case) for h in children)
        if top5_ok:
            metrics.top5_hits += 1
            _bump("per_grade", grade, "top5_hits")
            _bump("per_book", book, "top5_hits")
        else:
            parent_match = any(
                c.get("role") == "parent" and _matches_acceptance(c, case) for c in context)
            if parent_match:
                metrics.parent_only_hits += 1
            metrics.failures.append({"case_id": cid, "reason": "top5_miss",
                                     "parent_match": parent_match})

        # exact first choice (exact requests only)
        if _is_exact_case(case):
            metrics.exact_cases += 1
            _bump("per_grade", grade, "exact_cases")
            _bump("per_book", book, "exact_cases")
            first_ok = bool(children) and _matches_acceptance(children[0], case)
            if first_ok:
                metrics.exact_hits += 1
                _bump("per_grade", grade, "exact_hits")
                _bump("per_book", book, "exact_hits")
            else:
                metrics.failures.append({"case_id": cid, "reason": "exact_first_miss"})

        # visual references
        required = [str(f) for f in (case.get("required_figures") or [])]
        if required:
            metrics.visual_cases += 1
            _bump("per_grade", grade, "visual_cases")
            _bump("per_book", book, "visual_cases")
            visible = {str(f) for f in (result.get("visible_figures") or [])}
            for hit in hits:
                visible.update(str(f) for f in (hit.get("figure_ids") or []))
            for entry in context:
                if entry.get("role") == "figure" and entry.get("figure_id"):
                    visible.add(str(entry["figure_id"]))
            if set(required) <= visible:
                metrics.visual_hits += 1
                _bump("per_grade", grade, "visual_hits")
                _bump("per_book", book, "visual_hits")
            else:
                metrics.required_figure_missing += 1
                metrics.failures.append({"case_id": cid, "reason": "missing_required_figure",
                                         "missing": sorted(set(required) - visible)})

        # answer quality / empty answer
        if "answer" in result:
            answer = str(result.get("answer") or "").strip()
            if not answer:
                metrics.empty_answers += 1
                metrics.failures.append({"case_id": cid, "reason": "empty_answer"})
            ok = result.get("answer_accepted", result.get("answer_ok"))
            if ok is not None:
                metrics.answers_accepted += int(bool(ok and answer))
        elif result.get("answer_accepted") is not None:
            if result.get("answer_accepted"):
                metrics.answers_accepted += 1

    metrics.top5_before_parent = _ratio(metrics.top5_hits, metrics.answerable_cases)
    metrics.exact_first = _ratio(metrics.exact_hits, metrics.exact_cases)
    metrics.visual_accuracy = _ratio(metrics.visual_hits, metrics.visual_cases)
    metrics.negative_ok_rate = _ratio(metrics.negatives_ok, metrics.negative_cases)
    answer_evaluated = metrics.empty_answers > 0 or any(
        isinstance(r, dict) and (r.get("answer_accepted") is not None
                                or r.get("answer_ok") is not None)
        for r in result_map.values())
    metrics.answer_ok_rate = _ratio(metrics.answers_accepted, metrics.answerable_cases) \
        if answer_evaluated else None

    for bucket_name, bucket in groups.items():
        out = {}
        for key, counts in sorted(bucket.items()):
            out[key] = {
                **counts,
                "top5_rate": _ratio(counts["top5_hits"], counts["answerable"]),
                "exact_rate": _ratio(counts["exact_hits"], counts["exact_cases"]),
                "visual_rate": _ratio(counts["visual_hits"], counts["visual_cases"]),
            }
        setattr(metrics, bucket_name, out)
    return metrics


def gate(metrics, baseline: Optional[Dict] = None) -> bool:
    """G0–G3 gate: fail closed on contamination, missing baseline or regressions."""
    if metrics is None:
        return False
    if isinstance(metrics, dict):
        data = metrics
    else:
        data = metrics.to_dict() if hasattr(metrics, "to_dict") else vars(metrics)
    baseline_present = baseline is not None and not (isinstance(baseline, dict)
                                                     and baseline.get("missing"))
    if data.get("baseline_missing", True) and not baseline_present:
        return False
    if data.get("answerable_cases", 0) <= 0:
        return False
    if data.get("cross_scope_hits", 0) > 0 or data.get("cross_level_hits", 0) > 0:
        return False
    if data.get("required_figure_missing", 0) > 0:
        return False
    top5 = data.get("top5_before_parent")
    if top5 is None or top5 < 0.90 - 1e-9:
        return False
    if data.get("exact_cases", 0) > 0:
        exact = data.get("exact_first")
        if exact is None or exact < 0.95 - 1e-9:
            return False
    if data.get("visual_cases", 0) > 0:
        vis = data.get("visual_accuracy")
        if vis is None or vis < 0.95 - 1e-9:
            return False
    if data.get("empty_answers", 0) > 0:
        return False
    ans = data.get("answer_ok_rate")
    if ans is not None and ans < 0.90 - 1e-9:
        return False
    if data.get("negative_cases", 0) > 0:
        neg = data.get("negative_ok_rate")
        if neg is None or neg < 1.0 - 1e-9:
            return False
    return True


def split_cases(cases: Iterable[Dict], split: str) -> List[Dict]:
    return [c for c in cases if str(c.get("split") or "acceptance") == split]
