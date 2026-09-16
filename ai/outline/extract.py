#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ask the model for the teaching sections inside one window of chapter pages.

The model proposes titles, start/end pages and a few concepts; it never
rewrites the text (which also keeps it clear of the gateway's recitation
filter). Everything it returns is checked later by validate.py."""
from ai.rag.roadmap_planner import _extract_json


class OutlineExtractError(RuntimeError):
    pass


SYSTEM = (
    "تو ساختار آموزشی یک فصل کتاب درسی دبیرستان را استخراج می‌کنی. متن را بازنویسی یا خلاصه نکن. "
    "فقط JSON برگردان."
)

INSTRUCTIONS = (
    "صفحه‌های زیر بخشی از فصل «{chapter}» کتاب «{book}» هستند. هر صفحه با [صفحه N] شروع می‌شود.\n"
    "زیربخش‌های آموزشی این صفحه‌ها را به ترتیب بنویس. برای هر زیربخش:\n"
    "- title: عنوان همان‌طور که در متن آمده (از خود متن بردار، نساز)\n"
    "- page_start: شمارهٔ صفحه‌ای که زیربخش شروع می‌شود\n"
    "- page_end: شمارهٔ صفحه‌ای که تمام می‌شود\n"
    "- concepts: ۲ تا ۶ مفهوم کلیدی، با همان واژه‌هایی که در متن آمده‌اند\n"
    "جعبه‌های فرعی (تمرین، فعالیت، خود را بیازمایید، آیا می‌دانید) زیربخش جدا نیستند.\n"
    'خروجی دقیقاً: {{"sections": [{{"title": "...", "page_start": 0, "page_end": 0, "concepts": ["..."]}}]}}\n\n'
    "{pages}"
)


def build_messages(book_title, chapter_title, window):
    pages = "\n\n".join(f"[صفحه {p.page}]\n{p.text}" for p in window)
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": INSTRUCTIONS.format(chapter=chapter_title, book=book_title, pages=pages)}]


def parse_sections(reply, window_pages):
    try:
        data = _extract_json(reply)
    except Exception as e:                                       # noqa: BLE001 - any parse failure
        raise OutlineExtractError(f"UNPARSEABLE:{type(e).__name__}") from e
    out = []
    for s in (data.get("sections") if isinstance(data, dict) else None) or []:
        if not isinstance(s, dict):
            continue
        title = str(s.get("title") or "").strip()
        try:
            a, b = int(s.get("page_start")), int(s.get("page_end"))
        except (TypeError, ValueError):
            continue
        if not title or a not in window_pages:
            continue
        concepts = s.get("concepts")
        concepts = [str(c).strip() for c in concepts if str(c).strip()] if isinstance(concepts, list) else []
        out.append({"title": title, "page_start": a, "page_end": b, "concepts": concepts})
    if not out:
        raise OutlineExtractError("NO_SECTIONS")
    return out


def extract_window(book_title, chapter_title, window, chat_fn):
    reply = chat_fn(build_messages(book_title, chapter_title, window), max_tokens=4000, temperature=0.0)
    return parse_sections(reply, {p.page for p in window})
