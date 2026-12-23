#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validated catalog of the 30 official primary textbooks (1405–1406).

`load_catalog(root)` reads `<root>/manifest.json` and verifies every file:
path safety, canonical filename, size, SHA-256 and PDF page count. Nothing is
downloaded and no model/network client is touched.
"""
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from ai.primary.paths import (
    MANIFEST_NAME, PILOT_CODES, PRIMARY_BOOKS_ROOT, PathEscapeError, safe_join,
)

SUBJECT_BY_SUFFIX = {
    "01": "quran",
    "02": "gifts",
    "03": "farsi",
    "04": "writing",
    "05": "math",
    "06": "science",
    "07": "social_studies",
    "12": "thinking_research",
    "17": "work_technology",
}

SUBJECT_LABELS = {
    "quran": "آموزش قرآن",
    "gifts": "هدیه‌های آسمان",
    "farsi": "فارسی",
    "writing": "نگارش",
    "math": "ریاضی",
    "science": "علوم تجربی",
    "social_studies": "مطالعات اجتماعی",
    "thinking_research": "تفکر و پژوهش",
    "work_technology": "کار و فناوری",
}

GRADE_LABELS = {"3": "سوم", "4": "چهارم", "5": "پنجم", "6": "ششم"}
EXPECTED_CODE_COUNT = {"3": 7, "4": 7, "5": 7, "6": 9}
_TITLE_GRADE_SUFFIX = re.compile(r"\s*\((?:سوم|چهارم|پنجم|ششم)\)\s*$")


@dataclass(frozen=True)
class Book:
    code: str
    book_id: str
    grade: str
    printed_grade: str
    subject_id: str
    subject_label: str
    title: str
    display_title: str
    academic_year: str
    rel_path: str
    path: Path
    sha256: str
    pages: int
    bytes: int
    source_page: str = ""
    url: str = ""
    source: str = ""

    def to_dict(self) -> Dict:
        return {
            "code": self.code, "book_id": self.book_id, "grade": self.grade,
            "printed_grade": self.printed_grade, "subject_id": self.subject_id,
            "subject_label": self.subject_label, "title": self.title,
            "display_title": self.display_title, "academic_year": self.academic_year,
            "rel_path": self.rel_path, "sha256": self.sha256, "pages": self.pages,
            "bytes": self.bytes, "source_page": self.source_page, "url": self.url,
            "source": self.source,
        }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _pdf_page_count(path: Path) -> int:
    import fitz
    doc = fitz.open(path)
    try:
        return int(doc.page_count)
    finally:
        doc.close()


def _parse_code(entry: Dict) -> tuple:
    code = str(entry.get("code") or "").strip()
    if not re.fullmatch(r"\d{3}", code):
        raise ValueError(f"invalid book code: {code!r}")
    grade = str(entry.get("grade") or "").strip()
    if grade not in GRADE_LABELS:
        raise ValueError(f"book {code}: grade must be 3–6, got {grade!r}")
    if code[0] != grade:
        raise ValueError(f"book {code}: grade {grade} contradicts code prefix")
    suffix = code[1:]
    subject_id = SUBJECT_BY_SUFFIX.get(suffix)
    if subject_id is None:
        raise ValueError(f"book {code}: unknown subject suffix {suffix!r}")
    return code, grade, subject_id


def _verify_entry(root: Path, entry: Dict, academic_year: str, verify_files: bool) -> Book:
    code, grade, subject_id = _parse_code(entry)
    rel = str(entry.get("file") or "")
    if not rel:
        raise ValueError(f"book {code}: missing file")
    rel_path = Path(rel)
    if rel_path.is_absolute() or ".." in rel_path.parts:
        raise PathEscapeError(f"book {code}: unsafe file path {rel!r}")
    basename = rel_path.name
    if not (basename == f"C{code}.pdf" or basename.endswith(f"-{code}.pdf")):
        raise ValueError(f"book {code}: non-canonical PDF filename {basename!r}")
    try:
        path = safe_join(root, rel)
    except PathEscapeError:
        raise
    if not path.exists() or not path.is_file():
        raise ValueError(f"book {code}: file not found: {rel}")

    expected_sha = str(entry.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
        raise ValueError(f"book {code}: invalid sha256")
    expected_bytes = entry.get("bytes")
    expected_pages = entry.get("pages")
    if not isinstance(expected_bytes, int) or expected_bytes <= 0:
        raise ValueError(f"book {code}: invalid byte count")
    if not isinstance(expected_pages, int) or expected_pages <= 0:
        raise ValueError(f"book {code}: invalid page count")

    if verify_files:
        actual_bytes = path.stat().st_size
        if actual_bytes != expected_bytes:
            raise ValueError(f"book {code}: size {actual_bytes} != manifest {expected_bytes}")
        actual_sha = _sha256_file(path)
        if actual_sha != expected_sha:
            raise ValueError(f"book {code}: sha256 mismatch")
        try:
            actual_pages = _pdf_page_count(path)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"book {code}: unreadable PDF: {exc}")
        if actual_pages != expected_pages:
            raise ValueError(f"book {code}: pages {actual_pages} != manifest {expected_pages}")

    title = str(entry.get("title") or "").strip()
    if not title:
        raise ValueError(f"book {code}: missing title")
    display_title = _TITLE_GRADE_SUFFIX.sub("", title).strip() or title
    return Book(
        code=code,
        book_id=f"primary_1405_{code}",
        grade=grade,
        printed_grade=GRADE_LABELS[grade],
        subject_id=subject_id,
        subject_label=SUBJECT_LABELS[subject_id],
        title=title,
        display_title=display_title,
        academic_year=academic_year,
        rel_path=rel.replace("\\", "/"),
        path=path,
        sha256=expected_sha,
        pages=expected_pages,
        bytes=expected_bytes,
        source_page=str(entry.get("source_page") or ""),
        url=str(entry.get("url") or ""),
        source=str(entry.get("source") or ""),
    )


def load_catalog(root: Path = PRIMARY_BOOKS_ROOT, *, verify_files: bool = True,
                 codes: Optional[Iterable[str]] = None) -> Dict[str, Book]:
    """Load and validate the manifest under `root`. Returns `{code: Book}`."""
    root = Path(root)
    manifest_path = root / MANIFEST_NAME
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest not found: {manifest_path}")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = data.get("books")
    if not isinstance(entries, list) or not entries:
        raise ValueError("manifest has no books list")
    year = str(data.get("year") or data.get("academic_year") or "").strip()
    if not year:
        raise ValueError("manifest missing academic year")
    source = str(data.get("source") or "")
    wanted = {str(c) for c in codes} if codes is not None else None
    seen: Dict[str, Book] = {}
    for raw in entries:
        if not isinstance(raw, dict):
            raise ValueError("manifest book entry must be an object")
        code = str(raw.get("code") or "").strip()
        if code in seen:
            raise ValueError(f"duplicate book code: {code}")
        if wanted is not None and code not in wanted:
            # still validate the code/grade form, but skip file hashing
            _parse_code(raw)
            continue
        entry = dict(raw)
        entry.setdefault("source", source)
        book = _verify_entry(root, entry, year, verify_files)
        seen[book.code] = book
    return seen


def inspect_catalog(root: Path = PRIMARY_BOOKS_ROOT,
                    codes: Optional[Iterable[str]] = None,
                    verify_files: bool = True) -> Dict:
    """Summarize the catalog: totals, pilot subset, missing titles, readiness.

    Missing/unknown titles are reported separately from content readiness.
    """
    all_books = load_catalog(root, verify_files=verify_files)
    selected_codes = [str(c) for c in (codes if codes is not None else PILOT_CODES)]
    known = [c for c in selected_codes if c in all_books]
    unknown = [c for c in selected_codes if c not in all_books]
    pilot_books = [all_books[c] for c in known]
    return {
        "academic_year": next(iter(all_books.values())).academic_year if all_books else "",
        "totals": {
            "books": len(all_books),
            "pages": sum(b.pages for b in all_books.values()),
            "bytes": sum(b.bytes for b in all_books.values()),
        },
        "by_grade": {
            g: sum(1 for b in all_books.values() if b.grade == g)
            for g in sorted(GRADE_LABELS)
        },
        "verified": bool(verify_files),
        "content_ready": not unknown and bool(all_books),
        "missing_codes": unknown,
        "pilot": {
            "codes": selected_codes,
            "books": len(pilot_books),
            "pages": sum(b.pages for b in pilot_books),
        },
        "books": [b.to_dict() for b in all_books.values()],
    }
