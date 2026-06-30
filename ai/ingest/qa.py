#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Chunk validation / QA report generation."""
import re
from collections import Counter
from typing import List
from ai.config import CALLOUT_HEADINGS

def validate_chunks(records: List[dict]) -> dict:
    warnings = []
    by_type = Counter(r["type"] for r in records)
    for r in records:
        t = r["normalized_text"]
        if r["char_length"] > 2000:
            warnings.append({"id": r["id"], "w": "too_long", "len": r["char_length"]})
        if len(re.findall(r"(?<![\w₀-₉])[()](?![\w₀-₉])", t)) >= 6:
            warnings.append({"id": r["id"], "w": "isolated_parens"})
        line_starts = [ln.strip()[:16] for ln in t.split("\n")]
        distinct_heads = {typ for needle, typ in CALLOUT_HEADINGS
                          if any(s.startswith(needle) for s in line_starts)}
        if len(distinct_heads) >= 2:
            warnings.append({"id": r["id"], "w": "mixed_headings",
                             "heads": sorted(distinct_heads)})
        if r["extraction_confidence"] < 0.4:
            warnings.append({"id": r["id"], "w": "low_confidence",
                             "conf": r["extraction_confidence"]})
        if r["type"] == "main_text" and any(n in t[:50] for n, _ in CALLOUT_HEADINGS):
            warnings.append({"id": r["id"], "w": "sidebar_in_main"})
    lens = [r["char_length"] for r in records] or [0]
    return {
        "total_chunks": len(records),
        "chunks_by_type": dict(by_type),
        "avg_chunk_length": round(sum(lens) / len(lens), 1),
        "equation_blocks": by_type.get("equation", 0),
        "table_blocks": by_type.get("table", 0),
        "multicolumn_chunks": sum(1 for r in records if r["column_id"] != "main"),
        "needs_vision_chunks": sum(1 for r in records if r["needs_vision"]),
        "n_warnings": len(warnings),
        "warnings": warnings[:50],
    }
