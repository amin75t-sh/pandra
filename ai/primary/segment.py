#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Segmentation of primary pages into educational units and parent contexts.

Rules are driven by per-subject profiles: section/activity headings start a
parent section, numbered questions become independent child units (so the same
number in two sections keeps two different parents), experiments keep their
steps together, and long text is split only at sentence/line boundaries.
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ai.primary.profiles import get_profile, max_chars_for
from ai.primary.review import normalize_title
from ai.primary.units import (
    Unit, compute_content_hash, make_unit_id,
)

_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_NUM_RE = re.compile(r"^([0-9]{1,2})\s*(?:ـ+|[\.\-–—\):])\s*(.*)$")
_WORD_NUM_RE = re.compile(
    r"^(?:سؤال|پرسش|تمرین|فعالیت|آزمایش|شماره)\s*([0-9]{1,2})\s*[:\-–]?\s*(.*)$")
_SUBPART_RE = re.compile(r"^(الف|ب|پ|ت|ث|ج|چ|ح|خ)\s*[\)\-–]\s*")
_VISUAL_RE = re.compile(r"(شکل|تصویر|نمودار|نقشه|عکس|جدول|رنگ کنید|رنگ بزن)")
_ANSWER_SPACE_RE = re.compile(r"^[\s_\.\-—]{4,}$")
_TERMINAL = tuple(".!؟?؛")
_CONNECTORS = ("و", "یا", "که", "تا", "با", "برای", "از", "به", "در", "اگر")

# Ordered marker regexes on the normalized heading line.
_MARKERS = [
    (re.compile(r"^ایستگاه\s*فکر$"), "ایستگاه فکر", "thinking_station"),
    (re.compile(r"^فرهنگ\s*نوشتن$"), "فرهنگ نوشتن", "exercise"),
    (re.compile(r"^مرور\s*فصل$"), "مرور فصل", "exercise"),
    (re.compile(r"^کار\s*در\s*کلاس$"), "کار در کلاس", "exercise"),
    (re.compile(r"^تمرین(?:\s*ها|\s*های)?(?:\s*[0-9]+)?$"), "تمرین", "exercise"),
    (re.compile(r"^[^ ]*\s*فعالیت(?:\s*[0-9]+)?$"), "فعالیت", "activity"),
    (re.compile(r"^آزمایش(?:\s*[0-9]+)?$"), "آزمایش", "experiment"),
    (re.compile(r"^کاوشگری$"), "کاوشگری", "experiment"),
    (re.compile(r"^مثال(?:\s*[0-9]+)?$"), "مثال", "example"),
    (re.compile(r"^بخوان\s*و\s*(?:حفظ|بنویس|بخوان)\s*کن$"), "بخوان و حفظ کن", "poetry"),
    (re.compile(r"^شعر(?:\s*خوانی)?$"), "شعر", "poetry"),
    (re.compile(r"^هم[\u200c\s]*فکری\s*کنید(?:\s*و\s*پاسخ\s*دهید)?$"), "هم‌فکری کنید", "question"),
    (re.compile(r"^فکر\s*کنید$"), "فکر کنید", "question"),
    (re.compile(r"^(?:پرسش\s*و\s*پاسخ|پرسش\s*ها)$"), "پرسش و پاسخ", "question"),
    (re.compile(r"^خود\s*را\s*بیازمایید$"), "خود را بیازمایید", "question"),
    (re.compile(r"^(?:داستان|حکایت|داستانک)$"), "داستان", "narrative"),
    (re.compile(r"^(?:دانش\s*زبانی|واژه\s*آموزی|واژگان)$"), "واژه‌ها", "vocabulary"),
    (re.compile(r"^درک\s*مطلب$"), "درک مطلب", "question"),
    (re.compile(r"^پیام$"), "پیام", "explanation"),
    (re.compile(r"^پروژه$"), "پروژه", "activity"),
]
_EXERCISE_HINTS = {"exercise"}
_SPLIT_HINTS = {"exercise", "question", "example"}


@dataclass
class _Line:
    text: str
    bbox: List[float]
    pdf_page: int
    printed_page: Optional[int]
    order: int
    block_heading: bool
    first_in_block: bool
    chapter_id: Optional[str]
    lesson_id: Optional[str]
    page_source_order: int
    bbox_provenance: str = "real"


@dataclass
class _Draft:
    lines: List[_Line]
    kind: str
    exercise_no: Optional[str]
    section: str
    section_hint: str
    first_order: int
    unit_id: str = ""
    parent_id: Optional[str] = None
    part: Optional[str] = None
    ordinal: int = 0


def _live_lines(pages) -> List[_Line]:
    out: List[_Line] = []
    for page in pages:
        # structural (cover/TOC) and blank pages carry no teaching units
        if getattr(page, "status", "content") in ("structural", "blank"):
            continue
        blocks = list(page.blocks or [])
        blocks.sort(key=lambda b: b.get("reading_order", 0))
        order = 0
        for block in blocks:
            if block.get("kind") != "text":
                continue
            line_boxes = block.get("line_boxes") or []
            if not line_boxes:
                lines = block.get("lines") or [block.get("text") or ""]
                line_boxes = [{"text": t, "bbox": block.get("bbox", [0, 0, 1, 1])}
                              for t in lines if t]
            for idx, lb in enumerate(line_boxes):
                text = str(lb.get("text") or "").strip()
                if not text:
                    order += 1
                    continue
                prov = (lb.get("bbox_provenance") or block.get("bbox_provenance")
                        or "real")
                out.append(_Line(
                    text=text, bbox=list(lb.get("bbox") or block.get("bbox", [0, 0, 1, 1])),
                    pdf_page=page.pdf_page, printed_page=page.printed_page,
                    order=order, block_heading=bool(block.get("is_heading")),
                    first_in_block=(idx == 0), chapter_id=page.chapter_id,
                    lesson_id=page.lesson_id, page_source_order=order,
                    bbox_provenance=str(prov),
                ))
                order += 1
    return out


def _normalize_for_match(text: str) -> str:
    norm = normalize_title(text)["display"] or ""
    norm = norm.translate(_FA_DIGITS)
    return norm.strip(" :-–—")


def _match_marker(line: _Line) -> Optional[Tuple[str, str]]:
    normalized = _normalize_for_match(line.text)
    if not normalized or len(normalized) > 45:
        return None
    for pattern, label, hint in _MARKERS:
        if pattern.match(normalized):
            return label, hint
    return None


def _is_heading(line: _Line) -> bool:
    return bool(line.block_heading and line.first_in_block
                and len(line.text.strip()) <= 80)


def _exercise_number(line: _Line, allow_plain: bool = False) -> Optional[Tuple[str, str]]:
    normalized = line.text.strip().translate(_FA_DIGITS)
    # Real textbook layouts mark numbered items with a tatweel: «١ــ»، «٢ــ».
    # It may be reordered after leading fraction digits («8      ١ــ کسر»), so
    # prefer it over any leading number.
    marker = re.search(r"(?:^|[\s،,;؛:\.\-–—])([0-9]{1,2})\s*ــ+", normalized)
    if marker:
        num = int(marker.group(1))
        if 1 <= num <= 40:
            return str(num), normalized[marker.end():]
    m = _NUM_RE.match(normalized)
    if m:
        num, rest = m.group(1), m.group(2)
        if rest and rest[0].isdigit():
            return None  # time-like "10:30" or decimal fragment
        if 1 <= int(num) <= 99:
            return str(int(num)), rest
    m = _WORD_NUM_RE.match(normalized)
    if m:
        return str(int(m.group(1))), m.group(2)
    return None


def _clean_search(text: str) -> str:
    text = re.sub(r"_{2,}", " ", text)
    text = text.replace("\u200f", " ").replace("\u200e", " ")
    return re.sub(r"\s+", " ", text).strip()


def _continuation_evidence(prev_text: str, next_line: _Line, current_kind: str) -> bool:
    prev = prev_text.rstrip()
    if not prev:
        return False
    if current_kind == "poetry":
        return True
    if prev[-1] in _TERMINAL:
        return False
    last_word = re.split(r"\s+", prev)[-1].strip("،,")
    if last_word in _CONNECTORS:
        return True
    # no terminal punctuation at the page break is itself evidence of a
    # sentence continuing on the next page
    return prev[-1] not in ".!؟?؛:\"»)]"


def _split_text_semantic(raw_text: str, max_chars: int) -> List[str]:
    """Split on sentence/line/word boundaries, preserving every character."""
    if len(raw_text) <= max_chars:
        return [raw_text]
    parts: List[str] = []
    start = 0
    n = len(raw_text)
    sentence_end = re.compile(r"[.!؟?؛]\s*|\n")
    while start < n:
        if n - start <= max_chars:
            parts.append(raw_text[start:])
            break
        window = raw_text[start:start + max_chars]
        cut = -1
        for m in sentence_end.finditer(window):
            if m.end() > 0:
                cut = m.end()
        if cut <= 0:
            m = re.search(r"\s+", window[::-1])
            if m:
                cut = max_chars - m.start()
        if cut <= 0:
            cut = max_chars
        cut = start + cut
        if cut >= n:
            parts.append(raw_text[start:])
            break
        # make sure a split never leaves an all-whitespace tail
        parts.append(raw_text[start:cut])
        start = cut
    return [p for p in parts if p != ""]


def _spans_for_lines(lines: List[_Line]) -> List[Dict]:
    discard = object()
    seen = set()
    spans = []
    for ln in lines:
        key = (ln.pdf_page, ln.order)
        if key in seen:
            continue
        seen.add(key)
        spans.append({
            "pdf_page": ln.pdf_page,
            "printed_page": ln.printed_page,
            "order": ln.order,
            "bbox": [float(v) for v in ln.bbox],
            "bbox_provenance": ln.bbox_provenance,
        })
    return spans


def _bbox_of(spans: List[Dict]) -> List[float]:
    return [
        min(s["bbox"][0] for s in spans),
        min(s["bbox"][1] for s in spans),
        max(s["bbox"][2] for s in spans),
        max(s["bbox"][3] for s in spans),
    ]


def _spans_for_part(all_lines: List[_Line], full_text: str, part: str) -> List[_Line]:
    """Approximate line ownership for a split part by character range."""
    start = full_text.find(part)
    if start < 0:
        return list(all_lines)
    end = start + len(part)
    chosen: List[_Line] = []
    offset = 0
    for ln in all_lines:
        ln_start = offset
        ln_end = offset + len(ln.text) + 1  # newline separator
        if ln_end > start and ln_start < end:
            chosen.append(ln)
        offset = ln_end
    return chosen or list(all_lines)


class _Segmenter:
    def __init__(self, book, profile):
        self.book = book
        self.profile = profile
        self.units: List[Unit] = []
        self.page_counters: Dict[Tuple[int, str], int] = {}
        self.sequence = 0
        self.section: Optional[Dict] = None
        self.current_draft: Optional[_Draft] = None
        self.chapter_titles: Dict[str, str] = {}
        self.lesson_titles: Dict[str, str] = {}
        code = getattr(book, "code", None)
        if code:
            try:
                from ai.primary.outline import outline_from_map
                from ai.primary.review import load_page_map
                page_map = load_page_map(str(code))
                if page_map and (page_map.get("chapters") or page_map.get("lessons")):
                    outline = outline_from_map(getattr(book, "book_id", ""), page_map)
                    self.chapter_titles = {
                        c["chapter_id"]: c["title"] for c in outline["chapters"]}
                    self.lesson_titles = {
                        l["lesson_id"]: l["title"] for l in outline["lessons"]}
            except Exception:  # noqa: BLE001 -- titles are enrichment only
                self.chapter_titles, self.lesson_titles = {}, {}

    def _structure_titles(self, chapter_id, lesson_id) -> str:
        return " ".join(x for x in (
            self.chapter_titles.get(str(chapter_id or ""), ""),
            self.lesson_titles.get(str(lesson_id or ""), "")) if x)

    # ---- section management ----------------------------------------------
    def _open_section(self, label: str, hint: str, line: _Line):
        self._close_section()
        key = (line.pdf_page, f"section:{label}")
        ordinal = self.page_counters.get(key, 0)
        self.page_counters[key] = ordinal + 1
        self.section = {
            "label": label, "hint": hint, "start_page": line.pdf_page,
            "start_chapter": line.chapter_id, "start_lesson": line.lesson_id,
            "section_ordinal": ordinal, "children": [], "seen_numbers": set(),
            "implicit": False, "title_lines": [],
        }

    def _open_implicit_section(self, line: _Line):
        label = f"صفحه {line.printed_page or line.pdf_page}"
        key = (line.pdf_page, "implicit")
        ordinal = self.page_counters.get(key, 0)
        self.page_counters[key] = ordinal + 1
        self.section = {
            "label": label, "hint": "default", "start_page": line.pdf_page,
            "start_chapter": line.chapter_id, "start_lesson": line.lesson_id,
            "section_ordinal": ordinal, "children": [], "seen_numbers": set(),
            "implicit": True, "title_lines": [],
        }

    def _ensure_section(self, line: _Line):
        if self.section is None:
            self._open_implicit_section(line)
        elif self.section.get("implicit") and self.section["start_page"] != line.pdf_page:
            self._open_implicit_section(line)

    # ---- draft management ------------------------------------------------
    def _kind_for_hint(self, hint: str) -> str:
        subject = self.book.subject_id
        if hint == "thinking_station":
            return "thinking_station"
        if hint == "experiment":
            return "experiment"
        if hint == "activity":
            return "experiment" if subject == "science" else "activity"
        if hint in ("exercise", "question", "example"):
            return hint
        if hint == "poetry":
            return "poetry"
        if hint == "vocabulary":
            return "vocabulary"
        if hint == "narrative":
            return "narrative" if subject == "farsi" else "story"
        if hint == "default":
            return self.profile.get("default_kind", "explanation")
        return self.profile.get("default_kind", "explanation")

    def _split_on_numbers(self, hint: str) -> bool:
        if hint in _SPLIT_HINTS:
            return True
        if hint == "activity":
            return self.book.subject_id != "science"
        return False

    def _flush_draft(self):
        draft = self.current_draft
        if draft is None:
            return
        self.current_draft = None
        lines = [ln for ln in draft.lines if not _ANSWER_SPACE_RE.match(ln.text)]
        if not lines:
            return
        raw_text = "\n".join(ln.text for ln in lines)
        if not raw_text.strip():
            return
        max_chars = max_chars_for(self.book.subject_id, draft.kind)
        if draft.kind == "exercise" and self.book.subject_id == "science" and draft.section_hint == "activity":
            max_chars = max_chars_for(self.book.subject_id, "experiment")
        review_status = "auto"
        review_reason = None
        confidence = 0.9 if draft.exercise_no else 0.8
        if draft.exercise_no and draft.exercise_no in self.section["seen_numbers"]:
            review_status = "needs_review"
            review_reason = "duplicate_exercise_no_in_section"
            confidence = 0.6
        elif draft.exercise_no:
            self.section["seen_numbers"].add(draft.exercise_no)

        if len(raw_text) > max_chars:
            parts = _split_text_semantic(raw_text, max_chars)
            for idx, part in enumerate(parts):
                part_lines = _spans_for_part(lines, raw_text, part)
                self._emit_unit(
                    raw_text=part, lines=part_lines, kind=draft.kind,
                    exercise_no=draft.exercise_no, section_label=draft.section,
                    section_hint=draft.section_hint, first_line=part_lines[0],
                    part=str(idx + 1), confidence=confidence,
                    review_status=review_status if idx == 0 else "auto",
                    review_reason=review_reason if idx == 0 else None,
                    draft_ordinal=draft.ordinal,
                )
        else:
            self._emit_unit(
                raw_text=raw_text, lines=lines, kind=draft.kind,
                exercise_no=draft.exercise_no, section_label=draft.section,
                section_hint=draft.section_hint, first_line=lines[0],
                part=None, confidence=confidence, review_status=review_status,
                review_reason=review_reason, draft_ordinal=draft.ordinal,
            )

    def _start_draft(self, line: _Line, *, kind=None, exercise_no=None):
        self._ensure_section(line)
        hint = self.section["hint"]
        kind = kind or self._kind_for_hint(hint)
        ordinal = self.section["children"].__len__()
        self.current_draft = _Draft(
            lines=[line], kind=kind, exercise_no=exercise_no,
            section=self.section["label"], section_hint=hint,
            first_order=line.order, ordinal=ordinal,
        )

    def _emit_unit(self, *, raw_text, lines, kind, exercise_no, section_label,
                   section_hint, first_line, part, confidence, review_status,
                   review_reason, draft_ordinal):
        spans = _spans_for_lines(lines)
        bbox = _bbox_of(spans)
        pdf_page = spans[0]["pdf_page"]
        printed_page = spans[0]["printed_page"]
        key = (pdf_page, f"unit:{kind}:{exercise_no or ''}:{part or ''}")
        ordinal = self.page_counters.get(key, 0)
        self.page_counters[key] = ordinal + 1
        unit_id = make_unit_id(self.book.book_id, pdf_page, spans[0]["order"],
                               kind, exercise_no, part, ordinal)
        requires_visual = bool(_VISUAL_RE.search(raw_text))
        clean = _clean_search(raw_text)
        structure_titles = self._structure_titles(first_line.chapter_id, first_line.lesson_id)
        search_text = " ".join(x for x in (
            self.book.display_title, structure_titles, section_label or "", clean)
            if x).strip()
        provenance = ("estimated" if any(
            sp.get("bbox_provenance") == "estimated" for sp in spans) else "real")
        self.section["children"].append({
            "unit_id": unit_id, "raw_text": raw_text, "spans": spans,
            "bbox": bbox, "bbox_provenance": provenance,
            "kind": kind, "exercise_no": exercise_no,
            "part": part, "first_line": first_line, "section": section_label,
            "requires_visual": requires_visual, "search_text": search_text,
            "confidence": confidence, "review_status": review_status,
            "review_reason": review_reason, "pdf_page": pdf_page,
            "printed_page": printed_page,
            "chapter_id": first_line.chapter_id, "lesson_id": first_line.lesson_id,
        })

    def _close_draft_at_section_boundary(self):
        self._flush_draft()

    def _close_section(self):
        self._flush_draft()
        section = self.section
        self.section = None
        if not section:
            return
        children = section["children"]
        if not children:
            return
        self._finalize_section(section)

    def _finalize_section(self, section: Dict):
        label = section["label"]
        children = section["children"]
        # group children into contiguous parent contexts up to 3000 chars
        groups: List[List[Dict]] = []
        current: List[Dict] = []
        size = len(label) + 1
        for child in children:
            add = len(child["raw_text"]) + 1
            if current and size + add > 3000:
                groups.append(current)
                current = []
                size = len(label) + 1
            current.append(child)
            size += add
        if current:
            groups.append(current)

        for group_index, group in enumerate(groups):
            first = group[0]
            first_line: _Line = first["first_line"]
            part = str(group_index + 1) if len(groups) > 1 else None
            key = (first_line.pdf_page, f"section-unit:{label}:{part or ''}")
            ordinal = self.page_counters.get(key, 0)
            self.page_counters[key] = ordinal + 1
            first_span = first["spans"][0]
            parent_id = make_unit_id(
                self.book.book_id, first_span["pdf_page"], first_span["order"],
                "section", None, part, ordinal)
            spans = []
            for child in group:
                spans.extend(child["spans"])
            spans.sort(key=lambda s: (s["pdf_page"], s["order"]))
            parent_text = (label + "\n" if label and not section.get("implicit") else "") + \
                "\n".join(child["raw_text"] for child in group)
            # union all spans without duplicates
            seen = set()
            union_spans = []
            for span in spans:
                k = (span["pdf_page"], span["order"], tuple(span["bbox"]))
                if k not in seen:
                    seen.add(k)
                    union_spans.append(span)
            parent_requires = any(c["requires_visual"] for c in group)
            parent_structure_titles = self._structure_titles(
                first_line.chapter_id, first_line.lesson_id)
            parent_search = " ".join(x for x in (
                self.book.display_title, parent_structure_titles, label or "",
                _clean_search("\n".join(c["raw_text"] for c in group))) if x).strip()
            parent = Unit(
                unit_id=parent_id, parent_id=None, book_id=self.book.book_id,
                education_level="primary", academic_year=self.book.academic_year,
                grade=self.book.grade, subject_id=self.book.subject_id,
                chapter_id=first_line.chapter_id, lesson_id=first_line.lesson_id,
                section=label, exercise_no=None, part=part, kind="section",
                sequence=0, pdf_page=first["pdf_page"],
                printed_page=first["printed_page"], bbox=_bbox_of(union_spans),
                spans=union_spans, figure_ids=[], requires_visual=parent_requires,
                raw_text=parent_text, search_text=parent_search,
                source_sha256=self.book.sha256, content_hash="",
                method="layout_rules", confidence=0.9, review_status="auto",
                bbox_provenance=("estimated" if any(
                    sp.get("bbox_provenance") == "estimated" for sp in union_spans)
                    else "real"),
            )
            parent.content_hash = compute_content_hash(
                raw_text=parent.raw_text, figure_ids=[], parent_id=None,
                kind="section", exercise_no=None, part=part, spans=parent.spans)
            self.units.append(parent)
            for child in group:
                unit = Unit(
                    unit_id=child["unit_id"], parent_id=parent_id,
                    book_id=self.book.book_id, education_level="primary",
                    academic_year=self.book.academic_year, grade=self.book.grade,
                    subject_id=self.book.subject_id, chapter_id=child["chapter_id"],
                    lesson_id=child["lesson_id"], section=label,
                    exercise_no=child["exercise_no"], part=child["part"],
                    kind=child["kind"], sequence=0, pdf_page=child["pdf_page"],
                    printed_page=child["printed_page"], bbox=child["bbox"],
                    spans=child["spans"], figure_ids=[], requires_visual=child["requires_visual"],
                    raw_text=child["raw_text"], search_text=child["search_text"],
                    source_sha256=self.book.sha256, content_hash="",
                    method="layout_rules", confidence=child["confidence"],
                    review_status=child["review_status"],
                    review_reason=child["review_reason"],
                    bbox_provenance=child.get("bbox_provenance", "real"),
                )
                unit.content_hash = compute_content_hash(
                    raw_text=unit.raw_text, figure_ids=unit.figure_ids,
                    parent_id=parent_id, kind=unit.kind,
                    exercise_no=unit.exercise_no, part=unit.part, spans=unit.spans)
                self.units.append(unit)

    # ---- main feed -------------------------------------------------------
    def feed(self, lines: List[_Line]):
        prev_page = None
        for line in lines:
            marker = _match_marker(line)
            if marker:
                self._open_section(marker[0], marker[1], line)
                self.section["title_lines"].append(line)
                continue
            if _is_heading(line) and _exercise_number(line) is None:
                # a real heading starts a new section unless it is a numbered item
                self._open_section(line.text.strip(), "default", line)
                self.section["title_lines"].append(line)
                continue
            if self.section is None:
                self._open_implicit_section(line)
            elif self.section.get("implicit") and self.section["start_page"] != line.pdf_page:
                self._open_implicit_section(line)
            hint = self.section["hint"]

            # page boundary: continue the open unit only with evidence
            if self.current_draft is not None and prev_page is not None \
                    and line.pdf_page != prev_page:
                prev_text = self.current_draft.lines[-1].text
                if not _continuation_evidence(prev_text, line, self.current_draft.kind):
                    self._flush_draft()

            if _SUBPART_RE.match(line.text.strip()) and self.current_draft is not None:
                self.current_draft.lines.append(line)
                prev_page = line.pdf_page
                continue

            if self._split_on_numbers(hint):
                allow_plain = line.first_in_block or self.current_draft is None or \
                    (self.current_draft is not None and
                     self.current_draft.lines[-1].text.rstrip()[-1:] in _TERMINAL)
                numbered = _exercise_number(line, allow_plain=allow_plain)
                if numbered:
                    exercise_no = numbered[0]
                    self._flush_draft()
                    self._start_draft(line, kind=self._kind_for_hint(hint),
                                      exercise_no=exercise_no)
                    prev_page = line.pdf_page
                    continue

            if self.current_draft is None:
                self._start_draft(line)
            else:
                self.current_draft.lines.append(line)
            prev_page = line.pdf_page
        self._close_section()

    def finish(self) -> List[Unit]:
        for seq, unit in enumerate(self.units):
            unit.sequence = seq
        return self.units


def segment(pages, book) -> List[Unit]:
    """Segment ordered Pages into deterministic Unit objects (parents + children)."""
    profile = get_profile(book.subject_id)
    seg = _Segmenter(book, profile)
    seg.feed(_live_lines(pages))
    return seg.finish()
