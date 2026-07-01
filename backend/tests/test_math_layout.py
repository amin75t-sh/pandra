#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Geometry-based math reconstruction tests (no PDF/network needed)."""
from ai.ingest.math_layout import reconstruct_math, is_meaningful_math, is_clean_math


def _c(t, x0, top, size=11.0, w=5.0, h=11.0):
    return {"text": t, "x0": x0, "x1": x0 + w, "top": top, "bottom": top + h, "size": size}


def test_lim_with_under_limit():
    # 'lim' on the baseline, 'x→5' smaller and directly below it -> LaTeX \lim
    chars = [_c("l", 99, 461), _c("i", 102, 461), _c("m", 105, 461),
             _c("x", 98, 471, size=8), _c("→", 103, 471, size=8), _c("5", 110, 471, size=8)]
    out = reconstruct_math(chars, [])
    assert out == r"\lim_{x\to 5}", out


def test_fraction_from_bar():
    # numerator 'x+2' above the bar, denominator 'x' below it -> LaTeX \frac
    bar = (10, 40, 50)        # x0, x1, y
    chars = [_c("x", 12, 38), _c("+", 20, 38), _c("2", 28, 38),
             _c("x", 22, 56)]
    out = reconstruct_math(chars, [bar])
    assert out == r"\frac{x+2}{x}", out


def test_superscript_exponent():
    # x with a small raised '2'
    chars = [_c("x", 10, 100), _c("2", 16, 96, size=8)]
    out = reconstruct_math(chars, [])
    assert out == "x^{2}", out


def test_real_p59_lim_fraction():
    """The exact glyph layout from riazi_12 p59: lim_{x→5}(x^2-3x+2)/(x+1)=..."""
    chars = [
        _c("l", 99.0, 461.1), _c("i", 101.9, 461.1), _c("m", 105.0, 461.1),
        _c("x", 97.9, 470.7, size=8), _c("→", 102.6, 471.1, size=8), _c("5", 110.4, 470.6, size=8),
        _c("x", 116.3, 453.5), _c("2", 122.4, 450.7, size=8), _c("−", 129.4, 454.0),
        _c("3", 137.3, 453.4), _c("x", 143.2, 453.5), _c("+", 151.5, 454.0), _c("2", 159.1, 453.4),
        _c("x", 130.5, 467.6), _c("+", 138.8, 468.1), _c("1", 145.8, 467.5),
        _c("=", 167.4, 460.9),
    ]
    bars = [(116, 165, 466)]
    out = reconstruct_math(chars, bars)
    norm = out.replace(" ", "")          # inter-token spacing depends on glyph widths
    assert norm.startswith(r"\lim_{x\to5}"), out
    assert r"\frac{x^{2}-3x+2}{x+1}" in norm, out


def test_meaningfulness_filter():
    assert is_meaningful_math(r"\lim_{x\to 5}\frac{x+2}{x}")
    assert is_meaningful_math("x^{2}+1")
    assert not is_meaningful_math("ل")          # single non-math glyph
    assert not is_meaningful_math("a")          # single letter, no structure


def test_clean_math_gate():
    # a real multi-term LaTeX derivation survives the relaxed gate ...
    assert is_clean_math(r"\frac{x^{2}-3x+2}{x+1}=x-2")
    # ... but obvious non-math (a footer URL) and mashed pileups do not
    assert not is_clean_math("www.roshd.ir 1404")
    assert not is_clean_math("^{2}^{3}^{4}^{5}^{6}^{7}^{8}")
