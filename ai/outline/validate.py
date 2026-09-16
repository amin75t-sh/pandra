#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic gates an extracted chapter outline must pass before it is saved.

The model only proposes; nothing is stored unless every section is grounded in
its own pages and the sections cover the chapter end to end with no gaps."""
from ai.cli.ocr_decorative_font_pages import _WORD, _letters, _norm_letters

MIN_SECTIONS, MAX_SECTIONS = 3, 15
MIN_TITLE_WORDS_FOUND = 0.5
MIN_CONCEPTS_FOUND = 0.7


def _found_ratio(words, text):
    if not words:
        return 0.0
    norm = _norm_letters(text)
    page_words = _WORD.findall(norm)
    present = set(page_words)

    # Build set of adjacent-word concatenations (rule 3: exact match of adjacent pairs)
    adjacent_pairs = {page_words[i] + page_words[i+1] for i in range(len(page_words) - 1)} if len(page_words) > 1 else set()

    count = 0
    for w in words:
        # Rule 1: exact match in word set
        if w in present:
            count += 1
        # Rule 2: substring of a single page word (affix/ZWNJ tolerance)
        elif any(w in pw for pw in page_words):
            count += 1
        # Rule 3: exact match with adjacent pair concatenation
        elif w in adjacent_pairs:
            count += 1

    return count / len(words)


def _words(t):
    return _WORD.findall(_norm_letters(t))


def validate_outline(sections, pages):
    errors = []
    if not MIN_SECTIONS <= len(sections) <= MAX_SECTIONS:
        errors.append(f"SECTION_COUNT:{len(sections)}")
    if not sections or not pages:
        return errors or ["EMPTY"]
    index = {p.page: i for i, p in enumerate(pages)}
    seen_keys, prev_end = [], None
    for s in sections:
        key, a, b = s["section_key"], s["page_start"], s["page_end"]
        if a not in index or b not in index:
            errors.append(f"PAGE_NOT_IN_CHAPTER:{key}")
            prev_end = b if b in index else prev_end
            seen_keys.append(key)
            continue
        if index[a] > index[b]:
            errors.append(f"EMPTY_RANGE:{key}")
        if prev_end is None:
            if index[a] != 0:
                errors.append(f"COVERAGE_START:{a}")
        elif index[a] != index[prev_end] + 1:
            errors.append(f"GAP_OR_OVERLAP:{key}")
        prev_end = b
        text = "\n".join(p.text for p in pages[index[a]:index[b] + 1])
        if _found_ratio(_words(s["title"]), text) < MIN_TITLE_WORDS_FOUND:
            errors.append(f"TITLE_NOT_IN_PAGES:{key}")
        concepts = s.get("concepts") or []
        grounded = sum(1 for c in concepts if _found_ratio(_words(c), text) >= 0.5)
        if not concepts or grounded / len(concepts) < MIN_CONCEPTS_FOUND:
            errors.append(f"CONCEPTS_NOT_IN_PAGES:{key}")
        for pk in s.get("prerequisite_section_keys") or []:
            if pk not in seen_keys:
                errors.append(f"BAD_PREREQUISITE:{key}->{pk}")
        seen_keys.append(key)
    if prev_end is not None and prev_end in index and index[prev_end] != len(pages) - 1:
        errors.append(f"COVERAGE_END:{prev_end}")
    return errors
