#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Driver: process pages -> blocks -> records -> output files + QA report."""
import sys, json, re, os
import pdfplumber
import ai.textbook_pipeline as TB

PDF = TB.BOOK_META["source_file"]
PRINTED_OFFSET = 9   # pdf 1-based page N  ->  printed page (N - OFFSET); estimate
OUTPUT_DIR = "output"          # all chunk/report files are written here
def out(name): return os.path.join(OUTPUT_DIR, name)

def process_page(page, page1: int):
    """Return (records, page_diag) for one PDF page."""
    words = TB.extract_words_with_bboxes(page)
    if not words:
        return [], {"page": page1, "multicolumn": False, "needs_vision": False,
                    "reasons": [], "blocks": 0}
    blocks, is_multi = TB.detect_columns(words, page.width)
    blocks = TB.order_blocks_rtl(blocks)

    rendered = [TB.render_block(b) for b in blocks]
    needs_vision, reasons, page_conf = TB.detect_hard_pages(page, blocks, rendered)

    block_units = []
    for b, (text, meta, conf) in zip(blocks, rendered):
        if not text.strip():
            continue
        has_eq = any(m["kind"] == "equation" for m in meta)
        n_formula = sum(1 for m in meta if m["kind"] == "formula")
        is_sidebar = b.column_id != "main"
        typ = TB.classify_block_type(text, is_sidebar, has_eq)
        # a block dominated by formula-dense (operator-less) lines is a table
        if typ in ("main_text", "sidebar") and n_formula >= 2:
            typ = "table"
        eq_text = "\n".join(l for l, m in zip(text.split("\n"), meta)
                            if m["kind"] == "equation") or None
        block_units.append({
            "block": b, "text": text, "type": typ, "conf": conf,
            "needs_vision": needs_vision, "reasons": reasons,
            "eq_text": eq_text, "page1": page1,
        })

    chunked = TB.create_educational_chunks(block_units)
    records = []
    for seq, bu in enumerate(chunked):
        records.append(TB.build_record(
            bu["text"], bu.get("eq_text"), bu["block"], bu["page1"],
            bu["type"], bu["conf"], bu["needs_vision"], bu["reasons"],
            PRINTED_OFFSET, seq))
    diag = {"page": page1, "multicolumn": is_multi, "needs_vision": needs_vision,
            "reasons": reasons, "blocks": len(blocks)}
    return records, diag

def run(pdf_pages_0based, out_prefix="chunks_clean"):
    os.makedirs(OUTPUT_DIR, exist_ok=True)   # create the output folder
    pdf = pdfplumber.open(PDF)
    all_records, diags = [], []
    for idx in pdf_pages_0based:
        recs, diag = process_page(pdf.pages[idx], idx + 1)
        all_records.extend(recs)
        diags.append(diag)
    pdf.close()

    TB.write_jsonl(out(f"{out_prefix}.jsonl"), all_records)
    qa = TB.validate_chunks(all_records)
    qa["total_pages_processed"] = len(diags)
    qa["multicolumn_pages"] = [d["page"] for d in diags if d["multicolumn"]]
    qa["hard_pages"] = [{"page": d["page"], "reasons": d["reasons"]}
                        for d in diags if d["needs_vision"]]
    with open(out("extraction_report.json"), "w", encoding="utf-8") as f:
        json.dump(qa, f, ensure_ascii=False, indent=2)

    # hard_pages.json
    hard = [{"page": d["page"], "reasons": d["reasons"],
             "render_hint": "send page image to vision LLM"}
            for d in diags if d["needs_vision"]]
    with open(out("hard_pages.json"), "w", encoding="utf-8") as f:
        json.dump(hard, f, ensure_ascii=False, indent=2)

    # markdown report
    write_md_report(qa, diags)
    # sample_review.jsonl : up to 20 diverse chunks
    write_sample_review(all_records)
    return all_records, qa, diags

def write_md_report(qa, diags):
    lines = ["# Extraction Report\n",
             f"- Pages processed: **{qa['total_pages_processed']}**",
             f"- Chunks produced: **{qa['total_chunks']}**",
             f"- Avg chunk length: **{qa['avg_chunk_length']}** chars",
             f"- Equation blocks: **{qa['equation_blocks']}**",
             f"- Table blocks: **{qa['table_blocks']}**",
             f"- Multi-column pages: **{len(qa['multicolumn_pages'])}** "
             f"{qa['multicolumn_pages']}",
             f"- Pages needing vision: **{len(qa['hard_pages'])}**",
             f"- Sidebar/secondary-column chunks: **{qa['multicolumn_chunks']}**",
             f"- Warnings: **{qa['n_warnings']}**\n",
             "## Chunks by type\n"]
    for t, c in sorted(qa["chunks_by_type"].items(), key=lambda x: -x[1]):
        lines.append(f"- `{t}`: {c}")
    lines.append("\n## Hard pages (vision queue)\n")
    for h in qa["hard_pages"]:
        lines.append(f"- p{h['page']}: {', '.join(h['reasons'])}")
    lines.append("\n## Sample warnings\n")
    for w in qa["warnings"][:15]:
        lines.append(f"- {w}")
    with open(out("extraction_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

def write_sample_review(records):
    want = ["main_text", "sidebar", "did_you_know", "self_test", "lets_think",
            "activity", "exercise", "equation", "table", "figure_caption"]
    picked, seen = [], {}
    for r in records:
        seen.setdefault(r["type"], [])
        if len(seen[r["type"]]) < 3:
            seen[r["type"]].append(r)
    # round-robin to reach ~20, prioritizing the requested mix
    for t in want:
        for r in seen.get(t, []):
            if len(picked) < 20:
                picked.append(r)
    for r in records:
        if len(picked) >= 20: break
        if r not in picked: picked.append(r)
    TB.write_jsonl(out("sample_review.jsonl"), picked[:20])

def _page_count():
    pdf = pdfplumber.open(PDF); n = len(pdf.pages); pdf.close(); return n

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "sample"
    if mode == "sample":
        pages = list(range(10, 18))           # quick 8-page test
    elif mode == "all":
        pages = list(range(_page_count()))    # whole book (all 136 pages)
    elif mode == "chapter1":
        pages = list(range(9, 36))            # chapter 1 content
    else:
        pages = [int(x) - 1 for x in sys.argv[1:]]
    recs, qa, diags = run(pages)
    print(f"pages={qa['total_pages_processed']} chunks={qa['total_chunks']} "
          f"multicol={len(qa['multicolumn_pages'])} hard={len(qa['hard_pages'])} "
          f"warnings={qa['n_warnings']}")
