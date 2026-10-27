#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Extract each book's chapter list from its own printed فهرست.

Why this exists: ``ai/config/books.py`` carries hand-verified chapters for 18
books and an empty list for the other 29, and the adaptive-learning wizard
cannot create a session without a chapter — so those books are dead ends. The
chapters are not derivable from the ingested corpus either: every chunk of an
un-extracted book is stamped ``chapter: "unknown"``.

Approach: most of these PDFs ship a real text layer, so the فهرست is read
directly — faster and strictly more accurate than re-OCRing the page as an
image. Vision OCR (the same call ``ocr_literature.py`` makes) is the fallback
for the genuinely scanned books.

Nothing here is trusted blindly. An LLM turns the messy TOC text into JSON, and
then deterministic gates decide whether that JSON may be written at all:
contiguous numbering, strictly increasing page starts inside the book's page
count, plausible titles, and agreement with an independent regex sweep of the
same TOC text. A book that fails any gate is reported, not written — the "no
invention" rule in ``ai/config/books.py`` applies to this file too.

``printed_offset`` is deliberately left alone. The page numbers written here are
the book's own *printed* numbers; mapping them onto PDF page indices needs
per-book verification, and guessing it is exactly what that rule forbids. The
wizard only needs chapter + title, so it works regardless.

Output: ``ai/config/chapters_extracted.json``, merged into the registry by
``ai.config.books.get_books_meta()``.

Usage:
  python3 -m ai.cli.extract_chapters all
  python3 -m ai.cli.extract_chapters shimi_10 geology_11
  python3 -m ai.cli.extract_chapters all --dry-run     # report, write nothing
"""
import argparse
import base64
import io
import json
import os
import re
import sys
from typing import Optional

import pypdfium2 as pdfium

from ai.config.books import get_books_meta, book_pdf_path
from ai.config.paths import AI_DIR
from functools import partial

from ai.rag.clients import OFFLINE_MODEL, chat as _chat

chat = partial(_chat, model=OFFLINE_MODEL)   # offline tool: never the product's model

OUT_PATH = os.path.join(AI_DIR, "config", "chapters_extracted.json")

# The فهرست sits in the front matter of every one of these books; scanning past
# it starts picking up chapter openings, which look like TOC lines but carry no
# page column.
TOC_SCAN_PAGES = 14
MIN_CHAPTERS, MAX_CHAPTERS = 2, 30
MAX_TITLE_CHARS = 120

_TOC_MARKERS = ("فهرست", "Contents", "CONTENTS", "Table of Contents")
# A TOC line is "title ....... 42" or "title 42"; the dotted leader is the
# strongest signal, so a page carrying several of them is a TOC even when the
# heading itself did not survive extraction.
_LEADER = re.compile(r"\.{4,}")

_UNITS = ["اول", "دوم", "سوم", "چهارم", "پنجم", "ششم", "هفتم", "هشتم", "نهم"]
_PERSIAN_ORDINALS = (
    _UNITS
    + ["دهم", "یازدهم", "دوازدهم", "سیزدهم", "چهاردهم", "پانزدهم", "شانزدهم",
       "هفدهم", "هجدهم", "نوزدهم", "بیستم", "سی‌ام", "سیام"]
    # These books number lessons well past twenty ("درس بیست و دوم"), so the
    # compounds have to be matchable too or the sweep undercounts badly.
    + [f"{tens} و {unit}" for tens in ("بیست", "سی") for unit in _UNITS]
)
# Longest-first so "بیست و دوم" wins over a bare "دوم" inside it.
_ORDINAL_ALT = "|".join(re.escape(o) for o in sorted(_PERSIAN_ORDINALS, key=len, reverse=True))

# The colon lands before the number in these RTL text layers ("درس :3"), and
# lesson numbers appear as Persian ordinals as often as digits — a sweep that
# only knows "درس 3" undercounts a book by an order of magnitude and then
# wrongly rejects a perfectly good extraction.
_LABELLED_PATTERNS = [
    ("فصل", re.compile(r"فصل\s*:?\s*(" + _ORDINAL_ALT + r"|[۰-۹0-9]+)\b")),
    ("درس", re.compile(r"درس\s*:?\s*(" + _ORDINAL_ALT + r"|[۰-۹0-9]+)\b")),
    ("پودمان", re.compile(r"پودمان\s*:?\s*(" + _ORDINAL_ALT + r"|[۰-۹0-9]+)\b")),
    ("بخش", re.compile(r"بخش\s*:?\s*(" + _ORDINAL_ALT + r"|[۰-۹0-9]+)\b")),
    ("Lesson", re.compile(r"\b(?:Lesson|Unit)\s*:?\s*([0-9]+)\b", re.IGNORECASE)),
]
_HEADER_PATTERNS = [pattern for _, pattern in _LABELLED_PATTERNS]

PROMPT = """این متنِ صفحهٔ «فهرست» یک کتاب درسی دبیرستان ایران است.

یک سطح از سرفصل‌ها را استخراج کن. اگر فهرست هم «فصل» دارد و هم «درس» زیر آن، فقط
سطح ریزتر یعنی «درس» را بیاور و سرفصل‌های «فصل» را کنار بگذار — هرگز این دو سطح را
با هم قاطی نکن. زیربخش‌ها، عنوان‌های فرعی، «مقدمه»، «پیشگفتار»، «منابع» و
«واژه‌نامه» را هم نیاور.

خروجی را دقیقاً به این شکل JSON بده و هیچ متن دیگری ننویس:
{"chapters": [{"chapter": 1, "title": "...", "page_start": 9}, ...]}

قواعد:
- chapter: عدد ترتیبی از ۱ به بالا (رقم انگلیسی).
- title: عنوان فارسی/انگلیسی همان سرفصل، بدون شمارهٔ فصل و بدون نقطه‌چین.
- page_start: عددِ صفحهٔ چاپ‌شده که در همان سطر فهرست آمده (رقم انگلیسی).
- اگر عنوانی صفحه ندارد، آن سطر را نیاور.
- چیزی از خودت اضافه نکن؛ فقط آنچه در متن هست.

متن فهرست:
---
{toc}
---"""


# ---- reading the TOC ---------------------------------------------------------
def _page_text(doc, index: int) -> str:
    try:
        return doc[index].get_textpage().get_text_range() or ""
    except Exception:
        return ""


def _looks_like_toc(text: str) -> bool:
    return any(m in text for m in _TOC_MARKERS) or len(_LEADER.findall(text)) >= 3


def _continues_toc(text: str) -> bool:
    """A TOC that runs onto a second page rarely repeats the «فهرست» heading,
    and these books lead with spaces rather than dots — so a continuation is
    recognised by its chapter headers instead. Body pages (پیشگفتار and the
    chapter openings themselves) carry at most one, which is why two are
    required."""
    hits = sum(len(set(p.findall(text))) for p in _HEADER_PATTERNS)
    return hits >= 2


def _render_jpeg_b64(page, scale=2.0, quality=80) -> str:
    pil = page.render(scale=scale).to_pil().convert("RGB")
    buf = io.BytesIO()
    pil.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode()


def _vision_ocr(doc, indices: list[int]) -> str:
    """Fallback for scanned books with no text layer — the same vision call
    ai/cli/ocr_literature.py uses, aimed at the فهرست instead of a lesson."""
    out = []
    for i in indices:
        b64 = _render_jpeg_b64(doc[i])
        reply = chat([{"role": "user", "content": [
            {"type": "text", "text": "متنِ این صفحهٔ فهرستِ کتاب درسی را کامل و دقیق بازخوانی کن. "
                                     "هر سطر: عنوان و شمارهٔ صفحه. هیچ توضیحی ننویس."},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}],
            max_tokens=2000, temperature=0.0, timeout=180)
        out.append(reply)
    return "\n".join(out)


def read_toc(book: dict) -> tuple[str, str]:
    """Return (toc_text, how) — 'text-layer', 'vision-ocr', or '' when no
    candidate TOC page was found at all."""
    path = book_pdf_path(book)
    doc = pdfium.PdfDocument(path)
    limit = min(TOC_SCAN_PAGES, len(doc))

    pages = [i for i in range(limit) if _looks_like_toc(_page_text(doc, i))]
    if pages:
        # Follow the TOC onto its continuation pages — stopping at the first
        # page that no longer lists chapters keeps پیشگفتار and the body out.
        cursor = max(pages) + 1
        while cursor < len(doc) and _continues_toc(_page_text(doc, cursor)):
            pages.append(cursor)
            cursor += 1
        return "\n".join(_page_text(doc, i) for i in sorted(pages)), "text-layer"

    # No text layer worth reading -> the book is a scan. OCR the front matter
    # and let the same detector run over the OCR result.
    if sum(len(_page_text(doc, i)) for i in range(limit)) < 200:
        ocr = _vision_ocr(doc, list(range(2, min(9, len(doc)))))
        if _looks_like_toc(ocr):
            return ocr, "vision-ocr"
        return ocr, "vision-ocr" if ocr.strip() else ""
    return "", ""


_BODY_HEADING = re.compile(
    r"(?:Lesson|Unit)\s*([0-9]+)\s*[:\-]?\s*([A-Za-z][A-Za-z ,'\-]{3,60})")
# Workbook lesson dividers print the label and number on ONE line ("LESSON 2"),
# optionally followed by a title. The running header on every other page splits
# them across lines ("LESSON\n25\n1" — label, page number, lesson number), so
# requiring both on the same line is exactly what separates a real divider from
# the header noise.
_BARE_HEADING = re.compile(r"^[ \t]*(?:LESSON|UNIT)[ \t]+([0-9]+)[ \t]*(.*)$",
                           re.IGNORECASE | re.MULTILINE)


def sweep_body_headings(book: dict) -> list[dict]:
    """Recover chapters from the body for books that ship no فهرست.

    The English «Vision» books open each lesson with a titled heading and print
    no table of contents, so there is nothing for read_toc to find — but the
    structure is right there in the text layer. First occurrence of each number
    wins, which is the lesson-opening spread.

    No page numbers come out of this: the sweep sees PDF page indices, and these
    books' printed_offset is unknown, so emitting them as printed pages would be
    exactly the invention this pipeline refuses to make."""
    doc = pdfium.PdfDocument(book_pdf_path(book))
    found: dict[int, str] = {}
    for i in range(len(doc)):
        text = _page_text(doc, i)
        for number, title in _BODY_HEADING.findall(text):
            found.setdefault(int(number), " ".join(title.split()))
    if not found:
        # Workbooks carry no lesson titles at all — only the numbered label the
        # book prints. Using that label as the title states exactly what the
        # book says; inventing a descriptive title, or borrowing the student
        # book's, would not.
        for i in range(len(doc)):
            for number, title in _BARE_HEADING.findall(_page_text(doc, i)):
                # Where the book prints no title, its own label is the honest
                # one — borrowing the student book's titles would not be.
                found.setdefault(int(number), " ".join(title.split()) or f"Lesson {number}")
    if not found:
        return []
    numbers = sorted(found)
    if numbers != list(range(1, len(numbers) + 1)):
        return []
    return [{"chapter": str(n), "title": found[n]} for n in numbers]


# ---- LLM parse ---------------------------------------------------------------
def parse_toc(toc_text: str, pin: Optional[tuple[str, int]] = None) -> list[dict]:
    prompt = PROMPT.replace("{toc}", toc_text[:12000])
    if pin:
        label, count = pin
        prompt += (f"\n\nتوجه: در این فهرست دقیقاً {count} سرفصل از نوع «{label}» وجود دارد. "
                   f"دقیقاً همان {count} سرفصل «{label}» را برگردان — نه کمتر، نه بیشتر، "
                   f"و هیچ سطح دیگری را وارد نکن.")
    reply = chat([{"role": "user", "content": prompt}],
                 max_tokens=3000, temperature=0.0, timeout=180)
    match = re.search(r"\{.*\}", reply, re.DOTALL)
    if not match:
        raise ValueError(f"no JSON in model reply: {reply[:200]!r}")
    return json.loads(match.group(0)).get("chapters", [])


# ---- deterministic gates -----------------------------------------------------
def regex_header_levels(toc_text: str) -> list[tuple[str, int]]:
    """How many headers of each kind the TOC text itself declares, e.g.
    [("فصل", 4), ("درس", 9)] — evidence straight from the book, used both to
    check the model and, when it disagrees, to tell it which level to return."""
    levels = [(label, len(set(pattern.findall(toc_text))))
              for label, pattern in _LABELLED_PATTERNS]
    return [(label, count) for label, count in levels if count]


def regex_chapter_count(toc_text: str) -> int:
    """The finest explicitly numbered level, as a target chapter count. These
    books nest درس inside فصل, and the finer level is the more useful one for
    the wizard — a learner picks a lesson, not a whole فصل."""
    levels = regex_header_levels(toc_text)
    return max((count for _, count in levels), default=0)


def target_level(toc_text: str) -> tuple[str, int]:
    """(label, count) of the level a retry should pin the model to."""
    levels = regex_header_levels(toc_text)
    return max(levels, key=lambda lc: lc[1], default=("سرفصل", 0))


def order_by_page(chapters: list[dict]) -> list[dict]:
    """Put chapters back into page order and renumber 1..N.

    Multi-column RTL text layers hand back the columns out of order — the
    فهرست of 12-family-boys lists «فصل دوم» before «فصل اول» — so the model
    faithfully returns a scrambled list. Page order is the book's real order, so
    sorting on it recovers the true sequence instead of rejecting a correct
    extraction. Only applied when the numbers are a clean permutation of 1..N;
    anything else is a genuine disagreement and stays for validate() to reject."""
    if any(not isinstance(c.get("page_start"), int) for c in chapters):
        return chapters
    numbers = sorted(c.get("chapter") for c in chapters
                     if isinstance(c.get("chapter"), int))
    if numbers != list(range(1, len(chapters) + 1)):
        return chapters
    ordered = sorted(chapters, key=lambda c: c["page_start"])
    return [{**c, "chapter": i + 1} for i, c in enumerate(ordered)]


def validate(chapters: list[dict], toc_text: str, page_count: int) -> list[str]:
    problems = []
    if not MIN_CHAPTERS <= len(chapters) <= MAX_CHAPTERS:
        problems.append(f"chapter count {len(chapters)} outside {MIN_CHAPTERS}..{MAX_CHAPTERS}")
        return problems

    numbers = [c.get("chapter") for c in chapters]
    if numbers != list(range(1, len(chapters) + 1)):
        problems.append(f"chapter numbers not contiguous 1..N: {numbers}")

    starts = [c.get("page_start") for c in chapters]
    if any(not isinstance(s, int) for s in starts):
        problems.append(f"non-integer page_start: {starts}")
    else:
        if starts != sorted(starts) or len(set(starts)) != len(starts):
            problems.append(f"page_start not strictly increasing: {starts}")
        if starts and starts[-1] > page_count:
            problems.append(f"last page_start {starts[-1]} exceeds pdf page count {page_count}")

    for c in chapters:
        title = (c.get("title") or "").strip()
        if not title:
            problems.append(f"chapter {c.get('chapter')} has an empty title")
        elif len(title) > MAX_TITLE_CHARS:
            problems.append(f"chapter {c.get('chapter')} title is {len(title)} chars")

    problems.extend(count_disagreements(len(chapters), toc_text))
    return problems


def count_disagreements(model_count: int, toc_text: str) -> list[str]:
    """Compare the model's chapter count against what the TOC text itself says.

    The regex sweep is a *lower bound*: these text layers mangle enough Persian
    ("بىست" for "بیست", a heading split across lines) that it silently misses
    headers, but it can never invent one. So a model returning *more* than the
    sweep found is ordinary — it read titles the regex could not. Two things
    are not ordinary:

      * returning fewer than the sweep proved are there — chapters were dropped;
      * returning about as many as two nesting levels added together — the
        classic failure where فصل and the درس inside it both come back as
        chapters. That one is recoverable by pinning the model to a level.
    """
    levels = regex_header_levels(toc_text)
    if not levels:
        return []
    counts = sorted((count for _, count in levels), reverse=True)
    best = counts[0]
    if model_count < best - 1:
        return [f"model returned {model_count} chapters but the فهرست names at least {best}"]
    if len(counts) >= 2 and abs(model_count - (counts[0] + counts[1])) <= 1:
        return [f"model returned {model_count}, which is the two nesting levels "
                f"({counts[0]} + {counts[1]}) merged"]
    return []


def to_config_entries(chapters: list[dict], page_count: int) -> list[dict]:
    """Config shape. page_end closes at the next chapter's start; the last one
    runs to the end of the book. These are the book's own printed numbers —
    printed_offset stays None, so nothing maps them onto PDF indices."""
    out = []
    for i, c in enumerate(chapters):
        start = c["page_start"]
        end = chapters[i + 1]["page_start"] - 1 if i + 1 < len(chapters) else page_count
        out.append({"chapter": str(c["chapter"]), "title": c["title"].strip(),
                    "page_start": start, "page_end": max(end, start)})
    return out


# ---- driver ------------------------------------------------------------------
def load_existing() -> dict:
    if os.path.exists(OUT_PATH):
        with open(OUT_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {}


def extract_one(book: dict) -> tuple[Optional[list[dict]], str]:
    doc = pdfium.PdfDocument(book_pdf_path(book))
    page_count = len(doc)
    toc_text, how = read_toc(book)
    if not toc_text.strip():
        swept = sweep_body_headings(book)
        if len(swept) >= MIN_CHAPTERS:
            return swept, f"[body-sweep] {len(swept)} chapters (no printed فهرست)"
        return None, "no TOC page and no numbered headings in the body"
    chapters = order_by_page(parse_toc(toc_text))
    problems = validate(chapters, toc_text, page_count)

    # The TOC states how many headers of each kind it carries, so when the
    # model's count does not match the level the book actually declares, ask
    # again pinned to that number — it comes from the book, not from us. This
    # rescues the two common misreads: merging فصل with the درس nested inside
    # it, and skipping the declared level to list its unlabelled sub-sections.
    label, count = target_level(toc_text)
    off_target = count >= MIN_CHAPTERS and abs(len(chapters) - count) > 1
    if problems or off_target:
        if count >= MIN_CHAPTERS:
            retried = order_by_page(parse_toc(toc_text, pin=(label, count)))
            if not validate(retried, toc_text, page_count) and len(retried) == count:
                return (to_config_entries(retried, page_count),
                        f"[{how}] {len(retried)} chapters (pinned to {count} «{label}»)")
        if problems:
            return None, f"[{how}] rejected: " + "; ".join(problems)
    return to_config_entries(chapters, page_count), f"[{how}] {len(chapters)} chapters"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("books", nargs="+", help="book ids, or 'all' for every book with no chapters")
    ap.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    args = ap.parse_args()

    registry = {b["book_id"]: b for b in get_books_meta()}
    if args.books == ["all"]:
        targets = [b for b in registry.values() if not b.get("chapters")]
    else:
        targets = [registry[b] for b in args.books if b in registry]
        unknown = [b for b in args.books if b not in registry]
        for b in unknown:
            print(f"  ?  {b}: not in the book registry")

    results = load_existing()
    ok = failed = 0
    for book in targets:
        book_id = book["book_id"]
        try:
            chapters, note = extract_one(book)
        except Exception as e:                       # network, JSON, PDF — all reportable
            chapters, note = None, f"error: {type(e).__name__}: {e}"
        if chapters:
            ok += 1
            results[book_id] = {"chapters": chapters, "source": "printed فهرست", "note": note}
            print(f"  ✓  {book_id:26} {note}")
        else:
            failed += 1
            print(f"  ✗  {book_id:26} {note}")
        sys.stdout.flush()

    print(f"\n{ok} extracted, {failed} rejected")
    if args.dry_run:
        print("(dry run — nothing written)")
        return 0
    if ok:
        with open(OUT_PATH, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2, sort_keys=True)
        print(f"wrote {OUT_PATH} ({len(results)} books)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
