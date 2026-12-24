#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit data contract and deterministic identifiers for Primary V2."""
import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

FORMAT_VERSION = "v1"


def make_unit_id(book_id: str, pdf_page: int, reading_order: int, kind: str,
                 exercise_no: Optional[str], part: Optional[str],
                 ordinal: int) -> str:
    """Deterministic id from book + format version + location/kind/order.

    Text and section titles are deliberately excluded: editing the opening text
    of a page must not renumber the rest of the book.
    """
    key = "|".join([
        str(book_id), FORMAT_VERSION, str(pdf_page), str(reading_order),
        str(kind), str(exercise_no or ""), str(part or ""), str(ordinal),
    ])
    return "p2_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def compute_content_hash(*, raw_text: str, figure_ids: Iterable[str],
                         parent_id: Optional[str], kind: str,
                         exercise_no: Optional[str], part: Optional[str],
                         spans: Iterable[Dict]) -> str:
    payload = {
        "raw_text": raw_text,
        "figure_ids": sorted(str(f) for f in (figure_ids or [])),
        "parent_id": parent_id,
        "kind": kind,
        "exercise_no": exercise_no,
        "part": part,
        "spans": list(spans),
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@dataclass
class Unit:
    unit_id: str
    parent_id: Optional[str]
    book_id: str
    education_level: str
    academic_year: str
    grade: str
    subject_id: str
    chapter_id: Optional[str]
    lesson_id: Optional[str]
    section: Optional[str]
    exercise_no: Optional[str]
    part: Optional[str]
    kind: str
    sequence: int
    pdf_page: int
    printed_page: Optional[int]
    bbox: List[float]
    spans: List[Dict]
    figure_ids: List[str]
    requires_visual: bool
    raw_text: str
    search_text: str
    source_sha256: str
    content_hash: str
    method: str
    confidence: float
    review_status: str
    review_reason: Optional[str] = None
    bbox_provenance: str = "real"

    def to_dict(self) -> Dict:
        return {
            "unit_id": self.unit_id,
            "parent_id": self.parent_id,
            "book_id": self.book_id,
            "education_level": self.education_level,
            "academic_year": self.academic_year,
            "grade": self.grade,
            "subject_id": self.subject_id,
            "chapter_id": self.chapter_id,
            "lesson_id": self.lesson_id,
            "section": self.section,
            "exercise_no": self.exercise_no,
            "part": self.part,
            "kind": self.kind,
            "sequence": self.sequence,
            "pdf_page": self.pdf_page,
            "printed_page": self.printed_page,
            "bbox": list(self.bbox),
            "spans": list(self.spans),
            "figure_ids": list(self.figure_ids),
            "requires_visual": self.requires_visual,
            "raw_text": self.raw_text,
            "search_text": self.search_text,
            "source_sha256": self.source_sha256,
            "content_hash": self.content_hash,
            "method": self.method,
            "confidence": self.confidence,
            "review_status": self.review_status,
            "review_reason": self.review_reason,
            "bbox_provenance": self.bbox_provenance,
        }


def find_units(units: Iterable[Unit], *, page: Optional[int] = None,
               exercise_no=None, section: Optional[str] = None,
               kind: Optional[str] = None) -> List[Unit]:
    """Filter units by page (printed OR pdf page), exercise number, section, kind."""
    out: List[Unit] = []
    for unit in units:
        if page is not None:
            if not any(s.get("pdf_page") == page or s.get("printed_page") == page
                       for s in unit.spans):
                continue
        if exercise_no is not None and str(unit.exercise_no) != str(exercise_no):
            continue
        if section is not None and unit.section != section:
            continue
        if kind is not None and unit.kind != kind:
            continue
        out.append(unit)
    return out


def ids(units: Iterable[Unit]) -> List[str]:
    return [u.unit_id for u in units]


def write_units_jsonl(units: Iterable[Unit], path: Path) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    count = 0
    with open(tmp, "w", encoding="utf-8") as fh:
        for unit in units:
            row = unit.to_dict() if hasattr(unit, "to_dict") else dict(unit)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    os.replace(tmp, path)
    return count


def read_units_jsonl(path: Path) -> List[Dict]:
    rows: List[Dict] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows
