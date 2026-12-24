#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Derive reviewed chapter/lesson ranges from TOC lines and page headings."""
import re
from typing import Dict, List, Optional, Tuple

from ai.primary.review import normalize_title, resolve_printed_page

_FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_ORD = ("اول|دوم|سوم|چهارم|پنجم|ششم|هفتم|هشتم|نهم|دهم|یازدهم|دوازدهم|"
        "سیزدهم|چهاردهم|پانزدهم|شانزدهم|هفدهم|هجدهم|نوزدهم|بیستم")
_KEY = r"(فصل|درس|بخش|واحد)"
_NUM = rf"(?:[0-9]+|{_ORD})"

_LEAD_RE = re.compile(
    rf"^([0-9]{{1,3}})\s*{_KEY}(?![\u0600-\u06FF])\s*({_NUM})?\s*[:.\-–]*\s*(.+?)\s*$")
_PREFIX_RE = re.compile(
    rf"^{_KEY}\s*({_NUM})?\s*[:.\-–]*\s*(.*?)\s*(?:[\.\s]\s*([0-9]{{1,3}}))?\s*$")
_LEADER_RE = re.compile(
    rf"^{_KEY}\s*({_NUM})?\s*[:.\-–]*\s*(.*?)\s*\.{{2,}}\s*([0-9]{{1,3}})\s*$")
_REVERSED_RE = re.compile(rf"^(.+?)\s*([0-9]{{1,2}}|{_ORD})\s*{_KEY}\s*$")


def _clean(text: str) -> str:
    text = str(text or "").translate(_FA)
    text = re.sub(r"[\x00-\x1f\x7f\u200a\u200b\u200c\u200e\u200f\u202a-\u202e]", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .:ـ-–—")
    return text


def _parse_line(raw: str) -> Optional[Tuple[str, Optional[str], str, Optional[int]]]:
    text = _clean(raw)
    if not text or len(text) > 90:
        return None
    if "فهرست" in text:
        return None
    m = _LEADER_RE.match(text)
    if m:
        kind, num, title, page = m.group(1), m.group(2), m.group(3), int(m.group(4))
        return kind, num, title.strip(" .:ـ-–—"), page
    m = _LEAD_RE.match(text)
    if m:
        page, kind, num, title = int(m.group(1)), m.group(2), m.group(3), m.group(4)
        return kind, num, title.strip(" .:ـ-–—"), page
    m = _PREFIX_RE.match(text)
    if m:
        kind, num, title, page = m.group(1), m.group(2), (m.group(3) or ""), m.group(4)
        if page is not None:
            page = int(page)
        title = title.strip(" .:ـ-–—")
        # a body sentence starting with «در»/«فصل» etc is rejected by length or
        # by the trailing-number requirement for TOC-like hits
        if len(title) > 65:
            return None
        if page is None and not num and (not title or len(title) > 50):
            return None
        return kind, num, title, page
    m = _REVERSED_RE.match(text)
    if m:
        title, num, kind = m.group(1).strip(" .:ـ-–—"), m.group(2), m.group(3)
        if title and len(title) <= 60:
            return kind, num, title, None
    return None


def _printed_to_pdf(printed: int, page_map: Dict) -> Optional[int]:
    for seg in page_map.get("segments") or []:
        try:
            off = seg.get("offset")
            if off is None:
                continue
            pdf = printed - int(off)
            if int(seg["from_pdf"]) <= pdf <= int(seg["to_pdf"]):
                return pdf
        except (KeyError, TypeError, ValueError):
            continue
    return None


def _has_persian(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" for ch in text)


def _page_lines(row: Dict) -> List[Dict]:
    out = []
    for block in row.get("blocks") or []:
        if block.get("kind") != "text":
            continue
        heading = bool(block.get("is_heading"))
        lbs = block.get("line_boxes") or [
            {"text": t, "bbox": block.get("bbox") or [0, 0, 1, 0.2]}
            for t in (block.get("lines") or [])
        ]
        for lb in lbs:
            text = str(lb.get("text") or "")
            bbox = lb.get("bbox") or [0, 0, 1, 0.2]
            if text.strip():
                out.append({"text": text, "bbox": bbox, "heading": heading})
    return out


def derive_structure(pages: List[Dict], book_code: str, page_map: Dict) -> Dict:
    """Derive chapter/lesson ranges from TOC pages and high-confidence headings."""
    n = max((int(p["pdf_page"]) for p in pages), default=0)
    entries: List[Dict] = []
    for row in pages:
        pdf = int(row["pdf_page"])
        lines = _page_lines(row)
        if not lines:
            continue
        parsed_rows = []
        for idx, line in enumerate(lines):
            parsed = _parse_line(line["text"])
            if parsed:
                kind, num, title, page = parsed
                parsed_rows.append((idx, line, kind, num, title, page))
        is_toc = any("فهرست" in l["text"] for l in lines) or \
            sum(1 for l in lines if "..." in l["text"] or "…" in l["text"]) >= 2 or \
            sum(1 for _, _, _, _, _, pg in parsed_rows if pg is not None) >= 2
        if is_toc:
            numeric = []
            for l in lines:
                t = _clean(l["text"])
                if re.fullmatch(r"[0-9]{1,3}", t):
                    numeric.append((float(l["bbox"][1]), int(t)))
            ordered_toc = []
            for idx, line, kind, num, title, page in parsed_rows:
                if page is None:
                    y = float(line["bbox"][1])
                    cand = [(abs(ny - y), nv) for ny, nv in numeric
                            if abs(ny - y) <= 0.035]
                    if cand:
                        page = min(cand)[1]
                ordered_toc.append((float(line["bbox"][1]), idx, kind, num, title, page))
            ordered_toc.sort(key=lambda x: (x[0], x[1]))
            # A chapter line usually has no own page number: its start is the
            # next printed page in the same TOC block (first lesson/section).
            for pos, (y, idx, kind, num, title, page) in enumerate(ordered_toc):
                if page is None and kind in ("فصل", "بخش", "واحد"):
                    for _, _, k2, _, _, p2 in ordered_toc[pos + 1:]:
                        if p2 is not None:
                            page = p2
                            break
                if page is None:
                    continue
                start = _printed_to_pdf(page, page_map)
                if start is None or not (1 <= start <= n):
                    continue
                if not _has_persian(title) or len(title) < 2:
                    continue
                entries.append({"keyword": kind, "num": num, "title": title,
                                "pdf": start, "toc": True, "pdf_page": pdf})
        else:
            for idx, line, kind, num, title, page in parsed_rows:
                if page is not None or line["heading"] or float(line["bbox"][1]) <= 0.24:
                    if len(title) > 42 or not _has_persian(title):
                        continue
                    if not line["heading"] and len(title) > 28:
                        continue
                    entries.append({"keyword": kind, "num": num, "title": title,
                                    "pdf": pdf, "toc": False, "pdf_page": pdf})
    def _clean_out(candidates):
        res = []
        for e in candidates:
            title = e["title"].strip()
            if len(title) < 2 or len(title) > 55:
                continue
            if title in ("فصل", "درس", "بخش", "واحد", "پروژه"):
                continue
            if sum(1 for ch in title if "\u0600" <= ch <= "\u06FF") < 2:
                continue
            res.append(dict(e, title=title))
        # reject a noisy TOC extraction where every entry lands on one page
        if len(res) >= 2 and len({int(e["pdf"]) for e in res}) <= 1:
            return []
        return res

    def _pick(keys):
        all_out = [e for e in entries if e["keyword"] in keys]
        toc_out = _clean_out([e for e in all_out if e["toc"]])
        chosen = toc_out if toc_out else _clean_out(all_out)
        seen = {}
        for e in sorted(chosen, key=lambda x: (x["pdf"], 0 if x["toc"] else 1)):
            key = (e["num"], e["title"]) if e["num"] else (None, e["title"])
            seen.setdefault(key, e)
        res = list(seen.values())
        res.sort(key=lambda x: (x["pdf"], x["title"]))
        return res
    chapters_entries = _pick({"فصل"}) or _pick({"بخش"}) or _pick({"واحد"})
    lessons_entries = _pick({"درس"}) or _pick({"پروژه"})
    def _ranges(items, id_key, id_prefix):
        out = []
        for i, e in enumerate(items, 1):
            start = int(e["pdf"])
            end = (int(items[i]["pdf"]) - 1) if i < len(items) else n
            if end < start:
                end = start
            out.append({id_key: f"{id_prefix}{i}",
                        "title": e["title"] or f"{e['keyword']} {i}",
                        "from_pdf": start, "to_pdf": end})
        return out
    chapters = _ranges(chapters_entries, "chapter_id", "ch")
    lessons = _ranges(lessons_entries, "lesson_id", "ls")
    return {"chapters": chapters, "lessons": lessons,
            "stats": {"chapters": len(chapters), "lessons": len(lessons),
                      "toc_entries": sum(1 for e in entries if e["toc"])}}
