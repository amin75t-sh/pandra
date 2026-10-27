#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OCR clean-up rules for the final exam bank (durations, sign-off lines)."""
from types import SimpleNamespace

from backend.scripts import fix_final_exam_data as fx


def test_misread_durations_are_invalid():
    assert fx.valid_duration(90) and fx.valid_duration(120) and fx.valid_duration(75)
    assert not fx.valid_duration(111)
    assert not fx.valid_duration(58)
    assert not fx.valid_duration(200)
    assert fx.valid_duration(45) and fx.valid_duration(180)   # what ingest accepted stays


def test_reversed_digits_are_read_back():
    assert fx.fixed_duration(58, [90, 90]) == 85      # RTL text layer: «۸۵ دقیقه» stored as 58
    assert fx.fixed_duration(111, [90, 90, 80]) == 90  # no sensible reading: the siblings' time


def test_a_bad_duration_takes_its_siblings_usual_time():
    assert fx.usual_duration([90, 90, 111, 80]) == 90
    assert fx.usual_duration([111]) == fx.DEFAULT_DURATION


def test_trailing_sign_off_lines_are_dropped():
    cases = [
        "نیمه عمر چند ساعت است؟\n\nموفق وسربلند باشید.",
        "مقایسه کنید؟\n\nدرپناه حق موفق و پیروز باشید.",
        "بنویسید.\n«پیروز و سربلند باشید»",
        "کنید.\n«با آرزوی موفقیت برای شما دانش آموزان عزیز»",
        'د) الجواب: لا / .\n" نَرجو لَكُم التَّوفيقَ و النَّجاح "',
    ]
    for body in cases:
        assert "\n" not in fx.strip_closing(body).split("\n")[-1]
        assert fx.strip_closing(body) == body.split("\n")[0]


def test_sentences_that_only_mention_success_are_kept():
    for body in (
        "چرا انجام شکار گروهی موفقیت بیشتری دارد؟",
        "بعد از پیروزی انقلاب «……» انتخاب شد.",
        "ج) نَجَحَ: موفق شد",
        "سؤال\nد) کانَ التَّوْفیقُ حَظّي فی الحَیاةِ.",
        "موفق باشید",   # nothing would be left: keep the body as it is
    ):
        assert fx.strip_closing(body) == body


def test_reversed_lam_alef_is_fixed_only_into_known_words():
    vocab = fx.vocabulary(["به سؤالات بالا پاسخ دهید", "الأفعال", "انا"])
    assert fx.fix_lam_alef("به سؤاالت باال پاسخ دهید", vocab) == "به سؤالات بالا پاسخ دهید"
    assert fx.fix_lam_alef("األَفعالِ", vocab) == "الأَفعالِ"          # harakat kept
    assert fx.fix_lam_alef("اناالحق", vocab) == "اناالحق"              # «انا الحق», not a known word
    assert fx.fix_lam_alef("صلی االلهُ علیه", vocab) == "صلی اللهُ علیه"  # always الله


def test_plan_only_lists_exams_that_change():
    q_ok = SimpleNamespace(label="1", body_md="سؤال سالم", official_answer_md="جواب")
    q_tail = SimpleNamespace(label="2", body_md="سؤال آخر\nموفق باشید", official_answer_md="جواب")
    good = SimpleNamespace(subject="physics", grade=10, duration_minutes=90, questions=[q_ok])
    bad = SimpleNamespace(subject="physics", grade=10, duration_minutes=111, questions=[q_tail])
    out = fx.plan([good, bad])
    assert len(out) == 1
    exam, dur, edits = out[0]
    assert exam is bad and dur == 90 and edits == [(q_tail, "body_md", "سؤال آخر")]
    assert bad.duration_minutes == 111   # plan never mutates
