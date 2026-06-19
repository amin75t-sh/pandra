#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hard-page detection: route a page to the vision queue only when signals agree."""
import re
from typing import List, Tuple

def detect_hard_pages(page, blocks, rendered: List[Tuple[str, list, float]]
                      ) -> Tuple[bool, List[str], float]:
    """
    A single weak line is not enough (chemistry prose is full of numbers/parens).
    Confidence is an AVERAGE over lines, not the minimum.
    Returns (needs_vision, reasons, page_confidence).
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

    needs_vision = (n_formula >= 2) or (n_eq_bad >= 2) or (lone_parens >= 12)
    page_conf = round(max(0.2, min(avg_conf, 0.97 - 0.04 * len(reasons))), 3)
    return needs_vision, reasons, page_conf
