#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Book outline (chapters/lessons with titles and printed pages) for Primary V2.

The sealed release may carry per-book outlines (newer releases). Older sealed
releases do not — for them the reviewed page maps in ``ai/primary/maps`` are the
authoritative structure, and the units in the release are the last fallback.

Outline rows are synthetic context rows (never searchable units, never embedded)
so the tutor can answer «فهرست فصل‌ها را بده» / «فصل اول چیست» grounded in real
titles and pages.
"""
import re
from typing import Dict, List, Optional

from ai.primary.review import load_page_map, resolve_printed_page

_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _title_number(title: Optional[str], word: str) -> Optional[int]:
    match = re.search(word + r"\s*([0-9۰-۹٠-٩]+)", str(title or ""))
    if not match:
        return None
    raw = match.group(1).translate(_FA_DIGITS)
    return int(raw) if raw.isdigit() else None


def lesson_id_for_number(outline: Dict, lesson_no: int) -> Optional[str]:
    """The map's lesson id whose printed title is «درس N» (the map has an
    unnumbered split part — «کشورهای همسایه (۲)» — so ids are not always N)."""
    for ls in outline.get("lessons") or []:
        if _title_number(ls.get("title"), "درس") == int(lesson_no):
            return ls.get("lesson_id")
    return None


def chapter_id_for_number(outline: Dict, chapter_no: int) -> Optional[str]:
    for ch in outline.get("chapters") or []:
        if _title_number(ch.get("title"), "فصل") == int(chapter_no):
            return ch.get("chapter_id")
    return None


def _book_code(book_id: Optional[str]) -> Optional[str]:
    code = str(book_id or "").rsplit("_", 1)[-1]
    return code if len(code) == 3 and code.isdigit() else None


def _num_key(identifier: str) -> int:
    digits = "".join(ch for ch in str(identifier or "") if ch.isdigit())
    return int(digits) if digits else 0


def _printed(pdf_page, page_map) -> Optional[int]:
    try:
        if pdf_page is None:
            return None
        return resolve_printed_page(int(pdf_page), page_map)
    except Exception:  # noqa: BLE001
        return None


def _entry(item: Dict, id_key: str, page_map) -> Dict:
    from_pdf = item.get("from_pdf")
    to_pdf = item.get("to_pdf")
    out = {
        id_key: item.get(id_key) or "",
        "title": str(item.get("title") or "").strip(),
        "from_pdf": int(from_pdf) if from_pdf is not None else None,
        "to_pdf": int(to_pdf) if to_pdf is not None else None,
        "from_printed": _printed(from_pdf, page_map),
        "to_printed": _printed(to_pdf, page_map),
    }
    return out


def outline_from_map(book_id: str, page_map: Dict) -> Dict:
    chapters = [_entry(c, "chapter_id", page_map)
                for c in (page_map.get("chapters") or []) if isinstance(c, dict)]
    lessons = [_entry(l, "lesson_id", page_map)
               for l in (page_map.get("lessons") or []) if isinstance(l, dict)]
    for ch in chapters:
        ch["lessons"] = []
    for ls in lessons:
        if not ls.get("from_pdf"):
            continue
        target = None
        for ch in chapters:
            if (ch.get("from_pdf") is not None and ch.get("to_pdf") is not None
                    and ch["from_pdf"] <= ls["from_pdf"] <= ch["to_pdf"]):
                target = ch
                break
        if target is not None:
            target["lessons"].append(dict(ls))
    return {"book_id": book_id, "chapters": chapters, "lessons": lessons}


def _attr(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def outline_from_units(book_id: str, units) -> Dict:
    """Last-resort outline from unit chapter_id/lesson_id metadata."""
    chapters: Dict[str, Dict] = {}
    lessons: Dict[str, Dict] = {}
    for unit in units:
        if _attr(unit, "kind") == "section":
            continue
        for bucket, id_attr in ((chapters, "chapter_id"), (lessons, "lesson_id")):
            raw = _attr(unit, id_attr)
            if not raw:
                continue
            key = str(raw)
            cur = bucket.get(key)
            pdf = _attr(unit, "pdf_page")
            printed = _attr(unit, "printed_page")
            if cur is None:
                cur = {
                    "id": key,
                    "title": "",
                    "from_pdf": pdf, "to_pdf": pdf,
                    "from_printed": printed, "to_printed": printed,
                }
                bucket[key] = cur
            else:
                if pdf is not None:
                    cur["from_pdf"] = min(cur["from_pdf"] or pdf, pdf)
                    cur["to_pdf"] = max(cur["to_pdf"] or pdf, pdf)
                if printed is not None:
                    cur["from_printed"] = (printed if cur["from_printed"] is None
                                           else min(cur["from_printed"], printed))
                    cur["to_printed"] = (printed if cur["to_printed"] is None
                                         else max(cur["to_printed"], printed))
    ch_list = []
    for key in sorted(chapters, key=_num_key):
        cur = chapters[key]
        n = _num_key(key)
        ch_list.append({
            "chapter_id": key, "title": cur["title"] or f"فصل {n}",
            "from_pdf": cur["from_pdf"], "to_pdf": cur["to_pdf"],
            "from_printed": cur["from_printed"], "to_printed": cur["to_printed"],
            "lessons": [],
        })
    ls_list = []
    for key in sorted(lessons, key=_num_key):
        cur = lessons[key]
        n = _num_key(key)
        ls_list.append({
            "lesson_id": key, "title": cur["title"] or f"درس {n}",
            "from_pdf": cur["from_pdf"], "to_pdf": cur["to_pdf"],
            "from_printed": cur["from_printed"], "to_printed": cur["to_printed"],
        })
    for ls in ls_list:
        for ch in ch_list:
            if (ch.get("from_pdf") is not None and ch.get("to_pdf") is not None
                    and ls.get("from_pdf") is not None
                    and ch["from_pdf"] <= ls["from_pdf"] <= ch["to_pdf"]):
                ch["lessons"].append(dict(ls))
                break
    return {"book_id": book_id, "chapters": ch_list, "lessons": ls_list}


def derive_outline(book_id: str, unit_records, page_map: Optional[Dict] = None) -> Dict:
    """Build the outline stored in a sealed release (map first, then units)."""
    if page_map and (page_map.get("chapters") or page_map.get("lessons")):
        built = outline_from_map(book_id, page_map)
        if _nonempty(built):
            return built
    built = outline_from_units(book_id, unit_records or [])
    if _nonempty(built):
        return built
    return {"book_id": book_id, "chapters": [], "lessons": []}


def _nonempty(outline: Optional[Dict]) -> bool:
    return bool(outline and (outline.get("chapters") or outline.get("lessons")))


def outline_for_book(release, book_id: str) -> Dict:
    """Stored release outline → reviewed page map → unit metadata fallback."""
    stored = None
    if release is not None and hasattr(release, "book_outline"):
        try:
            stored = release.book_outline(book_id)
        except Exception:  # noqa: BLE001
            stored = None
    if _nonempty(stored):
        return stored
    code = _book_code(book_id)
    if code:
        try:
            page_map = load_page_map(code)
        except Exception:  # noqa: BLE001
            page_map = None
        if page_map and (page_map.get("chapters") or page_map.get("lessons")):
            built = outline_from_map(book_id, page_map)
            if _nonempty(built):
                return built
    if release is not None:
        try:
            built = outline_from_units(book_id, release.units(book_id=book_id))
            if _nonempty(built):
                return built
        except Exception:  # noqa: BLE001
            pass
    return {"book_id": book_id, "chapters": [], "lessons": []}


def _page_label(item: Dict) -> str:
    start = item.get("from_printed")
    end = item.get("to_printed")
    if start is not None and end is not None and end != start:
        return f"صفحه‌های {start} تا {end}"
    if start is not None:
        return f"صفحهٔ {start}"
    return ""


def _chapter_text(ch: Dict) -> str:
    lines = [f"{ch.get('title') or 'فصل'}" + (f" ({_page_label(ch)})" if _page_label(ch) else "")]
    lessons = ch.get("lessons") or []
    if lessons:
        lines.append("درس‌های این فصل:")
        for ls in lessons:
            label = f" ({_page_label(ls)})" if _page_label(ls) else ""
            lines.append(f"- {ls.get('title') or 'درس'}{label}")
    return "\n".join(lines)


def _lesson_text(ls: Dict, chapters: List[Dict]) -> str:
    chapter = ""
    for ch in chapters:
        if ls in (ch.get("lessons") or []) or any(
                c.get("lesson_id") == ls.get("lesson_id") for c in (ch.get("lessons") or [])):
            chapter = ch.get("title") or ""
            break
    head = f"{ls.get('title') or 'درس'}" + (f" ({_page_label(ls)})" if _page_label(ls) else "")
    return f"{head}\nاز {chapter}" if chapter else head


def outline_rows(outline: Dict, scope, *, chapter_no: int = None,
                 lesson_no: int = None) -> List[Dict]:
    """Synthetic context rows for an outline or a chapter/lesson slice."""
    chapters = outline.get("chapters") or []
    lessons = outline.get("lessons") or []
    rows: List[Dict] = []

    def _row(key_suffix: str, title: str, item: Dict, content: str) -> Dict:
        from_pdf = item.get("from_pdf") or item.get("from_printed") or 1
        printed = item.get("from_printed")
        if printed is None:
            printed = from_pdf
        return {
            "role": "child",
            "unit_id": f"outline:{scope.book_id}:{key_suffix}",
            "parent_id": None, "kind": "outline",
            "book_id": scope.book_id, "grade": str(scope.grade),
            "subject_id": scope.subject_id, "section": title,
            "exercise_no": None, "part": None,
            "pdf_page": from_pdf, "printed_page": printed,
            "spans": [], "figure_ids": [], "requires_visual": False,
            "raw_text": content,
        }

    if chapter_no is not None:
        target = None
        for ch in chapters:
            if (ch.get("chapter_id") == f"ch{chapter_no}"
                    or _num_key(ch.get("chapter_id")) == chapter_no
                    or _title_number(ch.get("title"), "فصل") == chapter_no):
                target = ch
                break
        if target is not None:
            rows.append(_row(str(target.get("chapter_id") or chapter_no),
                             str(target.get("title") or ""), target, _chapter_text(target)))
        return rows

    if lesson_no is not None:
        target = None
        all_lessons = list(lessons)
        for ch in chapters:
            for ls in ch.get("lessons") or []:
                if ls not in all_lessons:
                    all_lessons.append(ls)
        # A printed «درس N» title is authoritative; the map ids can include an
        # unnumbered split part (507 ls12: «کشورهای همسایه (۲)»).
        for ls in all_lessons:
            if _title_number(ls.get("title"), "درس") == lesson_no:
                target = ls
                break
        if target is None:
            for ls in all_lessons:
                if (ls.get("lesson_id") == f"ls{lesson_no}"
                        or _num_key(ls.get("lesson_id")) == lesson_no):
                    target = ls
                    break
        if target is not None:
            rows.append(_row(str(target.get("lesson_id") or lesson_no),
                             str(target.get("title") or ""), target,
                             _lesson_text(target, chapters)))
        return rows

    if chapters:
        for ch in chapters:
            rows.append(_row(str(ch.get("chapter_id") or ""),
                             str(ch.get("title") or ""), ch, _chapter_text(ch)))
        return rows
    if lessons:
        for ls in lessons:
            rows.append(_row(str(ls.get("lesson_id") or ""),
                             str(ls.get("title") or ""), ls,
                             _lesson_text(ls, chapters)))
    return rows


def _entry_no(item: Dict, word: str, id_key: str) -> Optional[int]:
    """1-based chapter/lesson number from the printed title, else the id."""
    number = _title_number(item.get("title"), word)
    if number is not None:
        return number
    number = _num_key(item.get(id_key))
    return number or None


def outline_rows_for_plan(outline: Dict, scope, plan: Dict) -> List[Dict]:
    """Outline rows for a Turn Plan's structured source slots.

    `source_kind` "chapter"/"lesson" with `source_number` or
    `range_from..range_to` slices the outline; "book" (or anything else)
    returns the whole outline. When a book has only one kind of entry (some
    grades ship lessons without chapters and vice versa), the same number is
    resolved against the available kind instead of returning nothing.
    Never parses the student's raw text.
    """
    plan = plan or {}
    kind = str(plan.get("source_kind") or "").strip()
    numbers = []
    number = plan.get("source_number")
    if isinstance(number, int) and not isinstance(number, bool) and number > 0:
        numbers.append(number)
    start, end = plan.get("range_from"), plan.get("range_to")
    if (isinstance(start, int) and isinstance(end, int)
            and not isinstance(start, bool) and not isinstance(end, bool)):
        lo, hi = min(start, end), max(start, end)
        numbers.extend(range(lo, hi + 1))
    wanted = set(numbers)

    def _chapter_rows() -> List[Dict]:
        chapters = [ch for ch in (outline.get("chapters") or [])
                    if _entry_no(ch, "فصل", "chapter_id") in wanted]
        if not chapters:
            return []
        return outline_rows({"chapters": sorted(
            chapters, key=lambda ch: _entry_no(ch, "فصل", "chapter_id") or 0
        ), "lessons": []}, scope)

    def _lesson_rows() -> List[Dict]:
        all_lessons: List[Dict] = list(outline.get("lessons") or [])
        seen_ids = {ls.get("lesson_id") for ls in all_lessons}
        for ch in outline.get("chapters") or []:
            for ls in ch.get("lessons") or []:
                if ls.get("lesson_id") not in seen_ids:
                    all_lessons.append(ls)
                    seen_ids.add(ls.get("lesson_id"))
        lessons = [ls for ls in all_lessons
                   if _entry_no(ls, "درس", "lesson_id") in wanted]
        if not lessons:
            return []
        return outline_rows({"chapters": [], "lessons": sorted(
            lessons, key=lambda ls: _entry_no(ls, "درس", "lesson_id") or 0
        )}, scope)

    if kind == "chapter" and wanted:
        return _chapter_rows() or _lesson_rows()
    if kind == "lesson" and wanted:
        return _lesson_rows() or _chapter_rows()
    return outline_rows(outline, scope)
