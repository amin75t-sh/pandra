#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Layout-aware extraction pipeline for Persian school textbooks (born-digital PDFs).

Stages implemented here (callable as a library):
  1. Layout-aware extraction  -> detect_columns / group_words_into_lines / order_blocks_rtl
  2. Equation handling         -> detect_equation_lines / repair_chemical_equation
  3. Hard-page detection       -> detect_hard_pages
  4. Educational chunking      -> create_educational_chunks
  5. Metadata schema           -> build_record
  6. QA / validation           -> validate_chunks
  7. Output writers            -> write_jsonl + report writers

Design notes:
- Extracted Persian words come out in VISUAL order: both the line order AND the
  characters inside each word are reversed. For pure-RTL lines we reverse the whole
  line, then flip embedded Latin/number runs back. Equation lines are handled
  separately because chemistry reads LEFT->RIGHT.
- Column detection: a global vertical cut fails when a sidebar only spans part of
  the page height (main prose is full-width above/below it). So we (a) pull out
  full-width segments as "main", then (b) 1-D cluster the remaining narrow segments
  by their x-center into column bands. This isolates margin-hugging callout boxes.
"""
from __future__ import annotations
import re, json, hashlib, datetime
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional, Tuple

# ----------------------------------------------------------------------------
# Book-level constants (would come from a config per book in production)
# ----------------------------------------------------------------------------
BOOK_META = {
    "book": "شیمی ۳",
    "grade": "12",
    "subject": "شیمی",
    "source_file": "davazdahom-reshte-olomtajrobi-shimi(3)-1404.pdf",
}

# Chapter boundaries by *printed* page; we map printed->pdf index at runtime.
CHAPTERS = [
    (1, "مولکول‌ها در خدمت تندرستی", 1, 36),
    (2, "آسایش و رفاه در سایه شیمی", 37, 66),
    (3, "شیمی، جلوه‌ای از هنر، زیبایی و ماندگاری", 67, 90),
    (4, "شیمی، راهی به سوی آینده‌ای روشن‌تر", 91, 123),
]

# Educational callout headings -> block type. Order matters (longer/specific first).
RTL_MAIN_ON_RIGHT = True  # main reading column hugs the right margin (Persian/Arabic)

CALLOUT_HEADINGS = [
    ("آیا می دانید", "did_you_know"),
    ("آیا میدانید", "did_you_know"),
    ("خود را بیازمایید", "self_test"),
    ("با هم بیندیشیم", "lets_think"),
    ("فکر کنید", "lets_think"),
    ("فعالیت", "activity"),
    ("کاوش کنید", "activity"),
    ("در میان تجربه", "activity"),
    ("تمرین", "exercise"),
    ("مثال", "example"),
    ("پاسخ", "example"),
]

# ----------------------------------------------------------------------------
# 1. Persian normalization
# ----------------------------------------------------------------------------
_AR_FIX = {
    "ي": "ی", "ك": "ک", "ﻻ": "لا", "ة": "ه",
    "ۀ": "هٔ", "أ": "ا", "إ": "ا", "ؤ": "و",
    "‌": "‌",  # keep ZWNJ (نیم‌فاصله)
}
_TATWEEL = "ـ"

def normalize_persian_text(t: str) -> str:
    """Light, safe normalization. Does NOT touch Latin/scientific notation."""
    for a, b in _AR_FIX.items():
        t = t.replace(a, b)
    t = t.replace(_TATWEEL, "")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r" *\n *", "\n", t)
    return t.strip()

# ----------------------------------------------------------------------------
# RTL line repair (non-equation lines)
# ----------------------------------------------------------------------------
# Runs of Latin/number/scientific glyphs that must stay LTR after we reverse a line.
_LATIN_RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.,()\[\]=+\-/×·°%]*")

def fix_rtl_line(visual: str) -> str:
    """Visual-order line -> logical Persian reading order (for prose lines)."""
    logical = visual[::-1]
    return _LATIN_RUN.sub(lambda m: m.group(0)[::-1], logical)

# ----------------------------------------------------------------------------
# 2. Equation detection + repair
# ----------------------------------------------------------------------------
_STATE = re.compile(r"\(?\s*(aq|s|l|g)\s*\)?", re.I)
_FORMULA = re.compile(r"\b([A-Z][a-z]?\d*)+\b")
_EQ_SYMBOLS = set("→⇌⇄↔=+")
_MIRROR = str.maketrans("()[]{}", ")(][}{")
_SUBS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")

def detect_equation_lines(text: str) -> Tuple[bool, float]:
    """Return (is_equation, score). Score also feeds extraction confidence."""
    if not text.strip():
        return False, 0.0
    letters = sum(c.isalpha() and ord(c) < 128 for c in text)  # latin only
    persian = sum("؀" <= c <= "ۿ" for c in text)
    digits = sum(c.isdigit() for c in text)
    parens = text.count("(") + text.count(")")
    arrows = sum(c in "→⇌⇄↔" for c in text)
    plus = text.count("+")
    has_state = bool(_STATE.search(text))
    nonspace = max(1, len(text.replace(" ", "")))
    latin_ratio = (letters + digits + parens) / nonspace
    has_eq_op = arrows > 0 or ("=" in text)
    score = 0.0
    if arrows: score += 0.4
    if has_state: score += 0.25
    if plus and (letters or parens): score += 0.15
    if latin_ratio > 0.5 and persian < letters: score += 0.3
    if parens >= 2: score += 0.1
    # Only treat as a *reconstructable* equation when a directional/equality
    # operator is present. Formula-dense lines without one are usually TABLE rows
    # and are left for the table/vision path instead of being rebuilt as equations.
    is_eq = score >= 0.45 and has_eq_op and persian <= letters + digits
    return is_eq, min(score, 1.0)

def is_formula_dense(text: str) -> bool:
    """Formula-heavy line without an equation operator -> likely a table cell."""
    is_eq, score = detect_equation_lines(text)
    return (not is_eq) and score >= 0.45

def _subscriptify(formula_text: str) -> str:
    """Digit that follows a letter or ')' becomes a subscript; leading coeff stays."""
    return re.sub(r"(?<=[A-Za-z\)\]])(\d+)",
                  lambda m: m.group(1).translate(_SUBS), formula_text)

def repair_chemical_equation(words: List[dict]) -> Tuple[str, float]:
    """
    Rebuild a chemical equation from its words.
    Key facts about the extracted tokens:
      * Chemistry reads LEFT->RIGHT, so sort by x0 ascending (do NOT reverse).
      * Parentheses arrive mirrored under RTL -> un-mirror each token.
      * Subscripts are smaller-font, lower-baseline digit tokens -> detect by size
        and convert to Unicode subscripts.
      * Formula fragments must be JOINED WITHOUT spaces; spaces are then re-inserted
        only around operators (+, →, ⇌, =).
    Returns (repaired_text, confidence). Low confidence -> caller sets needs_vision.
    """
    ws = sorted(words, key=lambda w: w["x0"])
    sizes = sorted(w.get("size", 11) or 11 for w in ws)
    median = sizes[len(sizes) // 2] if sizes else 11
    pieces = []
    for w in ws:
        t = w["text"].translate(_MIRROR)
        is_sub = (w.get("size", median) or median) <= 0.8 * median and t.strip().isdigit()
        pieces.append(t.translate(_SUBS) if is_sub else t)
    s = "".join(pieces)
    # also catch subscripts that weren't size-tagged (digit after letter/')')
    s = _subscriptify(s)
    s = re.sub(r"\s*([+=]|→|⇌|⇄|↔)\s*", r" \1 ", s)   # space around operators
    s = re.sub(r"\s{2,}", " ", s).strip()
    # confidence: balanced brackets, has arrow, has states, no stray lone parens
    bal = s.count("(") == s.count(")")
    lone = len(re.findall(r"(?<![\w₀-₉])\)|\((?![\w₀-₉])", s))
    conf = 0.55
    if bal: conf += 0.2
    if "→" in s or "⇌" in s or "=" in s: conf += 0.15
    if _STATE.search(s): conf += 0.1
    conf -= 0.12 * min(lone, 3)
    return s, max(0.0, min(conf, 1.0))

# ----------------------------------------------------------------------------
# 1. Words -> lines -> columns -> ordered blocks
# ----------------------------------------------------------------------------
def extract_words_with_bboxes(page) -> List[dict]:
    """Thin wrapper so the rest of the code is independent of pdfplumber details.
    `size` (font size) is needed to detect subscripts/superscripts in formulas."""
    return page.extract_words(use_text_flow=False, keep_blank_chars=False,
                              extra_attrs=["size"])

def group_words_into_lines(words: List[dict]) -> List[List[dict]]:
    """
    Cluster words into visual lines by VERTICAL-SPAN OVERLAP (not a fixed bucket).
    This keeps subscript/superscript tokens (smaller font, shifted baseline) on the
    same line as their base symbol -- essential for chemical formulas. Consecutive
    prose lines barely overlap, so they stay separate.
    """
    lines: List[dict] = []  # each: {"top","bottom","words":[...]}
    for w in sorted(words, key=lambda w: w["top"]):
        placed = False
        for ln in lines:
            ov = min(ln["bottom"], w["bottom"]) - max(ln["top"], w["top"])
            h = min(ln["bottom"] - ln["top"], w["bottom"] - w["top"]) or 1
            if ov / h > 0.4:                      # >40% vertical overlap -> same line
                ln["words"].append(w)
                ln["top"] = min(ln["top"], w["top"])
                ln["bottom"] = max(ln["bottom"], w["bottom"])
                placed = True
                break
        if not placed:
            lines.append({"top": w["top"], "bottom": w["bottom"], "words": [w]})
    lines.sort(key=lambda ln: ln["top"])
    return [sorted(ln["words"], key=lambda w: w["x0"]) for ln in lines]

def _row_segments(line: List[dict], gap: float = 42.0) -> List[List[dict]]:
    """Split a single row into segments wherever a wide horizontal gap appears."""
    segs = [[line[0]]]
    for w in line[1:]:
        if w["x0"] - segs[-1][-1]["x1"] > gap:
            segs.append([w])
        else:
            segs[-1].append(w)
    return segs

@dataclass
class Block:
    column_id: str
    reading_order: int
    lines: List[List[dict]] = field(default_factory=list)
    x0: float = 1e9; y0: float = 1e9; x1: float = 0; y1: float = 0
    def add(self, seg):
        self.lines.append(seg)
        self.x0 = min(self.x0, min(w["x0"] for w in seg))
        self.x1 = max(self.x1, max(w["x1"] for w in seg))
        self.y0 = min(self.y0, min(w["top"] for w in seg))
        self.y1 = max(self.y1, max(w["bottom"] for w in seg))

def _segments(words: List[dict]) -> List[List[dict]]:
    segs = []
    for line in group_words_into_lines(words):
        segs.extend(_row_segments(line))
    return segs

def _straddlers(segs, gx, y0, y1):
    """Count segments that cross x=gx within the vertical band [y0,y1]."""
    n = 0
    for s in segs:
        if s[0]["x0"] < gx < s[-1]["x1"] and s[0]["top"] < y1 and s[-1]["bottom"] > y0:
            n += 1
    return n

def detect_columns(words: List[dict], page_width: float
                   ) -> Tuple[List[Block], bool]:
    """
    Returns (blocks, is_multicolumn). Blocks ordered for RTL reading: main column
    (right) first, then secondary columns / sidebars from right to left.

    Strategy (handles partial-height sidebars, the failure case of a global cut):
      A. MARGIN SIDEBAR: a vertical run of segments hugging the left or right margin
         whose far edge stops well before center => a callout/sidebar box.
      B. CENTRAL GUTTER: if no margin sidebar but few segments straddle the page
         center across the text band => a genuine two-equal-column page.
      C. else single column.
    """
    segs = _segments(words)
    if not segs:
        return [], False
    Lm = min(s[0]["x0"] for s in segs)
    Rm = max(s[-1]["x1"] for s in segs)
    center = page_width / 2
    SIDE_FAR = page_width * 0.45      # a sidebar's inner edge must stop before this
    HUG = 45                          # how close to a margin counts as "hugging"

    def far_edge(group, side):
        return (max(s[-1]["x1"] for s in group) if side == "left"
                else min(s[0]["x0"] for s in group))

    # --- A. margin sidebars -------------------------------------------------
    # NOTE: this book is RTL, so the MAIN column naturally hugs the RIGHT margin.
    # Therefore only a LEFT-margin narrow box is a sidebar/callout. A right-margin
    # group is main text and must NOT be split off. (Set RTL_MAIN_ON_RIGHT=False
    # for an LTR book to enable right-margin sidebars instead.)
    left_side = [s for s in segs if s[0]["x0"] <= Lm + HUG and s[-1]["x1"] < SIDE_FAR]
    sidebars = []  # (column_id, segs)
    main_segs = list(segs)
    if RTL_MAIN_ON_RIGHT and len(left_side) >= 4:
        sidebars.append(("sidebar_left", left_side))
        sset = set(id(s) for s in left_side)
        main_segs = [s for s in main_segs if id(s) not in sset]

    is_multi = bool(sidebars)

    # --- B. central gutter (only if no margin sidebar found) ----------------
    if not sidebars:
        y0 = min(s[0]["top"] for s in segs); y1 = max(s[-1]["bottom"] for s in segs)
        if _straddlers(segs, center, y0, y1) <= max(2, 0.08 * len(segs)):
            left = [s for s in segs if (s[0]["x0"] + s[-1]["x1"]) / 2 < center]
            right = [s for s in segs if (s[0]["x0"] + s[-1]["x1"]) / 2 >= center]
            if len(left) >= 4 and len(right) >= 4:
                blocks = []
                for cid, grp in (("col_right", right), ("col_left", left)):
                    b = Block(cid, 0)
                    for s in sorted(grp, key=lambda s: s[0]["top"]):
                        b.add(s)
                    blocks.append(b)
                for i, b in enumerate(blocks):
                    b.reading_order = i
                return blocks, True

    # --- assemble main + sidebars (RTL: main right first, then L->? ) -------
    main = Block("main", 0)
    for s in sorted(main_segs, key=lambda s: s[0]["top"]):
        main.add(s)
    side_blocks = []
    for cid, grp in sidebars:
        b = Block(cid, 0)
        for s in sorted(grp, key=lambda s: s[0]["top"]):
            b.add(s)
        side_blocks.append(b)
    # right sidebar before left for RTL
    side_blocks.sort(key=lambda b: b.x1, reverse=True)
    ordered = ([main] if main.lines else []) + side_blocks
    for i, b in enumerate(ordered):
        b.reading_order = i
    return ordered, is_multi

def order_blocks_rtl(blocks: List[Block]) -> List[Block]:
    """Already ordered by detect_columns; kept as an explicit, named step."""
    return sorted(blocks, key=lambda b: b.reading_order)

# ----------------------------------------------------------------------------
# Render a block to text (line by line, equation-aware)
# ----------------------------------------------------------------------------
def render_block(block: Block) -> Tuple[str, List[dict], float]:
    """
    Returns (text, line_meta, min_confidence).
    Each line is repaired as prose or as an equation depending on detection.
    """
    out_lines, meta, confs = [], [], []
    for seg in block.lines:
        visual = " ".join(w["text"] for w in seg)
        prose = fix_rtl_line(visual)
        is_eq, eq_score = detect_equation_lines(prose)
        if is_eq:
            repaired, conf = repair_chemical_equation(seg)
            out_lines.append(repaired)
            meta.append({"kind": "equation", "conf": conf})
            confs.append(conf)
        elif is_formula_dense(prose):
            # best-effort: rebuild like an equation but flag low confidence so the
            # page is routed to the vision queue (likely a table / broken notation).
            repaired, _ = repair_chemical_equation(seg)
            out_lines.append(repaired)
            meta.append({"kind": "formula", "conf": 0.4})
            confs.append(0.4)
        else:
            out_lines.append(prose)
            meta.append({"kind": "prose", "conf": 0.95})
            confs.append(0.95)
    return "\n".join(out_lines), meta, (min(confs) if confs else 0.9)

# ----------------------------------------------------------------------------
# Block classification
# ----------------------------------------------------------------------------
def classify_block_type(text: str, is_sidebar: bool, has_equation: bool) -> str:
    head = text.strip()[:40]
    for needle, typ in CALLOUT_HEADINGS:
        if needle in head or needle in text[:60]:
            return typ
    if has_equation and len(re.findall(r"[→⇌]", text)) >= 1:
        return "equation"
    if is_sidebar:
        return "sidebar"
    return "main_text"

# ----------------------------------------------------------------------------
# 3. Hard-page detection
# ----------------------------------------------------------------------------
def detect_hard_pages(page, blocks: List[Block], rendered: List[Tuple[str, list, float]]
                      ) -> Tuple[bool, List[str], float]:
    """
    Route a page to the vision queue only when several signals agree -- a single
    weak line is not enough (chemistry prose is full of numbers and parens).
    Confidence is an AVERAGE over lines, not the minimum.
    """
    reasons = []
    line_meta = [m for _, meta, _ in rendered for m in meta]
    n_eq = sum(1 for m in line_meta if m["kind"] == "equation")
    n_eq_bad = sum(1 for m in line_meta if m["kind"] == "equation" and m["conf"] < 0.6)
    n_formula = sum(1 for m in line_meta if m["kind"] == "formula")  # table-ish
    n_img = len(page.images)
    full_text = "\n".join(t for t, _, _ in rendered)
    lone_parens = len(re.findall(r"(?<![\w₀-₉])[()](?![\w₀-₉])", full_text))
    line_confs = [m["conf"] for m in line_meta] or [0.9]
    avg_conf = sum(line_confs) / len(line_confs)

    if n_eq >= 4: reasons.append(f"many_equations({n_eq})")
    if n_formula >= 2: reasons.append(f"table_or_broken_formula({n_formula})")
    if n_img >= 5: reasons.append(f"many_figures({n_img})")
    if len(blocks) >= 4: reasons.append(f"dense_multicolumn({len(blocks)})")
    if lone_parens >= 10: reasons.append(f"broken_notation({lone_parens})")
    if n_eq_bad >= 2: reasons.append(f"uncertain_equations({n_eq_bad})")

    # vision needed when the *table/formula* path is hit or equations are uncertain
    needs_vision = (n_formula >= 2) or (n_eq_bad >= 2) or (lone_parens >= 12)
    page_conf = round(max(0.2, min(avg_conf, 0.97 - 0.04 * len(reasons))), 3)
    return needs_vision, reasons, page_conf

# ----------------------------------------------------------------------------
# 4 + 5. Educational chunking with full metadata
# ----------------------------------------------------------------------------
_NOW = datetime.datetime.now(datetime.timezone.utc).isoformat()

def _chapter_for(pdf_page_1based: int, printed_offset: int) -> Tuple[str, str]:
    printed = pdf_page_1based - printed_offset
    for num, title, lo, hi in CHAPTERS:
        if lo <= printed <= hi:
            return str(num), title
    return "front_matter", ""

def build_record(text: str, eq_text: Optional[str], block: Block, page1: int,
                 typ: str, conf: float, needs_vision: bool, reasons: List[str],
                 printed_offset: int, seq: int) -> dict:
    chapter, ctitle = _chapter_for(page1, printed_offset)
    norm = normalize_persian_text(text)
    raw_id = f"{BOOK_META['source_file']}|p{page1}|{block.column_id}|{seq}|{norm[:30]}"
    cid = hashlib.md5(raw_id.encode("utf-8")).hexdigest()[:16]
    rec = {
        "id": f"sh3-{cid}",
        "book": BOOK_META["book"],
        "grade": BOOK_META["grade"],
        "subject": BOOK_META["subject"],
        "chapter": chapter,
        "chapter_title": ctitle,
        "lesson": "",
        "section_title": norm.split("\n", 1)[0][:60],
        "page_start": page1,
        "page_end": page1,
        "type": typ,
        "text": text,
        "normalized_text": norm,
        "char_length": len(norm),
        "bbox": [round(block.x0, 1), round(block.y0, 1),
                 round(block.x1, 1), round(block.y1, 1)],
        "column_id": block.column_id,
        "reading_order": block.reading_order,
        "extraction_method": "vision_llm" if needs_vision else "text_pdf",
        "extraction_confidence": round(conf, 3),
        "needs_vision": needs_vision,
        "hard_page_reason": reasons,
        "source_file": BOOK_META["source_file"],
        "created_at": _NOW,
    }
    if eq_text:
        rec["equation_text"] = eq_text
    return rec

# size guidance
TARGET_MIN, TARGET_MAX, HARD_MAX = 500, 1200, 1800
SMALL_TYPES = {"equation", "table", "figure_caption", "did_you_know", "self_test",
               "lets_think", "activity", "exercise", "sidebar", "example"}

def create_educational_chunks(blocks_rendered: List[dict]) -> List[dict]:
    """
    Input: list of "block units" with text/type/meta already computed per block.
    Splits ONLY main_text prose that is too long, on paragraph/line boundaries.
    Callouts/equations/questions are kept whole (atomic educational units).
    """
    out = []
    for bu in blocks_rendered:
        typ, text = bu["type"], bu["text"].strip()
        if not text:
            continue
        if typ in SMALL_TYPES or len(text) <= TARGET_MAX:
            out.append(bu)
            continue
        # long main_text: pack lines into TARGET_MAX windows, break on blank/line
        lines = text.split("\n")
        buf, cur = [], 0
        parts = []
        for ln in lines:
            buf.append(ln); cur += len(ln)
            if cur >= TARGET_MAX:
                parts.append("\n".join(buf)); buf, cur = [], 0
        if buf: parts.append("\n".join(buf))
        for i, p in enumerate(parts):
            nb = dict(bu); nb["text"] = p; nb["_part"] = i
            out.append(nb)
    return out

# ----------------------------------------------------------------------------
# 6. Validation
# ----------------------------------------------------------------------------
def validate_chunks(records: List[dict]) -> dict:
    from collections import Counter
    warnings = []
    by_type = Counter(r["type"] for r in records)
    for r in records:
        t = r["normalized_text"]
        if r["char_length"] > 2000:
            warnings.append({"id": r["id"], "w": "too_long", "len": r["char_length"]})
        if len(re.findall(r"(?<![\w₀-₉])[()](?![\w₀-₉])", t)) >= 6:
            warnings.append({"id": r["id"], "w": "isolated_parens"})
        # mixed_headings: two DISTINCT callout headings each starting a line
        line_starts = [ln.strip()[:16] for ln in t.split("\n")]
        distinct_heads = {typ for needle, typ in CALLOUT_HEADINGS
                          if any(s.startswith(needle) for s in line_starts)}
        if len(distinct_heads) >= 2:
            warnings.append({"id": r["id"], "w": "mixed_headings",
                             "heads": sorted(distinct_heads)})
        if r["extraction_confidence"] < 0.4:
            warnings.append({"id": r["id"], "w": "low_confidence",
                             "conf": r["extraction_confidence"]})
        if r["type"] == "main_text" and any(n in t[:50] for n, _ in CALLOUT_HEADINGS):
            warnings.append({"id": r["id"], "w": "sidebar_in_main"})
    lens = [r["char_length"] for r in records] or [0]
    report = {
        "total_chunks": len(records),
        "chunks_by_type": dict(by_type),
        "avg_chunk_length": round(sum(lens) / len(lens), 1),
        "equation_blocks": by_type.get("equation", 0),
        "table_blocks": by_type.get("table", 0),
        "multicolumn_chunks": sum(1 for r in records if r["column_id"] != "main"),
        "needs_vision_chunks": sum(1 for r in records if r["needs_vision"]),
        "n_warnings": len(warnings),
        "warnings": warnings[:50],
    }
    return report

# ----------------------------------------------------------------------------
# 7. Writers
# ----------------------------------------------------------------------------
def write_jsonl(path: str, records: List[dict]):
    with open(path, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
