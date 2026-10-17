#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Subjects <-> collections registry (label map for the retrieval router).

Known subject label mapping. A subject is only *available* for retrieval when it
actually has at least one configured book (see get_available_collections). Listing
a subject here is NOT inventing books -- it only lets the router resolve a user's
subject token and answer "unsupported" intelligently for subjects with no books yet.
"""
from .books import get_available_subjects

SUBJECTS = [
    {"subject": "شیمی",       "subject_en": "chemistry",  "collection": "chemistry_books"},
    {"subject": "فیزیک",      "subject_en": "physics",    "collection": "physics_books"},
    {"subject": "ریاضی",      "subject_en": "math",       "collection": "math_books"},
    {"subject": "عربی",       "subject_en": "arabic",     "collection": "arabic_books"},
    {"subject": "زیست‌شناسی", "subject_en": "biology",    "collection": "biology_books"},
    {"subject": "فارسی",      "subject_en": "farsi",      "collection": "farsi_books"},
    # ---- newly onboarded non-STEM subjects (ai/books/new_books/); each gets
    # its own collection -- without an entry here, get_collection_for_subject
    # falls back to the (misleadingly-named legacy default) COLLECTION =
    # "chemistry_books", silently dumping unrelated subjects into it.
    {"subject": "دفاعی",                        "subject_en": "defense",            "collection": "defense_books"},
    {"subject": "کارآفرینی",                     "subject_en": "entrepreneurship",   "collection": "entrepreneurship_books"},
    {"subject": "جغرافیا",                       "subject_en": "geography",          "collection": "geography_books"},
    {"subject": "آزمایشگاه علوم تجربی",           "subject_en": "lab",                "collection": "lab_books"},
    {"subject": "سواد رسانه‌ای",                  "subject_en": "media_literacy",     "collection": "media_literacy_books"},
    {"subject": "دین و زندگی",                   "subject_en": "religion",           "collection": "religion_books"},
    {"subject": "نگارش",                         "subject_en": "writing",            "collection": "writing_books"},
    {"subject": "زبان انگلیسی",                  "subject_en": "english",            "collection": "english_books"},
    {"subject": "هنر",                           "subject_en": "art",                "collection": "art_books"},
    {"subject": "تاریخ معاصر",                    "subject_en": "history",            "collection": "history_books"},
    {"subject": "زمین‌شناسی",                    "subject_en": "geology",            "collection": "geology_books"},
    {"subject": "انسان و محیط زیست",              "subject_en": "human_environment",  "collection": "environment_books"},
    {"subject": "مدیریت خانواده و سبک زندگی",     "subject_en": "family_life",        "collection": "family_books"},
    {"subject": "سلامت و بهداشت",                 "subject_en": "health",             "collection": "health_books"},
    {"subject": "هویت اجتماعی",                   "subject_en": "social_identity",    "collection": "social_identity_books"},
    # ---- رشته-specific subjects (ai/books/new_books/{riazi,ensani}/); a subject a
    # learner's رشته does not study is narrowed away by ai.config.grades.
    {"subject": "حسابان",                         "subject_en": "calculus",               "collection": "calculus_books"},
    {"subject": "هندسه",                          "subject_en": "geometry",               "collection": "geometry_books"},
    {"subject": "آمار و احتمال",                   "subject_en": "statistics_probability", "collection": "statistics_probability_books"},
    {"subject": "ریاضیات گسسته",                   "subject_en": "discrete_math",          "collection": "discrete_math_books"},
    {"subject": "ریاضی و آمار",                    "subject_en": "math_statistics",        "collection": "math_statistics_books"},
    {"subject": "علوم و فنون ادبی",                "subject_en": "literary_sciences",      "collection": "literary_sciences_books"},
    {"subject": "اقتصاد",                         "subject_en": "economics",              "collection": "economics_books"},
    {"subject": "منطق",                           "subject_en": "logic",                  "collection": "logic_books"},
    {"subject": "فلسفه",                          "subject_en": "philosophy",             "collection": "philosophy_books"},
    {"subject": "روان‌شناسی",                      "subject_en": "psychology",             "collection": "psychology_books"},
    {"subject": "جامعه‌شناسی",                     "subject_en": "sociology",              "collection": "sociology_books"},
    {"subject": "تاریخ",                          "subject_en": "humanities_history",     "collection": "humanities_history_books"},
    {"subject": "تحلیل فرهنگی",                    "subject_en": "cultural_analysis",      "collection": "cultural_analysis_books"},
]

# Subjects whose books carry 2D formulas: extraction rebuilds them as LaTeX
# (ai/cli/run_pipeline.py) instead of leaving glyph soup.
MATH_SUBJECTS = frozenset({"ریاضی", "حسابان", "هندسه", "آمار و احتمال",
                           "ریاضیات گسسته", "ریاضی و آمار"})


def _key(text):
    """Comparison form: lower-case, no ZWNJ or spaces, so «روانشناسی»,
    «روان شناسی» and «روان‌شناسی» are one subject."""
    return str(text).lower().replace("\u200c", "").replace(" ", "")


def get_subject_record(token):
    """Resolve any subject token (Persian name, english id, or collection) to its
    registry record. Returns None if unknown. Does not check availability."""
    if not token:
        return None
    t = _key(token)
    for s in SUBJECTS:
        if t in (_key(s["subject"]), _key(s["subject_en"]), _key(s["collection"])):
            return dict(s)
    # loose contains-match (e.g. "شیمی دهم"). The LONGEST name wins, so
    # «ریاضی و آمار دهم» is ریاضی و آمار, not ریاضی, and «تاریخ معاصر ایران» is
    # تاریخ معاصر, not تاریخ.
    best, best_len = None, 0
    for s in SUBJECTS:
        for name in (_key(s["subject"]), _key(s["subject_en"])):
            if name in t and len(name) > best_len:
                best, best_len = s, len(name)
    return dict(best) if best else None


def get_collection_for_subject(subject):
    rec = get_subject_record(subject)
    return rec["collection"] if rec else None


def get_available_collections():
    """Collections that actually have books (availability-gated)."""
    present = set(get_available_subjects())
    return [s["collection"] for s in SUBJECTS if s["subject"] in present]
