#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Static constants for the extraction pipeline (no I/O, no runtime state)."""

BOOK_META = {
    "book_id": "shimi_12",
    "book": "شیمی ۳",
    "grade": "12",
    "grade_label": "دوازدهم",
    "subject": "شیمی",
    "source_file": "davazdahom-reshte-olomtajrobi-shimi(3)-1404.pdf",
    # source-authority: this is an original official textbook (see books.py)
    "source_kind": "official_textbook",
    "authority_rank": 100,
    "is_official": True,
    "canonical_book_id": "shimi_12",
}

# Chapter boundaries by *printed* page; mapped printed->pdf index at runtime.
# This is the primary/default book's chapter list (kept for the extraction pipeline,
# which is single-book per run). Multi-book structure lives in BOOKS_META (books.py).
CHAPTERS = [
    (1, "مولکول‌ها در خدمت تندرستی", 1, 36),
    (2, "آسایش و رفاه در سایه شیمی", 37, 66),
    (3, "شیمی، جلوه‌ای از هنر، زیبایی و ماندگاری", 67, 90),
    (4, "شیمی، راهی به سوی آینده‌ای روشن‌تر", 91, 123),
]

# main reading column hugs the right margin (Persian/Arabic); False for LTR books
RTL_MAIN_ON_RIGHT = True

# Educational callout headings -> block type. Order matters (specific first).
# Math-specific headings (تعریف/قضیه/قاعده/نکته/کار در کلاس) are included so math
# definitions, theorems/rules and class activities get their own atomic chunk type.
CALLOUT_HEADINGS = [
    ("آیا می دانید", "did_you_know"),
    ("آیا میدانید", "did_you_know"),
    ("خود را بیازمایید", "self_test"),
    ("با هم بیندیشیم", "lets_think"),
    ("فکر کنید", "lets_think"),
    ("کار در کلاس", "activity"),
    ("کاردرکلاس", "activity"),
    ("فعالیت", "activity"),
    ("کاوش کنید", "activity"),
    ("در میان تجربه", "activity"),
    ("تعریف", "definition"),
    ("قضیه", "rule"),
    ("قاعده", "rule"),
    ("نکته", "callout"),
    ("یادآوری", "callout"),
    ("تمرین", "exercise"),
    ("مثال", "example"),        # -> "worked_example" for math books (see classify)
    ("پاسخ", "example"),
]

# chunk size guidance (characters)
TARGET_MIN, TARGET_MAX, HARD_MAX = 500, 1200, 1800

# types kept whole (never split, atomic educational units). Math adds formula,
# definition, rule, worked_example, diagram and callout.
SMALL_TYPES = {"equation", "table", "figure_caption", "did_you_know", "self_test",
               "lets_think", "activity", "exercise", "sidebar", "example",
               "formula", "definition", "rule", "worked_example", "diagram", "callout"}
