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
