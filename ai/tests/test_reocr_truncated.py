#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Re-OCR of pages that earlier OCR runs silently truncated (recitation filter)."""
from ai.cli.reocr_truncated import page_label, strip_prompt, verify_superset, lines_without_ids

import json


def test_literature_tool_labels_pages_with_printed_numbers():
    """ocr_literature.py stores page_start = pdf_page - printed_offset, so گاج
    pages are labelled pdf-2 (adabiat_11) and pdf+1 (adabiat_12); every other
    tool stores the pdf page. Getting this wrong splices a page onto its neighbour."""
    assert page_label("ocr_literature", pdf_page=147, printed_offset=2) == 145
    assert page_label("ocr_literature", pdf_page=16, printed_offset=-1) == 17
    assert page_label("ocr_stem_hardpages", pdf_page=120, printed_offset=9) == 120
    assert page_label("ocr_literature", pdf_page=47, printed_offset=None) == 47


def test_strip_prompt_keeps_the_source_tool_conventions():
    """Re-OCR must keep what the page was first built with (LaTeX, diagram prose,
    «***» boxes), only telling the model it sees a strip and may output ---."""
    source = "این صفحهٔ کتاب شیمی دبیرستان است. فرمول‌ها را به LaTeX تبدیل کن."
    p = strip_prompt(source)
    assert source in p and "نوار" in p and "---" in p


LIVE_TRUNCATED = ("علاوه بر آثار زیان بار مصرف سیگار بر بدن هزینه های اقتصادی مصرف دخانیات "
                  "نیز یکی از آثار سوء مصرف آن محسوب می شود بر اساس آخرین آمار سازمان جهانی")
FULL_PAGE = (LIVE_TRUNCATED + " بهداشت سالانه بیش از ده هزار میلیارد دلار برای دخانیات در جهان "
             "هزینه می شود مطابق گزارش بانک جهانی و سازمان جهانی بهداشت بین دو تا سه برابر "
             "هزینهٔ مصرف دخانیات صرف درمان بیماری های ناشی از مصرف آن می شود")


def test_complete_page_containing_the_truncated_text_passes_at_any_length():
    ok, detail = verify_superset(LIVE_TRUNCATED, FULL_PAGE * 3)
    assert ok, detail


def test_fabricated_page_fails():
    ok, _ = verify_superset(LIVE_TRUNCATED, "خداوند متعال انسان را از میان تمام موجودات برگزید "
                                            "و ویژگی های منحصربه فردی به او عطا کرد خلاقیت")
    assert not ok


def test_new_text_shorter_than_the_live_text_fails():
    ok, _ = verify_superset(FULL_PAGE, LIVE_TRUNCATED)
    assert not ok


def test_very_short_truncated_text_is_checked_by_letter_order():
    """adabiat_11 label 70 kept only ~70 letters -- too few words for word recall,
    but still a clear prefix of the real page."""
    ok, detail = verify_superset("علاوه بر آثار زیان بار مصرف سیگار", FULL_PAGE)
    assert ok, detail
    # a long unrelated page offers enough scattered letters to "match" a short text
    # one letter at a time; only contiguous runs may count
    unrelated = ("رنگ آسمان آبی است و ابرها سفیدند باران می بارد و رودخانه به دریا می ریزد "
                 "کوه ها بلندند و درختان سبز در دامنه ها روییده اند ") * 20
    assert not verify_superset("علاوه بر آثار زیان بار مصرف سیگار", unrelated)[0]


def test_vectors_of_rewritten_ids_are_dropped_even_when_the_id_is_reused():
    """Source tools derive ids from the page («-hp-p120-0»), so the complete chunk
    reuses the truncated chunk's id; prepare_embeddings skips known ids and the
    old vector would keep serving the truncated text."""
    lines = [json.dumps({"id": i}) + "\n" for i in ("phy12-hp-p120-0", "phy12-a", "phy12-hp-p120-1")]
    kept = lines_without_ids(lines, {"phy12-hp-p120-0", "phy12-hp-p120-1"})
    assert [json.loads(l)["id"] for l in kept] == ["phy12-a"]


from ai.cli.reocr_truncated import is_truncation_gain


def test_intact_scanned_page_is_not_churned():
    """Most scanned pages were never truncated; a verified re-read of the same
    length adds nothing and would only swap the original packing for a new one."""
    assert not is_truncation_gain(live_letters=1859, new_letters=1818)
    assert not is_truncation_gain(live_letters=1000, new_letters=1100)


def test_truncated_scanned_page_is_replaced():
    assert is_truncation_gain(live_letters=192, new_letters=1981)
    assert is_truncation_gain(live_letters=1055, new_letters=2280)
