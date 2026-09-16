#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
from ai.outline.store import get_valid_outline, load_outlines, save_chapter_outline, outline_path


def _outline(h):
    return {"source_hash": h, "built_at": "2026-09-14T00:00:00Z", "model": "m", "sections": [{"section_key": "s1"}]}


def test_saving_one_chapter_keeps_the_others(tmp_path):
    save_chapter_outline("physics_12", "3", _outline("h3"), base=str(tmp_path))
    save_chapter_outline("physics_12", "4", _outline("h4"), base=str(tmp_path))
    data = load_outlines("physics_12", base=str(tmp_path))
    assert data["book_id"] == "physics_12" and set(data["chapters"]) == {"3", "4"}


def test_outline_is_invalid_once_the_chapter_text_changed(tmp_path):
    save_chapter_outline("physics_12", "3", _outline("old-hash"), base=str(tmp_path))
    assert get_valid_outline("physics_12", "3", "old-hash", base=str(tmp_path))["source_hash"] == "old-hash"
    assert get_valid_outline("physics_12", "3", "new-hash", base=str(tmp_path)) is None


def test_missing_file_or_chapter_is_just_absent(tmp_path):
    assert load_outlines("nope", base=str(tmp_path)) == {"book_id": "nope", "chapters": {}}
    assert get_valid_outline("nope", "1", "h", base=str(tmp_path)) is None


def test_corrupted_json_returns_default_instead_of_raising(tmp_path):
    """Corrupt JSON file should be treated as missing, not raise."""
    book_id = "corrupted_book"
    path = outline_path(book_id, base=str(tmp_path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("{ this is not json")

    result = load_outlines(book_id, base=str(tmp_path))
    assert result == {"book_id": book_id, "chapters": {}}


def test_get_valid_outline_on_corrupted_file_returns_none(tmp_path):
    """get_valid_outline should return None when the outline file is corrupt."""
    book_id = "corrupted_book"
    path = outline_path(book_id, base=str(tmp_path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("{ invalid json")

    result = get_valid_outline(book_id, "1", "some-hash", base=str(tmp_path))
    assert result is None


def test_save_after_corruption_rewrites_file_cleanly(tmp_path):
    """After save_chapter_outline on a corrupted file, the file should parse again."""
    book_id = "corrupted_then_fixed"
    path = outline_path(book_id, base=str(tmp_path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("{ broken")

    # Save a new chapter on the corrupted file
    save_chapter_outline(book_id, "5", _outline("h5"), base=str(tmp_path))

    # File should now be readable and contain the chapter
    data = load_outlines(book_id, base=str(tmp_path))
    assert data["book_id"] == book_id
    assert "5" in data["chapters"]
    assert data["chapters"]["5"]["source_hash"] == "h5"


def test_warning_goes_to_stderr_on_corrupted_file(tmp_path, capsys):
    """When loading a corrupted file, a warning should be printed to stderr."""
    book_id = "warned_book"
    path = outline_path(book_id, base=str(tmp_path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("{ not valid json")

    load_outlines(book_id, base=str(tmp_path))

    captured = capsys.readouterr()
    assert path in captured.err
    assert "warning" in captured.err.lower()
    assert "unreadable" in captured.err.lower() or "outline" in captured.err.lower()
