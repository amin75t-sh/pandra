#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Join the per-window section proposals into one ordered, gap-free outline.

Ranges are rebuilt from section START pages only: each section runs until the
page before the next section starts, so the model's page_end guesses can never
leave a gap or an overlap."""
from ai.cli.ocr_decorative_font_pages import _norm_letters


def _same_title(a, b):
    return _norm_letters(a).strip() == _norm_letters(b).strip()


def _dedupe(items):
    out = []
    for x in items:
        if x not in out:
            out.append(x)
    return out


def merge_window_sections(window_sections, pages, min_chars=600):
    index = {p.page: i for i, p in enumerate(pages)}
    flat = [dict(s, concepts=list(s.get("concepts") or []))
            for ws in window_sections for s in ws if s.get("page_start") in index]
    flat.sort(key=lambda s: index[s["page_start"]])

    merged = []
    for s in flat:
        if merged and (_same_title(merged[-1]["title"], s["title"])
                       or index[s["page_start"]] <= index[merged[-1]["page_start"]]):
            merged[-1]["concepts"] = _dedupe(merged[-1]["concepts"] + s["concepts"])
            continue
        merged.append(s)

    for i, s in enumerate(merged):
        s["page_start"] = pages[0].page if i == 0 else s["page_start"]
        s["page_end"] = (pages[index[merged[i + 1]["page_start"]] - 1].page
                         if i + 1 < len(merged) else pages[-1].page)

    def size(s):
        return sum(len(p.text) for p in pages[index[s["page_start"]]:index[s["page_end"]] + 1])

    out = []
    for s in merged:
        if out and size(s) < min_chars:
            out[-1]["page_end"] = s["page_end"]
            out[-1]["concepts"] = _dedupe(out[-1]["concepts"] + s["concepts"])
            continue
        out.append(s)

    return [{"section_key": f"s{i}", "title": s["title"], "page_start": s["page_start"],
             "page_end": s["page_end"], "concepts": s["concepts"], "prerequisite_section_keys": []}
            for i, s in enumerate(out, start=1)]
