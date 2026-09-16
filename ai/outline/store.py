#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Chapter outlines on disk: output/chapter_outlines/<book_id>.json."""
import json
import os
import sys


def _base(base):
    if base:
        return base
    from ai.config import OUTPUT_DIR
    return os.path.join(OUTPUT_DIR, "chapter_outlines")


def outline_path(book_id, base=None):
    return os.path.join(_base(base), f"{book_id}.json")


def load_outlines(book_id, base=None):
    path = outline_path(book_id, base)
    if not os.path.exists(path):
        return {"book_id": book_id, "chapters": {}}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as e:
        print(f"warning: unreadable outline file {path} ({type(e).__name__}); treating as empty", file=sys.stderr)
        return {"book_id": book_id, "chapters": {}}


def save_chapter_outline(book_id, chapter, outline, base=None):
    data = load_outlines(book_id, base)
    data["chapters"][str(chapter)] = outline
    path = outline_path(book_id, base)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def get_valid_outline(book_id, chapter, current_hash, base=None):
    """The saved outline only if it was built from the chapter text as it is now."""
    outline = load_outlines(book_id, base)["chapters"].get(str(chapter))
    if outline and outline.get("source_hash") == current_hash:
        return outline
    return None
