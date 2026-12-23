#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Layout extraction for primary textbook pages (independent of V1 ingest).

Converts a PyMuPDF page into ordered blocks with normalized bounding boxes,
RTL/LTR direction, heading hints, column grouping and extraction warnings.
"""
import re
from dataclasses import dataclass, field
from statistics import median
from typing import Dict, List, Tuple

PERSIAN_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
PURE_DIGITS_RE = re.compile(r"^[0-9۰-۹٠-٩]{1,4}$")
_DUPLICATE_GLYPH_RE = re.compile(r"([\u0621-\u063A\u0641-\u064A])\1{2,}")


def detect_direction(text: str) -> str:
    """A block with any Persian/Arabic letter reads right-to-left."""
    if text and PERSIAN_CHAR_RE.search(text):
        return "rtl"
    return "ltr"


@dataclass
class LayoutBlock:
    text: str
    lines: List[str]
    bbox: Tuple[float, float, float, float]
    column_id: str
    reading_order: int
    kind: str = "text"                 # "text" | "image"
    direction: str = "ltr"
    is_heading: bool = False
    font_size: float = 0.0
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    line_boxes: List[Dict] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "text": self.text,
            "lines": list(self.lines),
            "bbox": list(self.bbox),
            "column_id": self.column_id,
            "reading_order": self.reading_order,
            "kind": self.kind,
            "direction": self.direction,
            "is_heading": self.is_heading,
            "font_size": self.font_size,
            "warnings": list(self.warnings),
            "errors": list(self.errors),
            "line_boxes": list(self.line_boxes),
        }


@dataclass
class LayoutResult:
    blocks: List[LayoutBlock] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    is_multicolumn: bool = False
    column_count: int = 1
    image_count: int = 0
    has_drawings: bool = False

    @property
    def text(self) -> str:
        return "\n".join(b.text for b in self.blocks if b.text)


def _norm_bbox(bbox, width: float, height: float) -> Tuple[float, float, float, float]:
    x0, y0, x1, y1 = (float(v) for v in bbox)
    return (
        max(0.0, min(1.0, x0 / width)),
        max(0.0, min(1.0, y0 / height)),
        max(0.0, min(1.0, x1 / width)),
        max(0.0, min(1.0, y1 / height)),
    )


def _blank_page_bbox() -> Tuple[float, float, float, float]:
    return (0.0, 0.0, 1.0, 1.0)


def extract_page_layout(page) -> LayoutResult:
    """Extract ordered blocks from a fitz.Page. Never mutates the page."""
    width = float(page.rect.width) or 1.0
    height = float(page.rect.height) or 1.0
    warnings: List[str] = []
    try:
        raw = page.get_text("dict")
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"text dict extraction failed: {exc}") from exc

    raw_blocks = raw.get("blocks", []) or []
    image_count = sum(1 for b in raw_blocks if b.get("type") == 1)
    try:
        image_count = max(image_count, len(page.get_images(full=False)))
    except Exception:  # noqa: BLE001
        pass
    try:
        has_drawings = bool(page.get_drawings())
    except Exception:  # noqa: BLE001
        has_drawings = False

    parsed = []  # (raw_block, lines, line_boxes, max_size, errors)
    sizes: List[float] = []
    for rb in raw_blocks:
        try:
            if rb.get("type") == 1:
                bbox = _norm_bbox(rb.get("bbox", (0, 0, width, height)), width, height)
                parsed.append((rb, [], [], 0.0, [], "image"))
                continue
            lines: List[str] = []
            line_boxes: List[Dict] = []
            block_sizes: List[float] = []
            for line in rb.get("lines", []) or []:
                spans = line.get("spans", []) or []
                parts = [str(sp.get("text") or "") for sp in spans]
                text = "".join(parts).strip()
                if not text:
                    continue
                lines.append(text)
                size = max((float(sp.get("size") or 0) for sp in spans), default=0.0)
                block_sizes.append(size)
                sizes.append(size)
                lb = _norm_bbox(line.get("bbox", rb.get("bbox", (0, 0, 0, 0))), width, height)
                line_boxes.append({"text": text, "bbox": list(lb), "size": size})
            max_size = max(block_sizes) if block_sizes else 0.0
            parsed.append((rb, lines, line_boxes, max_size, [], "text"))
        except Exception:  # noqa: BLE001 -- one bad block must not lose the page
            bbox = _norm_bbox(rb.get("bbox", (0, 0, 0, 0)), width, height) if isinstance(rb, dict) else _blank_page_bbox()
            parsed.append((rb, [], [], 0.0, ["block_error"], "text"))
            warnings.append("block_error")

    median_size = median(sizes) if sizes else 0.0
    blocks: List[LayoutBlock] = []
    for rb, lines, line_boxes, max_size, errors, kind in parsed:
        text = "\n".join(lines)
        if kind == "text" and not text and not errors:
            continue
        bbox = _norm_bbox(rb.get("bbox", (0, 0, width, height)), width, height)
        is_heading = bool(
            kind == "text" and text and median_size > 0 and max_size >= 1.2 * median_size
            and len(text) <= 120 and len(lines) <= 3)
        block_warnings = list(errors)
        if text and _DUPLICATE_GLYPH_RE.search(text):
            block_warnings.append("duplicated_glyphs")
            warnings.append("duplicated_glyphs")
        if errors:
            for err in errors:
                if err not in warnings:
                    warnings.append(err)
        blocks.append(LayoutBlock(
            text=text, lines=list(lines), bbox=bbox, column_id="main",
            reading_order=0, kind=kind, direction=detect_direction(text),
            is_heading=is_heading, font_size=max_size,
            warnings=block_warnings, errors=list(errors), line_boxes=line_boxes,
        ))

    # Column detection at line level: PyMuPDF sometimes merges both columns of
    # a two-column page into one block, so classify every visual line instead.
    def _union_bbox(boxes):
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))

    line_records = [(block, lb) for block in blocks if block.kind == "text"
                    for lb in block.line_boxes]
    left_lines = [(block, lb) for block, lb in line_records if lb["bbox"][2] <= 0.48]
    right_lines = [(block, lb) for block, lb in line_records if lb["bbox"][0] >= 0.52]
    straddle_lines = [(block, lb) for block, lb in line_records
                      if lb["bbox"][2] > 0.48 and lb["bbox"][0] < 0.52]
    is_multi = False
    column_count = 1
    genuine_two_column = False
    if len(line_records) >= 8 and len(left_lines) >= 3 and len(right_lines) >= 3:
        straddle_ratio = len(straddle_lines) / len(line_records)
        left_max_x = max(lb["bbox"][2] for _, lb in left_lines)
        right_min_x = min(lb["bbox"][0] for _, lb in right_lines)
        ly0 = min(lb["bbox"][1] for _, lb in left_lines)
        ly1 = max(lb["bbox"][3] for _, lb in left_lines)
        ry0 = min(lb["bbox"][1] for _, lb in right_lines)
        ry1 = max(lb["bbox"][3] for _, lb in right_lines)
        vertical_overlap = min(ly1, ry1) - max(ly0, ry0)
        if (straddle_ratio <= 0.35 and right_min_x - left_max_x >= 0.02
                and vertical_overlap > 0.1):
            genuine_two_column = True
    if genuine_two_column:
        is_multi = True
        column_count = 2
        warnings.append("multi_column")

        def _from_lines(cid, records):
            records = sorted(records, key=lambda r: r[1]["bbox"][1])
            text = "\n".join(lb["text"] for _, lb in records)
            parents = [block for block, _ in records]
            b_warnings: List[str] = []
            b_errors: List[str] = []
            for parent in parents:
                for w in parent.warnings:
                    if w not in b_warnings:
                        b_warnings.append(w)
                for e in parent.errors:
                    if e not in b_errors:
                        b_errors.append(e)
            return LayoutBlock(
                text=text, lines=[lb["text"] for _, lb in records],
                bbox=_union_bbox([lb["bbox"] for _, lb in records]),
                column_id=cid, reading_order=0, kind="text",
                direction=detect_direction(text),
                is_heading=any(p.is_heading for p in parents),
                font_size=max((lb.get("size") or 0) for _, lb in records),
                warnings=b_warnings, errors=b_errors,
                line_boxes=[lb for _, lb in records],
            )

        ordered = []
        if straddle_lines:
            ordered.append(_from_lines("main", straddle_lines))
        ordered.extend([_from_lines("col_right", right_lines),
                        _from_lines("col_left", left_lines)])
        images = [b for b in blocks if b.kind == "image"]
        for b in images:
            b.column_id = "image"
        blocks = ordered + sorted(images, key=lambda b: b.bbox[1])
    if not is_multi:
        def _key(block):
            return (round(block.bbox[1], 2), -block.bbox[2], 0 if block.kind == "text" else 1)
        blocks.sort(key=_key)
        for b in blocks:
            b.column_id = "main" if b.kind == "text" else "image"
    for i, b in enumerate(blocks):
        b.reading_order = i

    # Broken fraction: stacked pure-digit lines (numerator/denominator) inside
    # the content area; page-margin answer lists and sequential numbered lists
    # are NOT fractions.
    _fa = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    digit_lines = []
    for b in blocks:
        if b.kind != "text":
            continue
        for lb in b.line_boxes:
            raw = lb["text"].strip()
            if PURE_DIGITS_RE.match(raw):
                bb = lb["bbox"]
                if bb[0] > 0.70 or bb[2] < 0.15:
                    continue
                digit_lines.append((int(raw.translate(_fa)), lb))
    digit_lines.sort(key=lambda item: item[1]["bbox"][1])
    kept = []
    i = 0
    while i < len(digit_lines):
        j = i
        while j + 1 < len(digit_lines):
            a_val, a_bb = digit_lines[j]
            b_val, b_bb = digit_lines[j + 1]
            acx = (a_bb["bbox"][0] + a_bb["bbox"][2]) / 2
            bcx = (b_bb["bbox"][0] + b_bb["bbox"][2]) / 2
            if b_val == a_val + 1 and abs(acx - bcx) < 0.12:
                j += 1
            else:
                break
        if j - i + 1 >= 3:
            pass  # sequential answer/list numbering
        else:
            kept.extend(digit_lines[i:j + 1])
        i = j + 1
    for idx in range(len(kept) - 1):
        _, a = kept[idx]
        _, b = kept[idx + 1]
        ax = (a["bbox"][0] + a["bbox"][2]) / 2
        bx = (b["bbox"][0] + b["bbox"][2]) / 2
        ha = max(a["bbox"][3] - a["bbox"][1], 0.005)
        hb = max(b["bbox"][3] - b["bbox"][1], 0.005)
        gap = b["bbox"][1] - a["bbox"][3]
        if abs(ax - bx) <= 0.08 and -0.9 * max(ha, hb) <= gap <= 1.6 * max(ha, hb):
            if "broken_fraction" not in warnings:
                warnings.append("broken_fraction")
            break

    return LayoutResult(
        blocks=blocks, warnings=warnings, is_multicolumn=is_multi,
        column_count=column_count, image_count=image_count, has_drawings=has_drawings,
    )
