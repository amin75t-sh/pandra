#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""After a splice replaces chunk ids in a per-book file, the combined file,
embeddings_ready.jsonl and Chroma must drop the old ids -- prepare_embeddings.py
and load_vectordb.py only ever add, so stale rows would otherwise be re-inserted
into the live collection on the next load."""
import json

from ai.cli.sync_corpus import prune_jsonl_lines


def _line(cid):
    return json.dumps({"id": cid, "payload": {"book_id": "health_12"}}) + "\n"


def test_rows_whose_id_left_the_combined_file_are_pruned():
    lines = [_line("hlt12-a"), _line("hlt12-old-p24"), _line("hlt12-b")]
    kept, dropped = prune_jsonl_lines(lines, keep_ids={"hlt12-a", "hlt12-b", "hlt12-df-p24-0"})
    assert [json.loads(l)["id"] for l in kept] == ["hlt12-a", "hlt12-b"]
    assert dropped == ["hlt12-old-p24"]


def test_blank_lines_are_not_treated_as_rows():
    kept, dropped = prune_jsonl_lines([_line("x"), "\n"], keep_ids={"x"})
    assert len(kept) == 1 and dropped == []


def _row(cid, text):
    return json.dumps({"id": cid, "payload": {"normalized_text": text}}) + "\n"


def test_a_row_whose_text_changed_under_the_same_id_is_pruned():
    """A re-OCR keeps the id (same page, same seq) but replaces the text; the
    embedding must be redone, and prepare_embeddings only embeds missing ids."""
    lines = [_row("phy12-hp-p30-0", "x_2 = 4 m"), _row("phy12-a", "same")]
    kept, dropped = prune_jsonl_lines(
        lines, keep_ids={"phy12-hp-p30-0", "phy12-a"},
        texts={"phy12-hp-p30-0": "x_2 = 0", "phy12-a": "same"})
    assert dropped == ["phy12-hp-p30-0"]
    assert [json.loads(l)["id"] for l in kept] == ["phy12-a"]
