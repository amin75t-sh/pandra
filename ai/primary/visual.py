#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Visual regions, selective OCR, cost estimate and content-addressed cache.

Offline by default: budget=0 means no provider call is ever made. Paid OCR
requires an explicit provider and a positive request budget; every paid result
is cached by (file hash, page/region, model, prompt version, settings) so a
replay over unchanged input makes zero new calls.
"""
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from ai.primary.quality import ocr_text_failure_reasons
from ai.primary.units import compute_content_hash

PROMPT_VERSION = "primary_ocr_v1"
OCR_TRIGGER_REASONS = frozenset({
    "broken_fraction", "duplicated_glyphs", "low_text",
    "multi_column_ambiguous", "image_only",
})
DEFAULT_OCR_MIN_CONFIDENCE = 0.75

_MEMORY_CACHE: Dict[str, Dict] = {}


class BudgetExhausted(Exception):
    """Raised before a real provider send when the shared request budget is spent."""


class RequestBudget:
    """Thread-safe shared request budget for one OCR run.

    Every real provider send (including retries, page splits, auto half
    fallback and figure processing) must acquire one unit before it happens.
    Cache hits never acquire. The counter is protected by a lock so parallel
    workers share one hard ceiling.
    """
    def __init__(self, limit: int):
        import threading
        self.limit = max(0, int(limit or 0))
        self._lock = threading.Lock()
        self._spent = 0

    @property
    def spent(self) -> int:
        with self._lock:
            return self._spent

    @property
    def remaining(self) -> int:
        with self._lock:
            return max(0, self.limit - self._spent)

    def try_acquire(self, n: int = 1) -> bool:
        n = max(1, int(n))
        with self._lock:
            if self._spent + n > self.limit:
                return False
            self._spent += n
            return True

    def acquire(self, n: int = 1) -> None:
        if not self.try_acquire(n):
            raise BudgetExhausted("OCR request budget exhausted")


def _provider_budget(provider, local_budget: int) -> Tuple[RequestBudget, bool]:
    """Return (budget, provider_manages_reservation)."""
    shared = getattr(provider, "budget", None) if provider is not None else None
    if isinstance(shared, RequestBudget):
        return shared, bool(getattr(provider, "manages_budget", False))
    return RequestBudget(max(0, int(local_budget or 0))), False


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _set(obj, key, value):
    if isinstance(obj, dict):
        obj[key] = value
    else:
        setattr(obj, key, value)


def _clamp_bbox(bbox) -> List[float]:
    vals = [float(v) for v in (bbox or [0.0, 0.0, 1.0, 1.0])]
    if len(vals) != 4:
        return [0.0, 0.0, 1.0, 1.0]
    x0, y0, x1, y1 = vals
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    return [max(0.0, min(1.0, x0)), max(0.0, min(1.0, y0)),
            max(0.0, min(1.0, x1)), max(0.0, min(1.0, y1))]


def _unit_spans_on_page(unit, pdf_page: int) -> List[Dict]:
    return [s for s in (_get(unit, "spans") or []) if s.get("pdf_page") == pdf_page]


def _unit_bbox_on_page(unit, pdf_page: int) -> Optional[List[float]]:
    spans = _unit_spans_on_page(unit, pdf_page)
    if not spans:
        return None
    xs0 = [s["bbox"][0] for s in spans]
    ys0 = [s["bbox"][1] for s in spans]
    xs1 = [s["bbox"][2] for s in spans]
    ys1 = [s["bbox"][3] for s in spans]
    return [min(xs0), min(ys0), max(xs1), max(ys1)]


def _unit_bbox_provenance(unit, pdf_page: int) -> str:
    spans = _unit_spans_on_page(unit, pdf_page)
    if not spans:
        if str(_get(unit, "bbox_provenance") or "real") != "real":
            return str(_get(unit, "bbox_provenance"))
        return "missing"
    if str(_get(unit, "bbox_provenance") or "") == "estimated":
        return "estimated"
    if any(str(s.get("bbox_provenance") or "real") != "real" for s in spans):
        return str(next((s.get("bbox_provenance") for s in spans
                         if s.get("bbox_provenance") not in (None, "real")), "estimated"))
    return "real"


def _bbox_gap(unit_bbox: List[float], fig_bbox: List[float]) -> float:
    ux0, uy0, ux1, uy1 = unit_bbox
    fx0, fy0, fx1, fy1 = fig_bbox
    # horizontal distance between intervals
    dx = 0.0
    if ux1 < fx0:
        dx = fx0 - ux1
    elif fx1 < ux0:
        dx = ux0 - fx1
    # vertical: prefer the unit above the figure (question then its figure)
    if uy1 <= fy0:
        vertical = fy0 - uy1
    elif fy1 <= uy0:
        vertical = (uy0 - fy1) * 1.6
    else:
        vertical = max(0.0, uy0 - fy0) * 0.2
    return vertical + dx * 0.6


def _link_figures(page, units: List, figure_records: List[Dict]) -> List[Dict]:
    page_no = int(_get(page, "pdf_page"))
    on_page = []
    for unit in units:
        bbox = _unit_bbox_on_page(unit, page_no)
        if bbox is not None:
            on_page.append((unit, bbox))
    # Questions/activities own their figures; a section parent is only a
    # fallback when the page has no child unit at all.
    child_on_page = [(u, b) for u, b in on_page if _get(u, "kind") != "section"]
    if child_on_page:
        on_page = child_on_page
    for fig in figure_records:
        if fig["pdf_page"] != page_no:
            continue
        linked = []
        explicit = fig.get("related_unit_ids")
        if explicit:
            for uid in explicit:
                if any(_get(u, "unit_id") == uid for u, _ in on_page):
                    linked.append(uid)
        if not linked and on_page:
            fig_prov = str(fig.get("bbox_provenance") or "real")
            scored = []
            if fig_prov == "real":
                for unit, ubb in on_page:
                    if _unit_bbox_provenance(unit, page_no) != "real":
                        continue
                    scored.append((_bbox_gap(ubb, fig["bbox"]),
                                   _get(unit, "sequence", 0), _get(unit, "unit_id")))
                scored.sort(key=lambda t: (t[0], t[1]))
            if scored and scored[0][0] <= 0.45:
                if (len(scored) > 1 and scored[1][0] - scored[0][0] <= 0.02
                        and scored[1][2] != scored[0][2]):
                    fig["review_status"] = "needs_review"
                    fig["review_reason"] = "ambiguous_figure_link"
                else:
                    linked.append(scored[0][2])
            elif fig_prov != "real" and any(
                    _unit_bbox_provenance(u, page_no) == "estimated" for u, _ in on_page):
                fig["review_status"] = "needs_review"
                fig["review_reason"] = "estimated_bbox_no_definite_link"
        fig["unit_ids"] = sorted(set(linked))
        if not linked:
            fig["review_status"] = "needs_review"
            if not fig.get("review_reason"):
                fig["review_reason"] = "unassigned_figure"
        for uid in fig["unit_ids"]:
            for unit, _ in on_page:
                if _get(unit, "unit_id") == uid:
                    existing = list(_get(unit, "figure_ids") or [])
                    if fig["figure_id"] not in existing:
                        existing.append(fig["figure_id"])
                        _set(unit, "figure_ids", sorted(existing))
                        if hasattr(unit, "to_dict"):
                            unit.content_hash = compute_content_hash(
                                raw_text=unit.raw_text, figure_ids=unit.figure_ids,
                                parent_id=unit.parent_id, kind=unit.kind,
                                exercise_no=unit.exercise_no, part=unit.part,
                                spans=unit.spans)
    return figure_records


def extract_figures(page, units: List, provider=None, budget: int = 0,
                    prompt_version: str = PROMPT_VERSION) -> Tuple[List[Dict], int]:
    """Find figure blocks on the page and bind them to nearby units."""
    book_id = _get(page, "book_id")
    page_no = int(_get(page, "pdf_page"))
    printed = _get(page, "printed_page")
    records: List[Dict] = []
    ordinal = 0
    has_text = any(isinstance(b, dict) and b.get("kind") == "text" and (b.get("text") or "").strip()
                   for b in (_get(page, "blocks") or []))
    seen_boxes = set()
    for block in (_get(page, "blocks") or []):
        if not isinstance(block, dict):
            continue
        if block.get("kind") not in ("image", "figure"):
            continue
        bbox = _clamp_bbox(block.get("bbox"))
        width = bbox[2] - bbox[0]
        height = bbox[3] - bbox[1]
        area = width * height
        # Skip tiny decorative icons, hairline strokes and full-page backgrounds
        # on pages that already have a usable text layer.
        if area < 0.008 or width < 0.025 or height < 0.025:
            continue
        if has_text and area > 0.85 and _get(page, "status") != "review":
            continue
        raw_bbox = block.get("bbox")
        bbox_valid = (isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) == 4
                      and all(isinstance(v, (int, float)) for v in raw_bbox))
        bbox_prov = (block.get("bbox_provenance")
                     or ("real" if bbox_valid else "missing"))
        box_key = tuple(round(v, 3) for v in bbox)
        if box_key in seen_boxes:
            continue
        seen_boxes.add(box_key)
        ordinal += 1
        figure_id = block.get("figure_id") or block.get("label") or block.get("id")
        if not figure_id:
            figure_id = f"{book_id}_{page_no}_fig_{ordinal:02d}"
        records.append({
            "figure_id": str(figure_id),
            "book_id": book_id,
            "pdf_page": page_no,
            "printed_page": printed,
            "bbox": _clamp_bbox(block.get("bbox")),
            "bbox_provenance": bbox_prov,
            "kind": block.get("figure_kind") or "figure",
            "caption": block.get("caption") or "",
            "description": block.get("description") or "",
            "unit_ids": [],
            "related_unit_ids": block.get("related_unit_ids") or [],
            "method": block.get("method") or "layout",
            "confidence": block.get("confidence", 1.0),
            "source_sha256": _get(page, "source_sha256") or "",
            "review_status": "auto",
            "review_reason": None,
        })
    calls = 0
    # Optional provider-assisted identification when layout had no figure ids.
    if provider is not None and budget > 0 and hasattr(provider, "identify_figures") \
            and any(not b.get("figure_id") for b in (_get(page, "blocks") or [])
                    if isinstance(b, dict) and b.get("kind") in ("image", "figure")):
        pb = getattr(provider, "budget", None)
        manages = bool(getattr(provider, "manages_budget", False))
        if isinstance(pb, RequestBudget) and not manages:
            if not pb.try_acquire(1):
                raise BudgetExhausted("OCR request budget exhausted")
        try:
            identified = provider.identify_figures(page) or []
            calls += 1
            by_id = {str(i.get("figure_id")): i for i in identified if isinstance(i, dict)}
            for rec in records:
                if rec["figure_id"] in by_id:
                    info = by_id[rec["figure_id"]]
                    rec["description"] = info.get("description") or rec["description"]
                    rec["kind"] = info.get("kind") or rec["kind"]
        except Exception:  # noqa: BLE001 -- identification is best-effort
            pass
    return _link_figures(page, units, records), calls


def select_ocr_regions(page, units: List) -> List[Dict]:
    """Pick the narrowest OCR regions needed, based on evidence not image count."""
    reasons = set(_get(page, "reasons") or [])
    status = _get(page, "status")
    method = _get(page, "method")
    triggered: List[str] = []
    if "image_only" in reasons:
        triggered.append("image_only")
    for reason in sorted(OCR_TRIGGER_REASONS):
        if reason in reasons and reason not in triggered:
            triggered.append(reason)
    if not triggered and status in ("review", "error"):
        triggered.append("page_review")
    if not triggered:
        return []
    # an extraction method name alone never decides OCR ("text_pdf" vs "ocr").
    # A review-triggered page is OCR'd as the whole page so the transcription can
    # replace the broken text layer for downstream segmentation.
    page_no = int(_get(page, "pdf_page"))
    bbox = [0.0, 0.0, 1.0, 1.0]
    scope = "page"
    return [{
        "region_id": f"{_get(page, 'book_id')}_{page_no}_p1",
        "book_id": _get(page, "book_id"),
        "pdf_page": page_no,
        "printed_page": _get(page, "printed_page"),
        "bbox": _clamp_bbox(bbox),
        "scope": scope,
        "reasons": triggered,
        "method": method,
    }]


def _cache_key(page, region: Dict, provider, prompt_version: str) -> str:
    payload = {
        "source_sha256": _get(page, "source_sha256") or "",
        "book_id": _get(page, "book_id"),
        "pdf_page": int(_get(page, "pdf_page")),
        "bbox": [round(float(v), 4) for v in region["bbox"]],
        "provider": getattr(provider, "name", type(provider).__name__ if provider else "none"),
        "model": getattr(provider, "model", ""),
        "prompt_version": prompt_version,
        "settings": "ocr-min-conf=0.75",
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _read_cache(key: str, cache_dir: Optional[Path]) -> Optional[Dict]:
    if cache_dir is not None:
        path = Path(cache_dir) / f"{key}.json"
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                return None
        return None
    return _MEMORY_CACHE.get(key)


def _write_cache(key: str, payload: Dict, cache_dir: Optional[Path]) -> None:
    if cache_dir is not None:
        directory = Path(cache_dir)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{key}.json"
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    else:
        _MEMORY_CACHE[key] = payload


def _call_ocr(provider, page, region: Dict, prompt_version: str) -> Dict:
    fn = getattr(provider, "read_region", None)
    if fn is None:
        raise AttributeError("provider has no read_region")
    try:
        result = fn(page, region, prompt_version=prompt_version)
    except TypeError:
        result = fn(page, region)
    if not isinstance(result, dict):
        raise ValueError("provider must return a dict")
    return result


@dataclass
class ReviewResult:
    book_id: str
    pdf_page: int
    figures: List[Dict] = field(default_factory=list)
    regions: List[Dict] = field(default_factory=list)
    failures: List[Dict] = field(default_factory=list)
    review_items: List[Dict] = field(default_factory=list)
    provider_calls: int = 0
    cache_hits: int = 0
    retries: int = 0
    estimated_cost: Optional[float] = None
    status: str = "ok"
    complete: bool = True

    def to_dict(self) -> Dict:
        return {
            "book_id": self.book_id, "pdf_page": self.pdf_page,
            "figures": self.figures, "regions": self.regions,
            "failures": self.failures, "review_items": self.review_items,
            "provider_calls": self.provider_calls, "cache_hits": self.cache_hits,
            "retries": self.retries, "estimated_cost": self.estimated_cost,
            "status": self.status, "complete": self.complete,
        }


def review_regions(page, units: List, provider, budget: int = 0, *,
                   cache_dir=None, prompt_version: str = PROMPT_VERSION) -> ReviewResult:
    """Bind figures and run selective OCR for one page within `budget` calls."""
    budget = max(0, int(budget or 0))
    cache_path = Path(cache_dir) if cache_dir is not None else None
    req_budget, provider_managed = _provider_budget(provider, budget)
    effective_budget = req_budget.remaining if provider_managed else budget
    figures, id_calls = extract_figures(page, units, provider=provider,
                                        budget=budget if not provider_managed else effective_budget,
                                        prompt_version=prompt_version)
    result = ReviewResult(
        book_id=_get(page, "book_id"), pdf_page=int(_get(page, "pdf_page")),
        figures=figures, provider_calls=id_calls,
    )
    if id_calls:
        budget -= id_calls
    for fig in figures:
        if fig.get("review_status") == "needs_review":
            result.review_items.append({"kind": "figure", "figure_id": fig["figure_id"],
                                        "reason": fig.get("review_reason")})
    candidates = select_ocr_regions(page, units)
    calls_used = id_calls
    retries_before = getattr(provider, "retries", 0) if provider is not None else 0
    _sends_before = getattr(provider, "sends", 0) if provider is not None else 0
    for region in candidates:
        key = _cache_key(page, region, provider, prompt_version)
        cached = _read_cache(key, cache_path)
        record = {
            **region,
            "cache_key": key,
            "cached": False,
            "original_text": None,
            "ocr_raw": None,
            "ocr_text": None,
            "confidence": None,
            "provider": getattr(provider, "name", None),
            "model": getattr(provider, "model", None),
            "prompt_version": prompt_version,
            "estimated_input_tokens": 250,
            "estimated_output_tokens": 200,
            "estimated_cost": None,
            "status": "pending",
            "review_status": "needs_review",
            "failure_reason": None,
        }
        if cached is not None:
            raw = cached.get("text")
            conf = cached.get("confidence")
            cached_flag = True
            response = None
            result.cache_hits += 1
        elif provider is None:
            record["failure_reason"] = "no_provider"
            result.review_items.append({"kind": "ocr", "region_id": region["region_id"],
                                        "reason": "no_provider"})
            result.regions.append(record)
            continue
        else:
            if provider_managed:
                allowed = req_budget.remaining > 0
            elif isinstance(getattr(provider, "budget", None), RequestBudget):
                allowed = req_budget.try_acquire(1)
            else:
                allowed = budget - calls_used > 0
            if not allowed:
                record["status"] = "pending"
                record["failure_reason"] = "budget_exhausted"
                result.complete = False
                result.review_items.append({"kind": "ocr", "region_id": region["region_id"],
                                            "reason": "budget_exhausted"})
                result.regions.append(record)
                continue
            cached_flag = False
            calls_used += 1
            result.provider_calls += 1
            try:
                response = _call_ocr(provider, page, region, prompt_version)
                raw = response.get("text")
                conf = response.get("confidence")
                _write_cache(key, {"text": raw, "confidence": conf,
                                   "raw_response": response}, cache_path)
            except BudgetExhausted as exc:
                raw = None
                conf = None
                record["status"] = "pending"
                record["review_status"] = "needs_review"
                record["failure_reason"] = "budget_exhausted"
                result.complete = False
                result.failures.append({
                    "region_id": region["region_id"], "book_id": region["book_id"],
                    "pdf_page": region["pdf_page"], "reason": record["failure_reason"],
                })
                result.regions.append(record)
                continue
            except Exception as exc:  # noqa: BLE001 -- failure must be reported
                raw = None
                conf = None
                record["status"] = "review"
                record["review_status"] = "needs_review"
                record["failure_reason"] = f"provider_error: {type(exc).__name__}"
                result.failures.append({
                    "region_id": region["region_id"], "book_id": region["book_id"],
                    "pdf_page": region["pdf_page"], "reason": record["failure_reason"],
                })
                result.regions.append(record)
                continue
        record["cached"] = cached_flag
        record["ocr_raw"] = raw
        record["ocr_parts"] = (response.get("parts")
                                 if isinstance(response, dict) else None)
        record["ocr_text"] = re.sub(r"[ \t]+", " ", str(raw or "")).strip()
        record["confidence"] = conf
        failure_reasons = ocr_text_failure_reasons(raw, conf,
                                                   min_confidence=DEFAULT_OCR_MIN_CONFIDENCE)
        if failure_reasons:
            record["status"] = "review"
            record["review_status"] = "needs_review"
            record["failure_reason"] = ";".join(failure_reasons)
            result.failures.append({
                "region_id": region["region_id"], "book_id": region["book_id"],
                "pdf_page": region["pdf_page"], "reason": record["failure_reason"],
            })
        else:
            record["status"] = "ok"
            record["review_status"] = "auto"
        result.regions.append(record)
    if provider is not None:
        result.retries = max(0, getattr(provider, "retries", 0) - retries_before)
        if getattr(provider, "manages_budget", False) and hasattr(provider, "sends"):
            delta = max(0, int(getattr(provider, "sends", 0)) - _sends_before)
            result.provider_calls = max(result.provider_calls, delta)
    if result.failures or any(r["status"] not in ("ok",) for r in result.regions) or result.review_items:
        result.status = "review"
    if any(r["status"] == "pending" for r in result.regions):
        result.complete = False
    return result


@dataclass
class Estimate:
    planned_calls: int
    provider_calls: int
    regions: List[Dict]
    input_tokens: int
    output_tokens: int
    embedding_chars: int
    estimated_seconds: float
    estimated_disk_bytes: int
    allow_remote: bool
    max_requests: int

    def to_dict(self) -> Dict:
        return vars(self)


def estimate_extraction(pages: Iterable, units: List, *, allow_remote: bool = False,
                        max_requests: int = 0, provider=None) -> Estimate:
    """Plan OCR cost without making any provider call."""
    pages = list(pages)
    regions: List[Dict] = []
    for page in pages:
        regions.extend(select_ocr_regions(page, units))
    planned = len(regions)
    allowed = max(0, int(max_requests or 0)) if allow_remote else 0
    provider_calls = min(planned, allowed)
    input_tokens = 250 * provider_calls
    output_tokens = 200 * provider_calls
    embedding_chars = sum(len(_get(u, "search_text") or _get(u, "raw_text") or "")
                          for u in units)
    return Estimate(
        planned_calls=planned,
        provider_calls=provider_calls,
        regions=regions,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        embedding_chars=embedding_chars,
        estimated_seconds=round(provider_calls * 2.5, 2),
        estimated_disk_bytes=embedding_chars * 4 + sum(2048 for _ in range(planned)),
        allow_remote=bool(allow_remote),
        max_requests=int(max_requests or 0),
    )
