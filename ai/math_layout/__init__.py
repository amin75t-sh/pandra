#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Geometry-based math reconstruction.

Linear PDF text extraction flattens 2D math (limits, fractions, exponents) into
unreadable jumble. This module rebuilds a readable linear string from the raw
glyph geometry (x, y, font size) plus the drawn fraction bars (horizontal lines),
WITHOUT any OCR/vision service.

It handles the structures that actually occur in these textbooks:
  * lim with an under-limit:      lim_{x→5}
  * fractions (bar above/below):  (numerator)/(denominator)
  * super/subscripts (small +    x^{2} , a_{n}
    raised/lowered glyphs)

Math is laid out left-to-right even inside RTL pages, so we order tokens by x
(this is exactly what avoids the RTL line-reversal that mangles formulas).

Public API:
    reconstruct_math(chars, bars) -> str
        chars : [{"text","x0","x1","top","bottom","size"}, ...]
        bars  : [(x0, x1, y), ...]   horizontal fraction bars on the page region
"""
import statistics


def _is_tok(it):
    return "tok" in it

def _text(it):
    return it["tok"] if _is_tok(it) else it["text"]

def _cx(it):
    return (it["x0"] + it["x1"]) / 2.0

def _cy(it):
    return (it["top"] + it["bottom"]) / 2.0

def _size(it):
    return 11.0 if _is_tok(it) else float(it.get("size", 11.0))

def _main_size(items):
    s = [_size(it) for it in items]
    return max(s) if s else 11.0

def _within(it, x0, x1, pad=2.0):
    return x0 - pad <= _cx(it) <= x1 + pad


def _join_run(run):
    """Join a horizontal run, inserting a space only across real (operator) gaps
    so multi-letter names like 'lim' stay glued but 'x + 2' is spaced."""
    run = sorted(run, key=lambda it: it["x0"])
    out, prev = "", None
    for it in run:
        t = _text(it)
        if not t.strip():
            continue
        if prev is not None:
            gap = it["x0"] - prev["x1"]
            ref = _size(prev)
            if gap > 0.30 * ref:
                out += " "
        out += t
        prev = it
    return out


def _render_inline(items):
    """Render a single math line: order by x, attach super/subscripts."""
    items = [it for it in items if _is_tok(it) or _text(it).strip()]
    if not items:
        return ""
    items = sorted(items, key=lambda it: it["x0"])
    ms = _main_size(items)
    full = [it for it in items if _size(it) >= 0.85 * ms]
    base = (statistics.median([it["bottom"] for it in full]) if full
            else items[0]["bottom"])

    def mode_of(it):
        if _is_tok(it) or _size(it) >= 0.85 * ms:
            return "base"
        return "sup" if it["bottom"] <= base - 0.18 * ms else "sub"

    runs, run, rmode = [], [], None
    for it in items:
        m = mode_of(it)
        if m != rmode and run:
            runs.append((rmode, run)); run = []
        rmode = m; run.append(it)
    if run:
        runs.append((rmode, run))

    out, prev_mode = "", "base"
    for mode, r in runs:
        s = _join_run(r)
        if not s:
            continue
        if mode == "sup":
            out += "^{" + s + "}"
        elif mode == "sub":
            out += "_{" + s + "}"
        else:
            if out and prev_mode in ("sup", "sub") and not s[0] == " ":
                out += " "
            out += s
        prev_mode = mode
    return out.strip()


def _fold_lims(chars):
    """Replace each 'lim' + its under-limit cluster with a single token."""
    chars = list(chars)
    consumed = set()
    tokens = []

    def near(a, b, dx, dy):
        # allow slight glyph overlap (kerning) as well as a small positive gap
        return -3.0 <= b["x0"] - a["x1"] <= dx and abs(b["top"] - a["top"]) <= dy

    n = len(chars)
    for i in range(n):
        if i in consumed or chars[i].get("text") != "l":
            continue
        ci = chars[i]
        js = [j for j in range(n) if j not in consumed and chars[j].get("text") == "i"
              and near(ci, chars[j], 4, 3)]
        if not js:
            continue
        cj = chars[js[0]]
        ks = [k for k in range(n) if k not in consumed and chars[k].get("text") == "m"
              and near(cj, chars[k], 5, 3)]
        if not ks:
            continue
        ck = chars[ks[0]]
        limsize = ci["size"]
        w = ck["x1"] - ci["x0"]
        # under-limit: smaller glyphs sitting below the word 'lim', within its x-span
        under = [c for idx, c in enumerate(chars)
                 if idx not in consumed and idx not in (i, js[0], ks[0])
                 and c["top"] > ck["bottom"] - 2
                 and c["top"] < ck["bottom"] + 2.2 * limsize
                 and c["size"] < limsize * 0.97
                 and ci["x0"] - w <= _cx(c) <= ck["x1"] + w]
        consumed.update([i, js[0], ks[0]] + [chars.index(c) for c in under])
        sub = _render_inline(under)
        tok = "lim" + ("_{" + sub + "}" if sub else "")
        tokens.append({"tok": tok, "x0": ci["x0"], "x1": ck["x1"],
                       "top": ci["top"], "bottom": ck["bottom"], "size": limsize})

    rest = [c for idx, c in enumerate(chars) if idx not in consumed]
    return rest + tokens


def _resolve_fractions(items, bars):
    """Collapse each fraction bar into a (num)/(den) token. Single level + many
    side-by-side bars; bands are limited to ~2 line-heights around the bar."""
    items = list(items)
    bars = sorted(bars, key=lambda b: -(b[1] - b[0]))   # widest first
    for bx0, bx1, by in bars:
        span = max(bx1 - bx0, 8)
        band = 1.6 * 11.0
        num = [it for it in items if _within(it, bx0, bx1)
               and by - band < _cy(it) < by]
        den = [it for it in items if _within(it, bx0, bx1)
               and by < _cy(it) < by + band]
        if not num or not den:
            continue
        for it in num + den:
            items.remove(it)
        tok = "(" + _render_inline(num) + ")/(" + _render_inline(den) + ")"
        items.append({"tok": tok, "x0": bx0, "x1": bx1,
                      "top": by - 6, "bottom": by + 6, "size": 11.0})
    return items


def reconstruct_math(chars, bars=None):
    """Rebuild a readable linear math string from glyph geometry + fraction bars."""
    chars = [dict(c) for c in chars if (c.get("text") or "").strip()]
    if not chars:
        return ""
    bars = list(bars or [])
    items = _fold_lims(chars)
    items = _resolve_fractions(items, bars)
    return _render_inline(items)


# ---------- pipeline integration -------------------------------------------
_ASCII_OPS = set("+-*/=()[]{}<>^_.,|:;'")
_UNI_OPS = set("−→←↔±·×÷√≤≥≠≈∞∑∏∫°πθ")

def _is_math_glyph(t):
    t = (t or "").strip()
    if not t:
        return False
    return all((c.isascii() and (c.isalnum() or c in _ASCII_OPS)) or c in _UNI_OPS
               for c in t)

def is_meaningful_math(s):
    """Keep only reconstructions that actually look like a formula (avoid stray
    page numbers / single letters)."""
    if not s or len(s) < 3:
        return False
    has_struct = any(m in s for m in ("/", "^{", "_{", "→", "=", "√", "∫", "∑"))
    n_digit = sum(c.isdigit() for c in s)
    return has_struct or n_digit >= 2

import re as _re

def is_clean_math(s):
    """Stricter gate: a SINGLE reconstructed formula, not a whole multi-formula
    block mashed together. Geometry reconstruction is reliable per-formula; when a
    block stacks many expressions the output piles up scripts/operators -- we reject
    those rather than store garbage (the prose chunk is kept regardless)."""
    if not is_meaningful_math(s):
        return False
    low = s.lower()
    if any(b in low for b in ("www", ".ir", ".com", "http", "://", "textbook")):
        return False                                  # TOC/footer URLs, not math
    if (s.count("_{") + s.count("^{")) > 3:          # script pileup = mashed
        return False
    if s.count("/(") > 2:                             # several mashed fractions/coords
        return False
    if _re.search(r"\d{5,}", s):                      # long digit run = mashed
        return False
    if _re.search(r"[+\-−=/]{3,}", s):               # operator pileup = mashed
        return False
    if len(s) > 80:                                   # a single formula is short
        return False
    if not (_re.search(r"[A-Za-z]", s) or "=" in s):  # must read like an equation
        return False
    return True

def _segment(chars):
    """Cluster glyphs into individual formulas via 2D connected components, so a
    block holding several expressions is split before reconstruction (a single
    formula's pieces -- symbols, numerator/denominator, limit -- stay together)."""
    n = len(chars)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i

    for i in range(n):
        a = chars[i]; sa = _size(a)
        for j in range(i + 1, n):
            b = chars[j]; ref = max(sa, _size(b))
            dx = max(0.0, max(a["x0"], b["x0"]) - min(a["x1"], b["x1"]))
            dcy = abs(_cy(a) - _cy(b))
            if dx <= 1.2 * ref and dcy <= 2.6 * ref:
                parent[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(chars[i])
    return list(groups.values())


def _bars_for(cluster, bars):
    xs0 = min(c["x0"] for c in cluster); xs1 = max(c["x1"] for c in cluster)
    ys0 = min(c["top"] for c in cluster); ys1 = max(c["bottom"] for c in cluster)
    return [(bx0, bx1, by) for bx0, bx1, by in bars
            if bx1 >= xs0 - 2 and bx0 <= xs1 + 2 and ys0 - 3 <= by <= ys1 + 3]


def reconstruct_region(page, bbox, pad=1.0):
    """Reconstruct the INDIVIDUAL math formulas inside a page bbox. Returns a list
    of meaningful per-formula strings (ordered top-to-bottom, left-to-right).
    bbox = (x0, top, x1, bottom)."""
    x0, top, x1, bottom = bbox
    chars = [c for c in page.chars
             if c["x0"] >= x0 - pad and c["x1"] <= x1 + pad
             and c["top"] >= top - pad and c["bottom"] <= bottom + pad
             and _is_math_glyph(c["text"])]
    if not chars:
        return []
    bars = [(l["x0"], l["x1"], l["top"]) for l in page.lines
            if abs(l["bottom"] - l["top"]) < 3 and (l["x1"] - l["x0"]) > 6
            and l["x0"] >= x0 - pad and l["x1"] <= x1 + pad
            and top - pad <= l["top"] <= bottom + pad]
    out = []
    for cl in _segment(chars):
        if len(cl) < 2:
            continue
        s = reconstruct_math(cl, _bars_for(cl, bars))
        if is_meaningful_math(s):
            anchor = (min(c["top"] for c in cl), min(c["x0"] for c in cl))
            out.append((anchor, s))
    out.sort(key=lambda t: t[0])
    return [s for _, s in out]
