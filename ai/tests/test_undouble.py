#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Repairing bold labels whose every glyph the text layer emitted twice
(«تتممرریینن» -> «تمرین»). A wrong collapse silently corrupts a real word, so a
token is only collapsed when the result is a word the clean corpus already uses."""
from ai.cli.undouble_glyphs import undouble_text

VOCAB = {"تمرین", "پرسش", "فعالیت", "نوسان", "امواج", "جغرافیا", "ایران", "فصل", "و"}


def test_fully_doubled_label_collapses_to_known_word():
    assert undouble_text("تتممرریینن 11 33 در مثال", VOCAB) == "تمرین 1 3 در مثال"


def test_arabic_yeh_variant_does_not_block_the_pair_check():
    """The prototype missed «ففععاالليیتت»: its yeh pair is ي + ی, two code points."""
    assert undouble_text("ففععاالليیتت", VOCAB) == "فعالیت"


def test_short_doubled_token_collapses_only_inside_a_doubled_run():
    assert undouble_text("ننووسساانن وو ااممووااجج", VOCAB) == "نوسان و امواج"


def test_real_words_with_repeated_letters_are_untouched():
    """«الله» has a genuine ل ل; «مستقلّ» and «وو» outside a doubled run are real text."""
    text = "به نام الله و مستقل وو"
    assert undouble_text(text, VOCAB) == text


def test_collapse_to_unknown_word_is_refused():
    """«ببببرر» -> «ببر» is not a corpus word: leave the damage visible rather
    than invent a word."""
    assert undouble_text("ببببرر", VOCAB) == "ببببرر"


def test_doubled_digits_outside_a_doubled_run_are_real_numbers():
    assert undouble_text("سال 1400 و 11 نفر", VOCAB) == "سال 1400 و 11 نفر"


def test_doubled_multi_digit_number_in_a_label_collapses():
    """«1133» is a doubled «13»: four characters, but no letters to look up."""
    assert undouble_text("ممثثاالل 11 1133 در", VOCAB | {"مثال"}) == "مثال 1 13 در"


def test_two_letter_words_collapse_only_when_chained():
    vocab = VOCAB | {"حرکت", "بر", "خط", "مق"}
    assert undouble_text("ححررککتت ببرر خخطط", vocab) == "حرکت بر خط"
    # alone, a 2-letter collapse is too weak to trust even if the corpus has it:
    # 943 two-letter "words" in the real vocab include fragments like «مق»
    assert undouble_text("ممقق ّّددممهه", vocab) == "ممقق ّّددممهه"
