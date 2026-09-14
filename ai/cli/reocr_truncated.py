#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Re-OCR pages that earlier OCR runs silently truncated.

The gateway's Gemini models stop verbatim page transcription mid-page with
finish_reason "content_filter" (recitation filter). The original ocr_* tools never
checked it, so partial pages went into the corpus. This re-reads such pages in
strips cut at blank pixel rows (see ocr_decorative_font_pages.py), and only
replaces a page when the result is verified:

  * page has a PDF text layer  -> gate against the text layer (_verify_ocr)
  * scanned page, no text layer -> the live (truncated) text must be contained in
    the new text, and the new text must not be shorter (verify_superset)

Each page keeps the conventions of the tool that first built it: prompt (LaTeX,
diagram prose, «***» boxes), chunk packing, record format, chunk ids -- and its
page label: ocr_literature / ocr_math_supplement store the PRINTED page in
page_start, every other tool the pdf page.

Writes (only with --write):
  * output/books/<book_id>/chunks_clean.jsonl   page's chunks replaced
  * the source tool's page cache                 so a re-run of that tool, which
                                                 rebuilds chunks from its cache,
                                                 cannot bring the truncated text back
  * embeddings_ready.jsonl + Chroma               vectors of the page's old AND new
                                                 ids dropped: new chunks reuse page
                                                 derived ids, and prepare_embeddings
                                                 skips ids it has already embedded
Every attempt (verified or not) is logged to output/books/<book_id>/reocr_attempts.jsonl
and reused on re-runs instead of paying for the page again.

Then: python3 -m ai.cli.sync_corpus --write && python3 -m ai.cli.prepare_embeddings
      && python3 -m ai.cli.load_vectordb && python3 -m ai.cli.load_vectordb --check

Usage:
  python3 -m ai.cli.reocr_truncated --pages-file suspects.json            # dry run
  python3 -m ai.cli.reocr_truncated --pages-file suspects.json --write
  (pages file: JSON list of "book_id|label_page")
"""
import argparse
import importlib
import json
import os
import re
import sys
import time
from collections import defaultdict

from ai.cli import ocr_decorative_font_pages as DF
from ai.cli.sync_corpus import prune_jsonl_lines

# chunk `type` written by each source tool -> (module, cache file, page_start holds)
SOURCES = {
    "stem_hardpage_ocr": ("ai.cli.ocr_stem_hardpages", "hardpage_ocr.jsonl", "pdf"),
    "chemistry_hardpage_ocr": ("ai.cli.ocr_chemistry_hardpages", "hardpage_ocr.jsonl", "pdf"),
    "decorative_font_hardpage_ocr": ("ai.cli.ocr_decorative_font_pages", "decorative_font_ocr.jsonl", "pdf"),
    "literature": ("ai.cli.ocr_literature", "ocr_pages.jsonl", "printed"),
    "math_supplement": ("ai.cli.ocr_math_supplement", "ocr_pages.jsonl", "printed"),
}
_PRINTED_LABEL_TOOLS = {"ocr_literature", "ocr_math_supplement"}
MIN_TEXT_LAYER_LETTERS = 300
_FA = re.compile(r"[ء-يٮ-ۓپچژکگی]")
_LA = re.compile(r"[A-Za-z]")


def page_label(tool, pdf_page, printed_offset):
    """The page_start value the source tool stores for a pdf page."""
    if tool.rsplit(".", 1)[-1] in _PRINTED_LABEL_TOOLS:
        return pdf_page - (printed_offset or 0)
    return pdf_page


def strip_prompt(source_prompt):
    return ("این تصویر فقط یک نوار افقی از یک صفحه است، نه کل صفحه؛ دستورهای زیر را روی همین نوار "
            "اجرا کن. اگر این نوار هیچ متنی ندارد، فقط بنویس: ---\n\n" + source_prompt)


def _count(t):
    return len(_FA.findall(t)) + len(_LA.findall(t))


def verify_superset(live, new, min_word_recall=0.9, min_letters=20, min_run=4):
    """The truncated live text must be contained in the new transcription, which
    must not be shorter. Word recall when the live text has enough words, else
    in-order letter recall (a truncated page keeps its beginning)."""
    import difflib
    live_n, new_n = DF._norm_letters(live), DF._norm_letters(new)
    live_letters, new_letters = DF._letters(live_n), DF._letters(new_n)
    if len(live_letters) < min_letters:
        return False, "live text too short to verify"
    if len(new_letters) < 0.9 * len(live_letters):
        return False, f"new text shorter ({len(new_letters)} < {len(live_letters)} letters)"
    words = DF._WORD.findall(live_n)
    if len(words) >= DF.MIN_CLEAN_WORDS:
        new_words = set(DF._WORD.findall(new_n))
        recall = sum(1 for w in words if w in new_words or w in new_letters) / len(words)
        return recall >= min_word_recall, f"word_recall={recall:.3f}"
    sm = difflib.SequenceMatcher(None, live_letters, new_letters, autojunk=False)
    # only contiguous runs count: a long candidate otherwise "matches" a short
    # text one scattered letter at a time
    recall = sum(b.size for b in sm.get_matching_blocks() if b.size >= min_run) / len(live_letters)
    return recall >= min_word_recall, f"letter_recall={recall:.3f}"


MIN_GAIN = 1.15


def is_truncation_gain(live_letters, new_letters):
    """A scanned page is only replaced when the re-read is clearly longer: most
    were never truncated, and swapping an intact page for an equivalent re-read
    only churns its original packing."""
    return new_letters >= MIN_GAIN * max(live_letters, 1)


def lines_without_ids(lines, ids):
    keep = set()
    for line in lines:
        if line.strip():
            cid = json.loads(line)["id"]
            if cid not in ids:
                keep.add(cid)
    kept, _ = prune_jsonl_lines(lines, keep)
    return kept


# ---- driver ----------------------------------------------------------------------
def _source_for(rows):
    for r in rows:
        if r.get("type") in SOURCES:
            return SOURCES[r["type"]]
    return SOURCES["decorative_font_hardpage_ocr"]   # text_pdf pages flagged needs_vision


def _prompt_for(mod, bm):
    if hasattr(mod, "OCR_PROMPT_TMPL"):
        return mod.OCR_PROMPT_TMPL.format(subject=bm["subject"])
    return mod.OCR_PROMPT


def _pdf_page_for(tool, label, printed_offset):
    if tool.rsplit(".", 1)[-1] in _PRINTED_LABEL_TOOLS:
        return label + (printed_offset or 0)
    return label


def _chunks(mod, text):
    min_chars = getattr(mod, "MIN_CHUNK_CHARS", 40)
    is_ad = getattr(mod, "_is_ad", lambda _t: False)
    return [u for u in mod._pack(mod._split_units(text)) if len(u.strip()) >= min_chars and not is_ad(u)]


def main() -> int:
    import pypdfium2 as pdfium
    from ai.config import OUTPUT_DIR, get_book_meta, book_pdf_path, get_collection_for_subject

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pages-file", required=True)
    ap.add_argument("--strips", type=int, default=4)
    ap.add_argument("--retry-strips", type=int, default=8)
    ap.add_argument("--model", default=None,
                    help="vision model on the gateway (default: the source tools' OCR_MODEL)")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    if args.model:
        DF.OCR_MODEL = args.model

    wanted = defaultdict(list)
    for key in json.load(open(args.pages_file, encoding="utf-8")):
        b, p = key.split("|")
        wanted[b].append(int(p))

    books_out = os.path.join(OUTPUT_DIR, "books")
    summary, dropped_by_coll = defaultdict(list), defaultdict(set)
    for bid, labels in wanted.items():
        bm = get_book_meta(book_id=bid)
        chunks_path = os.path.join(books_out, bid, "chunks_clean.jsonl")
        rows = [json.loads(l) for l in open(chunks_path, encoding="utf-8") if l.strip()]
        by_label = defaultdict(list)
        for r in rows:
            by_label[r["page_start"]].append(r)
        attempts_path = os.path.join(books_out, bid, "reocr_attempts.jsonl")
        attempts = {}
        if os.path.exists(attempts_path):
            for l in open(attempts_path, encoding="utf-8"):
                a = json.loads(l)
                if a.get("text"):
                    attempts[a["label"]] = a
        doc = pdfium.PdfDocument(book_pdf_path(bm))
        replaced_labels, new_records, cache_rows = set(), [], defaultdict(list)
        with open(attempts_path, "a", encoding="utf-8") as att:
            for label in sorted(set(labels)):
                live_rows = by_label.get(label, [])
                if not live_rows:
                    summary[bid].append((label, "no live chunks for this label -- skipped"))
                    continue
                modname, cache_file, _ = _source_for(live_rows)
                mod = importlib.import_module(modname)
                pdf_page = _pdf_page_for(modname, label, bm.get("printed_offset"))
                if not 1 <= pdf_page <= len(doc):
                    summary[bid].append((label, f"pdf page {pdf_page} out of range"))
                    continue
                if label in attempts:
                    text = attempts[label]["text"]
                    # attempts logged before the model was recorded came from the tools' default
                    mod.OCR_MODEL = attempts[label].get("model", "ag/gemini-3-flash")
                else:
                    mod.OCR_MODEL = DF.OCR_MODEL          # recorded in extraction_method
                    text, err = "", None
                    for n in (args.strips, args.retry_strips):
                        try:
                            text = DF._ocr_page_strips(doc[pdf_page - 1], n, prompt=strip_prompt(_prompt_for(mod, bm)))
                            err = None
                            break
                        except Exception as e:                       # noqa: BLE001 - reported per page
                            err = f"{type(e).__name__}: {str(e)[:80]}"
                    text = DF._clean_strip_text(text) if text else ""
                    att.write(json.dumps({"label": label, "pdf_page": pdf_page, "text": text,
                                          "error": err, "model": DF.OCR_MODEL, "at": time.time()},
                                         ensure_ascii=False) + "\n")
                    att.flush()
                    if not text:
                        summary[bid].append((label, f"OCR failed: {err}"))
                        continue
                live = "\n".join(r.get("normalized_text") or r.get("text") or "" for r in live_rows)
                text_layer = doc[pdf_page - 1].get_textpage().get_text_range()
                if _count(text_layer) >= MIN_TEXT_LAYER_LETTERS:
                    ok, recall, ratio = DF._verify_ocr(text_layer, text)
                    detail = f"text-layer word_recall={recall} letter_ratio={ratio}"
                else:
                    ok, detail = verify_superset(live, text)
                    detail = "superset " + detail
                    if ok and not is_truncation_gain(_count(live), _count(text)):
                        summary[bid].append((label, f"INTACT kept ({detail}; letters {_count(live)} -> {_count(text)})"))
                        continue
                gain = f"letters {_count(live)} -> {_count(text)}"
                if not ok:
                    summary[bid].append((label, f"REJECTED {detail}; {gain}"))
                    continue
                chapter, title = live_rows[0].get("chapter", ""), live_rows[0].get("chapter_title", "")
                units = _chunks(mod, text)
                if not units:
                    summary[bid].append((label, "verified but produced no chunks -- skipped"))
                    continue
                recs = [mod._record(bm, chapter, title, label, seq, u) for seq, u in enumerate(units)]
                new_records += recs
                replaced_labels.add(label)
                cache_rows[cache_file].append({"pdf_page": pdf_page, "printed": pdf_page - (bm.get("printed_offset") or 0),
                                               "text": text, "reocr": "strips-verified"})
                coll = get_collection_for_subject(bm["subject"])
                dropped_by_coll[coll] |= {r["id"] for r in live_rows} | {r["id"] for r in recs}
                summary[bid].append((label, f"OK {detail}; {gain}; {len(recs)} chunks"))

        if args.write and replaced_labels:
            kept = [r for r in rows if r["page_start"] not in replaced_labels]
            combined = sorted(kept + new_records, key=lambda r: (r["page_start"], r["id"]))
            tmp = chunks_path + ".reocr.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                for r in combined:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            os.replace(tmp, chunks_path)
            for cache_file, entries in cache_rows.items():
                with open(os.path.join(books_out, bid, cache_file), "a", encoding="utf-8") as f:
                    for e in entries:
                        f.write(json.dumps(e, ensure_ascii=False) + "\n")

    tally = defaultdict(int)
    for bid, items in summary.items():
        for label, msg in items:
            print(f"{bid} p{label}: {msg}")
            tally[msg.split(" ", 1)[0]] += 1
    print("\n" + "  ".join(f"{k}: {v}" for k, v in sorted(tally.items())))

    if not args.write:
        print("dry run -- nothing written (OCR attempts are cached for the --write run).")
        return 0
    ids = set().union(*dropped_by_coll.values()) if dropped_by_coll else set()
    emb = os.path.join(OUTPUT_DIR, "embeddings_ready.jsonl")
    kept = lines_without_ids(open(emb, encoding="utf-8").readlines(), ids)
    tmp = emb + ".reocr.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(kept)
    os.replace(tmp, emb)
    from ai.index.vector_store import get_store
    for coll, cids in dropped_by_coll.items():
        store = get_store(coll)
        present = store.existing_ids(sorted(cids))
        if present:
            store.col.delete(ids=list(present))
        print(f"  {coll}: {len(present)} vectors dropped for re-embedding")
    print("next: sync_corpus --write && prepare_embeddings && load_vectordb && load_vectordb --check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
