#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T02: primary textbook catalog contract (manifest-only, no network)."""
import hashlib
import json
from pathlib import Path

import pytest


def _pdf_bytes(pages: int) -> bytes:
    import fitz
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def _write_book(root: Path, code: str, grade: str, subject_file: str, title: str,
                pages: int = 2, sha_override: str = None,
                filename: str = None, grade_field: str = None) -> dict:
    rel_dir = root / grade
    rel_dir.mkdir(parents=True, exist_ok=True)
    name = filename or f"{grade}-{subject_file}-{code}.pdf"
    rel = f"{grade}/{name}"
    data = _pdf_bytes(pages)
    (root / rel).write_bytes(data)
    return {
        "grade": grade_field if grade_field is not None else grade,
        "code": code,
        "title": title,
        "file": rel,
        "source_page": f"http://example.invalid/{code}",
        "url": f"http://example.invalid/C{code}.pdf",
        "bytes": len(data),
        "pages": pages,
        "sha256": sha_override or hashlib.sha256(data).hexdigest(),
    }


def _manifest(root: Path, books: list) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "manifest.json"
    path.write_text(json.dumps({"source": "test", "year": "1405-1406", "books": books},
                               ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture()
def pilot_fixture(tmp_path):
    root = tmp_path / "1405-1406"
    books = [
        _write_book(root, "306", "3", "science", "علوم تجربی (سوم)"),
        _write_book(root, "405", "4", "math", "ریاضی (چهارم)"),
        _write_book(root, "503", "5", "farsi", "فارسی (پنجم)"),
        _write_book(root, "607", "6", "social", "مطالعات اجتماعی (ششم)"),
    ]
    _manifest(root, books)
    return root


def test_primary_catalog_contract(pilot_fixture):
    from ai.primary.catalog import load_catalog

    catalog = load_catalog(pilot_fixture)
    assert set(catalog) == {"306", "405", "503", "607"}
    assert catalog["405"].book_id == "primary_1405_405"
    assert catalog["405"].grade == "4"
    assert catalog["405"].subject_id == "math"
    assert catalog["405"].academic_year == "1405-1406"
    assert catalog["306"].subject_id == "science"
    assert catalog["503"].subject_id == "farsi"
    assert catalog["607"].subject_id == "social_studies"
    assert catalog["306"].title == "علوم تجربی (سوم)"
    assert catalog["306"].display_title
    assert catalog["306"].sha256 and len(catalog["306"].sha256) == 64
    assert catalog["306"].path.name.endswith("306.pdf")


def test_catalog_subject_codes_and_totals(tmp_path):
    from ai.primary.catalog import load_catalog, inspect_catalog

    root = tmp_path / "1405-1406"
    books = [
        _write_book(root, "301", "3", "quran", "آموزش قرآن (سوم)"),
        _write_book(root, "304", "3", "writing", "نگارش فارسی (سوم)"),
        _write_book(root, "612", "6", "thinking", "تفکر و پژوهش (ششم)"),
        _write_book(root, "617", "6", "tech", "کار و فناوری (ششم)"),
    ]
    _manifest(root, books)
    catalog = load_catalog(root)
    assert catalog["301"].subject_id == "quran"
    assert catalog["304"].subject_id == "writing"
    assert catalog["612"].subject_id == "thinking_research"
    assert catalog["617"].subject_id == "work_technology"
    report = inspect_catalog(root, codes=["301", "405"])
    assert report["totals"]["books"] == 4
    assert report["totals"]["pages"] == 8
    assert report["pilot"]["books"] == 1 and report["pilot"]["pages"] == 2
    # missing titles are reported separately from content readiness
    assert "405" in report["missing_codes"]


def test_wrong_hash_rejected(tmp_path):
    from ai.primary.catalog import load_catalog

    root = tmp_path / "bad-hash"
    _manifest(root, [_write_book(root, "405", "4", "math", "ریاضی", sha_override="0" * 64)])
    with pytest.raises(ValueError):
        load_catalog(root)


def test_bad_filename_c505_new_rejected(tmp_path):
    from ai.primary.catalog import load_catalog

    root = tmp_path / "bad-name"
    _manifest(root, [_write_book(root, "505", "5", "math", "ریاضی",
                                 filename="C505-New.pdf")])
    with pytest.raises(ValueError):
        load_catalog(root)


def test_duplicate_code_rejected(tmp_path):
    from ai.primary.catalog import load_catalog

    root = tmp_path / "dup"
    b1 = _write_book(root, "405", "4", "math", "ریاضی")
    b2 = dict(b1)
    _manifest(root, [b1, b2])
    with pytest.raises(ValueError):
        load_catalog(root)


def test_contradictory_grade_rejected(tmp_path):
    from ai.primary.catalog import load_catalog

    root = tmp_path / "grade"
    _manifest(root, [_write_book(root, "405", "4", "math", "ریاضی", grade_field="3")])
    with pytest.raises(ValueError):
        load_catalog(root)


def test_path_traversal_rejected(tmp_path):
    from ai.primary.catalog import load_catalog

    root = tmp_path / "traversal"
    b = _write_book(root, "405", "4", "math", "ریاضی")
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(_pdf_bytes(1))
    b["file"] = "../outside.pdf"
    _manifest(root, [b])
    with pytest.raises(ValueError):
        load_catalog(root)


def test_escaping_symlink_rejected(tmp_path):
    from ai.primary.catalog import load_catalog

    root = tmp_path / "symlink"
    b = _write_book(root, "405", "4", "math", "ریاضی")
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(_pdf_bytes(1))
    target = root / b["file"]
    target.unlink()
    target.symlink_to(outside)
    _manifest(root, [b])
    with pytest.raises(ValueError):
        load_catalog(root)


def test_wrong_page_count_rejected(tmp_path):
    from ai.primary.catalog import load_catalog

    root = tmp_path / "pages"
    b = _write_book(root, "405", "4", "math", "ریاضی", pages=2)
    b["pages"] = 3
    _manifest(root, [b])
    with pytest.raises(ValueError):
        load_catalog(root)


def test_real_manifest_full_and_pilot():
    from ai.primary.catalog import load_catalog, inspect_catalog
    from ai.primary.paths import PRIMARY_BOOKS_ROOT

    manifest = Path(PRIMARY_BOOKS_ROOT) / "manifest.json"
    if not manifest.exists():
        pytest.skip("primary PDF set is not present in this checkout")
    report = inspect_catalog(PRIMARY_BOOKS_ROOT)
    assert report["totals"]["books"] == 30
    assert report["totals"]["pages"] == 3840
    assert report["missing_codes"] == []
    pilot = inspect_catalog(PRIMARY_BOOKS_ROOT, codes=["306", "405", "503", "607"])
    assert pilot["pilot"]["books"] == 4
    assert pilot["pilot"]["pages"] == 592
    catalog = load_catalog(PRIMARY_BOOKS_ROOT)
    assert catalog["405"].book_id == "primary_1405_405"
    assert catalog["405"].printed_grade == "چهارم"
