#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Layout-aware extraction: words -> lines -> columns -> ordered blocks -> text.

Column detection note: a global vertical cut fails when a sidebar only spans part
of the page height (main prose is full-width above/below it). So we pull out
full-width segments as "main", then isolate margin-hugging callout boxes.
"""
import re
from dataclasses import dataclass, field
from typing import List, Tuple

from ai.config import RTL_MAIN_ON_RIGHT
from ai.common.persian_text import fix_rtl_units
from ai.ingest.equations import detect_equation_lines, repair_chemical_equation, is_formula_dense

_PERSIAN_LETTER_RE = re.compile(r"[؀-ۿ]")
_ALPHA_ONLY_RE = re.compile(r"[^A-Za-z]")
_MATH_SYMBOLS = set("=+−–-×÷⇒⟹∆√±∫Σ<>≤≥∞()[]{}")

def extract_words_with_bboxes(page) -> List[dict]:
    """Wrapper isolating pdfplumber. `size` is needed to detect formula subscripts.

    Each word also carries `units`: its glyphs as the PDF emits them. A glyph is
    not always one character (ligatures map to several), and only the glyph
    boundaries tell fix_rtl_units where it may NOT reverse — see persian_text.
    """
    words = page.extract_words(use_text_flow=False, keep_blank_chars=False,
                               extra_attrs=["size"], return_chars=True)
    for w in words:
        w["units"] = [c["text"] for c in w.pop("chars")]
    return words

def group_words_into_lines(words: List[dict]) -> List[List[dict]]:
    """
    Cluster words into visual lines by VERTICAL-SPAN OVERLAP (not a fixed bucket).
    Keeps subscript/superscript tokens (smaller font, shifted baseline) on the same
    line as their base symbol -- essential for chemical formulas.
    """
    lines: List[dict] = []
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
    """Split a row into segments wherever a wide horizontal gap appears."""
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

def detect_columns(words: List[dict], page_width: float) -> Tuple[List[Block], bool]:
    """
    Returns (blocks, is_multicolumn). Blocks ordered for RTL reading: main column
    (right) first, then sidebars right->left.
      A. MARGIN SIDEBAR: a vertical run of segments hugging the left margin whose
         far edge stops well before center => a callout/sidebar box.
      B. CENTRAL GUTTER: few segments straddle the page center => two-column page.
      C. else single column.
    """
    segs = _segments(words)
    if not segs:
        return [], False
    Lm = min(s[0]["x0"] for s in segs)
    center = page_width / 2
    SIDE_FAR = page_width * 0.45      # a sidebar's inner edge must stop before this
    HUG = 45                          # how close to a margin counts as "hugging"

    # --- A. margin sidebars (RTL: main hugs the right, so only LEFT box is sidebar)
    left_side = [s for s in segs if s[0]["x0"] <= Lm + HUG and s[-1]["x1"] < SIDE_FAR]
    sidebars = []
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

    # --- assemble main + sidebars (RTL: main right first, then left) ---------
    main = Block("main", 0)
    for s in sorted(main_segs, key=lambda s: s[0]["top"]):
        main.add(s)
    side_blocks = []
    for cid, grp in sidebars:
        b = Block(cid, 0)
        for s in sorted(grp, key=lambda s: s[0]["top"]):
            b.add(s)
        side_blocks.append(b)
    side_blocks.sort(key=lambda b: b.x1, reverse=True)
    ordered = ([main] if main.lines else []) + side_blocks
    for i, b in enumerate(ordered):
        b.reading_order = i
    return ordered, is_multi

def order_blocks_rtl(blocks: List[Block]) -> List[Block]:
    """Already ordered by detect_columns; kept as an explicit, named step."""
    return sorted(blocks, key=lambda b: b.reading_order)

def line_units(seg: List[dict]) -> List[str]:
    """Flatten a visual-order row into glyph units, space-separated between words.
    Words built by hand (tests, synthetic fixtures) carry no `units`; one
    character per unit is the correct reading for those."""
    units: List[str] = []
    for i, w in enumerate(seg):
        if i:
            units.append(" ")
        units += w.get("units") or list(w["text"])
    return units

def _is_latin_line(seg: List[dict]) -> bool:
    """True for a visual row that is predominantly English/Latin prose rather
    than Persian text with the occasional embedded Latin term or number.

    Everything below (fix_rtl_units' glyph reversal, is_formula_dense's
    chemistry-notation routing) assumes Persian: reversal un-scrambles RTL
    visual order, and formula routing expects dense math/chemistry tokens
    with no real inter-word spacing. Run on a pure English line, reversal
    silently flips word ORDER ("It means that we" -> "we that means It"),
    and formula-density false-positives on short English phrases send them
    through the chemical-formula repairer, which drops spacing entirely
    ("Get Ready Introduction to the Lesson" -> "GetReadyIntroductiontotheLesson"
    -- caught on new_books/10-english.pdf's TOC page). Neither is a risk for
    genuine formula lines in Persian books: those are Latin-heavy too, but
    carry real Persian words alongside them, so n_persian stays well above 0.

    Excluding lines with ANY Persian character still leaves pure-Latin math
    (variable names, coordinates: "AB = (xA - xB)^2 + ...") indistinguishable
    from English prose by script alone. What actually separates them: real
    English sentences contain several genuine multi-letter words (>= 4 Latin
    letters); math/coordinate notation is built from 1-2 letter variable
    tokens and operator symbols, essentially never that. Verified against
    riazi_11's first 30 pages (110 pure-Latin formula lines) -- zero of them
    pass this; every English TOC/prose line sampled from new_books/10-english
    does."""
    text = "".join(w["text"] for w in seg)
    if _PERSIAN_LETTER_RE.search(text):
        return False
    words = [w["text"] for w in seg]
    if len(words) < 3:
        return False
    long_words = sum(1 for w in words if len(_ALPHA_ONLY_RE.sub("", w)) >= 4)
    symbol_tokens = sum(1 for w in words if any(ch in _MATH_SYMBOLS for ch in w))
    return long_words >= 2 and symbol_tokens <= len(words) * 0.3


def render_block(block: Block) -> Tuple[str, List[dict], float]:
    """
    Returns (text, line_meta, min_confidence). Each line is repaired as prose or as
    an equation depending on detection; formula-dense lines flagged low-confidence.
    """
    out_lines, meta, confs = [], [], []
    for seg in block.lines:
        if _is_latin_line(seg):
            # already in correct left-to-right reading order; no RTL repair,
            # no formula routing -- see _is_latin_line for why.
            out_lines.append(" ".join(w["text"] for w in seg))
            meta.append({"kind": "prose", "conf": 0.95}); confs.append(0.95)
            continue
        prose = fix_rtl_units(line_units(seg))
        is_eq, _ = detect_equation_lines(prose)
        if is_eq:
            repaired, conf = repair_chemical_equation(seg)
            out_lines.append(repaired)
            meta.append({"kind": "equation", "conf": conf}); confs.append(conf)
        elif is_formula_dense(prose):
            repaired, _ = repair_chemical_equation(seg)
            out_lines.append(repaired)
            meta.append({"kind": "formula", "conf": 0.4}); confs.append(0.4)
        else:
            out_lines.append(prose)
            meta.append({"kind": "prose", "conf": 0.95}); confs.append(0.95)
    return "\n".join(out_lines), meta, (min(confs) if confs else 0.9)
