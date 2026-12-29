#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Canonical roadmap topics for primary chats.

A learner's words are a question, not a syllabus heading: «درباره چوب تو علوم
چی گفته؟» belongs to «درس ۵: گرما و ماده», and «فصل‌های کتابم چیه» is a
book-outline lookup with no single topic at all. Resolve the roadmap topic from
the grounded book units that answered the turn (their lesson/chapter in the
book outline), never from the raw message text.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from ai.primary.outline import outline_for_book


def _outline_titles(release, book_id: str) -> Tuple[Dict[str, str], Dict[str, str]]:
    """(lesson_id -> title, chapter_id -> title) for one primary book."""
    lesson_titles: Dict[str, str] = {}
    chapter_titles: Dict[str, str] = {}
    try:
        outline = outline_for_book(release, book_id) or {}
    except Exception:  # noqa: BLE001 -- missing outline just means no title
        return lesson_titles, chapter_titles
    for lesson in outline.get("lessons") or []:
        lid = str(lesson.get("lesson_id") or "")
        title = str(lesson.get("title") or "").strip()
        if lid and title:
            lesson_titles[lid] = title
    for chapter in outline.get("chapters") or []:
        cid = str(chapter.get("chapter_id") or "")
        title = str(chapter.get("title") or "").strip()
        if cid and title:
            chapter_titles[cid] = title
        for lesson in chapter.get("lessons") or []:
            lid = str(lesson.get("lesson_id") or "")
            ltitle = str(lesson.get("title") or "").strip()
            if lid and ltitle:
                lesson_titles.setdefault(lid, ltitle)
    return lesson_titles, chapter_titles


def resolve_primary_topic(
    scope, sources: List[Dict], release
) -> Tuple[Optional[str], bool]:
    """Return (topic_title, meta_only) for a grounded primary answer.

    `topic_title` is the book's own lesson (preferred) or chapter title of the
    first grounded content unit. `meta_only` is True when the answer came only
    from book-outline rows (a «what are the chapters?» style lookup), which name
    no single topic and must not be turned into a roadmap suggestion.
    """
    if release is None:
        return None, False
    units = []
    outline_seen = False
    for source in sources or []:
        chunk_id = str((source or {}).get("chunk_id") or "")
        if not chunk_id:
            continue
        if chunk_id.startswith("outline:"):
            outline_seen = True
            continue
        unit = release.unit(chunk_id)
        if unit is not None:
            units.append(unit)
    if not units:
        return None, outline_seen

    lesson_titles, chapter_titles = _outline_titles(release, scope.book_id)
    for unit in units:
        lesson_id = getattr(unit, "lesson_id", None)
        if lesson_id and lesson_titles.get(str(lesson_id)):
            return lesson_titles[str(lesson_id)], False
        chapter_id = getattr(unit, "chapter_id", None)
        if chapter_id and chapter_titles.get(str(chapter_id)):
            return chapter_titles[str(chapter_id)], False
    return None, False
