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
]


def get_subject_record(token):
    """Resolve any subject token (Persian name, english id, or collection) to its
    registry record. Returns None if unknown. Does not check availability."""
    if not token:
        return None
    t = str(token).strip().lower()
    for s in SUBJECTS:
        if t in (s["subject"].lower(), s["subject_en"].lower(), s["collection"].lower()):
            return dict(s)
    for s in SUBJECTS:                       # loose contains-match (e.g. "شیمی دهم")
        if s["subject"] in str(token) or s["subject_en"].lower() in t:
            return dict(s)
    return None


def get_collection_for_subject(subject):
    rec = get_subject_record(subject)
    return rec["collection"] if rec else None


def get_available_collections():
    """Collections that actually have books (availability-gated)."""
    present = set(get_available_subjects())
    return [s["collection"] for s in SUBJECTS if s["subject"] in present]
