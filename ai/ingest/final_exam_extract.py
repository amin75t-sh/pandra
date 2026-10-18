# ai/ingest/final_exam_extract.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Vision readings of exam pages -> matched (question, official answer) pairs.

Nothing here fails an exam for one bad page or one missing answer: the output
is a DRAFT that a person reviews, so every gap becomes a Persian warning on the
exam instead of an exception. The vision call is injected (`read_page`) so the
whole module is testable offline."""
import math
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from ai.ingest.final_exam_pages import RenderedPage

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_SOURCE_FA = {"questions": "فایل سؤال", "key": "فایل راهنما", "combined": "فایل"}
PAGE_KINDS = ("questions", "key", "other")


def normalize_label(raw) -> str:
    """«۳», "3", " 3) " all name row 3 — the guide and the paper rarely agree on digits."""
    return re.sub(r"[\s\-–—.():]+", "", str(raw or "").translate(_DIGITS))


def to_number(raw) -> Optional[float]:
    """Scores are printed as ۱/۷۵ — a slash is the Persian decimal point."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        value = float(raw)
    else:
        text = str(raw).translate(_DIGITS).replace("/", ".").replace("٫", ".").strip()
        try:
            value = float(text)
        except ValueError:
            return None
    return value if math.isfinite(value) else None


@dataclass
class Figure:
    page_index: int
    source: str
    bbox: list


@dataclass
class _Question:
    label: str
    body_md: str
    max_score: Optional[float]
    figures: list = field(default_factory=list)


@dataclass
class _Answer:
    label: str
    answer_md: str
    pages: list = field(default_factory=list)


@dataclass
class _Reading:
    kind: str
    questions: list
    answers: list


@dataclass
class MatchedQuestion:
    position: int
    label: str
    body_md: str
    max_score: float
    figures: list
    answer_md: str
    book_pages: list


@dataclass
class Extraction:
    questions: list
    warnings: list


def _parse(data: dict, page: RenderedPage, where: str = "") -> tuple[_Reading, list]:
    """(reading, warnings). Only an unknown page_kind or a non-dict reply fails
    the page; a bad row is skipped with a warning."""
    if not isinstance(data, dict):
        raise ValueError("پاسخ بینایی معتبر نبود")
    kind = data.get("page_kind")
    if kind not in PAGE_KINDS:
        raise ValueError(f"unknown page_kind {kind!r}")
    skipped = f"{where}: یک ردیف بدون شماره یا متن نادیده گرفته شد."
    warnings, questions = [], []
    for q in data.get("questions") or []:
        if not isinstance(q, dict):
            warnings.append(skipped)
            continue
        label, body = normalize_label(q.get("label")), str(q.get("body_md") or "").strip()
        figures = [Figure(page.index, page.source, list(f["bbox"]))
                   for f in (q.get("figures") or [])
                   if isinstance(f, dict) and isinstance(f.get("bbox"), list) and len(f["bbox"]) == 4]
        if not label or not (body or figures):   # a figure-only continuation row is legal
            warnings.append(skipped)
            continue
        questions.append(_Question(label, body, to_number(q.get("max_score")), figures))
    answers = []
    for a in data.get("answers") or []:
        if not isinstance(a, dict):
            warnings.append(skipped)
            continue
        label, text = normalize_label(a.get("label")), str(a.get("answer_md") or "").strip()
        if not label or not text:
            warnings.append(skipped)
            continue
        pages = [int(n) for n in (to_number(p) for p in (a.get("pages") or [])) if n and n > 0]
        answers.append(_Answer(label, text, pages))
    return _Reading(kind, questions, answers), warnings


def _merge_by_label(items, merge):
    out, index = [], {}
    for item in items:
        if item.label in index:
            merge(out[index[item.label]], item)
        else:
            index[item.label] = len(out)
            out.append(item)
    return out


def _merge_question(a: _Question, b: _Question) -> None:
    a.body_md = "\n\n".join(t for t in (a.body_md, b.body_md) if t)
    a.figures += b.figures
    if a.max_score is None:
        a.max_score = b.max_score


def _merge_answer(a: _Answer, b: _Answer) -> None:
    a.answer_md = f"{a.answer_md}\n\n{b.answer_md}"
    a.pages += [p for p in b.pages if p not in a.pages]


def _match(questions, answers: dict, total_score: float) -> Extraction:
    warnings, out = [], []
    for position, q in enumerate(questions, start=1):
        ans = answers.get(q.label)
        if ans is None:
            warnings.append(f"سؤال {q.label}: پاسخی در راهنمای تصحیح پیدا نشد.")
        if q.max_score is None:
            warnings.append(f"سؤال {q.label}: بارم خوانده نشد.")
        out.append(MatchedQuestion(position, q.label, q.body_md, q.max_score or 0.0, q.figures,
                                   ans.answer_md if ans else "", list(ans.pages) if ans else []))
    labels = {q.label for q in questions}
    warnings += [f"پاسخ {label}: سؤالی با این شماره پیدا نشد." for label in answers if label not in labels]
    total = sum(m.max_score for m in out)
    if abs(total - total_score) > 1e-6:
        warnings.append(f"جمع بارم‌ها {total:g} است، نه {total_score:g}.")
    return Extraction(out, warnings)


def _row_cut(image) -> float:
    """Where to split a page in two, as a fraction of its height: the full-width
    table rule nearest the middle, so no question row is cut in half. Exam pages
    are one big table; with no rule found, the middle."""
    gray = image.convert("L")
    w, h = gray.size
    px = gray.load()
    best = None
    for y in range(int(h * 0.3), int(h * 0.7)):
        dark = sum(1 for x in range(0, w, 4) if px[x, y] < 110)
        if dark >= 0.7 * (w // 4) and (best is None or abs(y - h / 2) < abs(best - h / 2)):
            best = y
    return (best if best is not None else h // 2) / h


def _read_in_halves(page: RenderedPage, read_page: Callable[[RenderedPage], dict]) -> dict:
    """Read a page as its top and bottom half. Gemini refuses some whole exam
    pages (finish_reason content_filter) yet reads each half; figure boxes come
    back in half-page fractions and are mapped onto the whole page."""
    w, h = page.image.size
    cut = _row_cut(page.image)
    merged = {"page_kind": None, "questions": [], "answers": []}
    for top, bottom in ((0.0, cut), (cut, 1.0)):
        half = RenderedPage(page.index, page.source,
                            page.image.crop((0, int(top * h), w, int(bottom * h))))
        data = read_page(half)
        if not isinstance(data, dict):
            raise ValueError("پاسخ بینایی معتبر نبود")
        merged["page_kind"] = merged["page_kind"] or data.get("page_kind")
        for q in data.get("questions") or []:
            for f in (q.get("figures") or []) if isinstance(q, dict) else []:
                b = f.get("bbox") if isinstance(f, dict) else None
                if isinstance(b, list) and len(b) == 4:
                    f["bbox"] = [b[0], top + float(b[1]) * (bottom - top),
                                 b[2], top + float(b[3]) * (bottom - top)]
            merged["questions"].append(q)
        merged["answers"] += data.get("answers") or []
    return merged


def extract_exam(pages: list[RenderedPage], read_page: Callable[[RenderedPage], dict],
                 total_score: float = 20.0) -> Extraction:
    readings, warnings = [], []
    for page in pages:
        where = f"{_SOURCE_FA.get(page.source, 'فایل')} صفحهٔ {page.index + 1}"
        try:
            try:
                data = read_page(page)
            except Exception as exc:
                if "content_filter" not in str(exc):
                    raise
                data = _read_in_halves(page, read_page)
                warnings.append(f"{where}: کل صفحه فیلتر شد؛ دو نیمه جدا خوانده شد — "
                                f"سؤالِ مرزِ دو نیمه را بازبینی کن.")
            reading, row_warnings = _parse(data, page, where)
        except Exception as exc:   # one bad page must not lose the rest of the exam
            warnings.append(f"{where}: خوانده نشد ({exc}).")
            continue
        warnings += row_warnings
        if {page.source, reading.kind} == {"questions", "key"}:   # a guide page in the question file, or vice versa
            warnings.append(f"{where}: نوع صفحه با فایل جور نیست ({reading.kind}).")
        readings.append(reading)
    questions = _merge_by_label([q for r in readings if r.kind == "questions" for q in r.questions],
                                _merge_question)
    answers = {a.label: a for a in _merge_by_label(
        [a for r in readings if r.kind == "key" for a in r.answers], _merge_answer)}
    result = _match(questions, answers, total_score)
    result.warnings = warnings + result.warnings
    return result
