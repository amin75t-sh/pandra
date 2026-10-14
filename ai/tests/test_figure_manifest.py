#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Which chunks earn their page's figure crop (ai/cli/build_figure_manifest.py)."""
import pytest

from ai.cli.build_figure_manifest import refers_to_figure


@pytest.mark.parametrize("text", ["در شکل ۲ــ۳ دیده می‌شود", "شکل1ــ2"])
def test_a_numbered_figure_counts_in_every_book(text):
    assert refers_to_figure(text, math_book=False)
    assert refers_to_figure(text, math_book=True)


@pytest.mark.parametrize("text", [
    "با توجه به شکل مقابل", "در شکل روبه‌رو", "مطابق شکل زیر", "نمودار زیر را رسم کنید",
    "شکل داده شده", "نمودارهای مقابل"])
def test_pointing_phrases_count_only_in_math_books(text):
    assert refers_to_figure(text, math_book=True)
    assert not refers_to_figure(text, math_book=False)


@pytest.mark.parametrize("text", ["شکل بازه را بنویسید", "به شکل ساده‌تر بنویسید", "این تابع"])
def test_the_bare_word_shape_never_counts(text):
    assert not refers_to_figure(text, math_book=True)
