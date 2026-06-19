#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Chemical equation detection and repair (mixed Latin/Persian, RTL-mangled)."""
import re
from typing import List, Tuple

_STATE = re.compile(r"\(?\s*(aq|s|l|g)\s*\)?", re.I)
_MIRROR = str.maketrans("()[]{}", ")(][}{")
_SUBS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")

def detect_equation_lines(text: str) -> Tuple[bool, float]:
    """Return (is_equation, score). Score also feeds extraction confidence.
    Only lines with a directional/equality operator are reconstructable equations;
    operator-less formula-dense lines are usually table rows (see is_formula_dense)."""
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
      * Chemistry reads LEFT->RIGHT, so sort by x0 ascending (do NOT reverse).
      * Parentheses arrive mirrored under RTL -> un-mirror each token.
      * Subscripts are smaller-font, lower-baseline digit tokens -> detect by size.
      * Formula fragments are JOINED WITHOUT spaces; spaces re-inserted only around
        operators (+, →, ⇌, =).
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
    s = _subscriptify(s)                                # catch untagged subscripts
    s = re.sub(r"\s*([+=]|→|⇌|⇄|↔)\s*", r" \1 ", s)    # space around operators
    s = re.sub(r"\s{2,}", " ", s).strip()
    bal = s.count("(") == s.count(")")
    lone = len(re.findall(r"(?<![\w₀-₉])\)|\((?![\w₀-₉])", s))
    conf = 0.55
    if bal: conf += 0.2
    if "→" in s or "⇌" in s or "=" in s: conf += 0.15
    if _STATE.search(s): conf += 0.1
    conf -= 0.12 * min(lone, 3)
    return s, max(0.0, min(conf, 1.0))
