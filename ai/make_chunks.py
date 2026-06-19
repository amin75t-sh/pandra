#!/usr/bin/env python3
"""Sample extractor + structure-aware chunker for the Persian chemistry textbook.
Outputs clean, logical-order Persian chunks with metadata to chunks.jsonl.
This is a SAMPLE to inspect quality before building the full RAG pipeline.
"""
import json, re, sys
import pdfplumber

PDF = "davazdahom-reshte-olomtajrobi-shimi(3)-1404.pdf"

# --- 1. RTL fix: extracted text is in VISUAL order (line + chars reversed) ---
LATIN_RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.,()\[\]=+\-/×·°%]*")

def fix_line(visual: str) -> str:
    """Convert one visual-order line to logical Persian reading order."""
    logical = visual[::-1]                     # reverse: fixes word+char order for RTL
    # the reversal also flipped embedded latin/number runs -> flip those back
    return LATIN_RUN.sub(lambda m: m.group(0)[::-1], logical)

# --- 2. Persian normalization (light; use `hazm` for production) ---
def normalize(t: str) -> str:
    t = t.replace("ي", "ی").replace("ك", "ک").replace("ﻻ", "لا")
    t = t.replace("ـ", "")                     # tatweel
    t = re.sub(r"[ \t]+", " ", t)
    return t.strip()

def page_lines(page):
    words = page.extract_words(use_text_flow=False)
    lines = {}
    for w in words:
        key = round(w["top"] / 3)              # bucket words into visual lines
        lines.setdefault(key, []).append(w)
    out = []
    for key in sorted(lines):
        ws = sorted(lines[key], key=lambda w: w["x0"])   # visual left->right
        visual = " ".join(w["text"] for w in ws)
        out.append(normalize(fix_line(visual)))
    return out

# --- 3. classify callout-box lines so they become their own chunk type ---
CALLOUTS = {
    "آیا می دانید": "did_you_know",
    "خود را بیازمایید": "self_test",
    "با هم بیندیشیم": "lets_think",
    "در میان تجربه": "experiment",
    "مثال": "example",
}
def classify(text: str) -> str:
    for k, v in CALLOUTS.items():
        if k in text:
            return v
    return "concept"

# --- 4. chunk: group lines into paragraphs, pack to ~target chars ---
def chunk_pages(pdf, pages, chapter, chapter_title):
    TARGET = 600          # chars (~300-400 Persian tokens); overlap 1 line
    chunks, buf, buf_pages = [], [], set()
    idx = 0
    def flush():
        nonlocal buf, buf_pages, idx
        if not buf:
            return
        text = "\n".join(buf).strip()
        if len(text) < 40:
            buf, buf_pages = [], set()
            return
        idx += 1
        chunks.append({
            "id": f"ch{chapter}-{idx:03d}",
            "text": text,
            "chapter": chapter,
            "chapter_title": chapter_title,
            "page_start": min(buf_pages),
            "page_end": max(buf_pages),
            "type": classify(text),
            "subject": "شیمی",
            "grade": 12,
            "char_len": len(text),
        })
        tail = buf[-1:]                         # 1-line overlap
        buf, buf_pages = tail[:], set(buf_pages) if buf_pages else set()

    for pno in pages:
        for ln in page_lines(pdf.pages[pno]):
            if not ln:
                continue
            buf.append(ln)
            buf_pages.add(pno + 1)              # 1-based pdf page
            if sum(len(x) for x in buf) >= TARGET:
                flush()
    flush()
    return chunks

if __name__ == "__main__":
    pdf = pdfplumber.open(PDF)
    # SAMPLE: first content pages of chapter 1 (pdf indices 10-17)
    sample_pages = range(10, 18)
    chunks = chunk_pages(pdf, sample_pages, 1, "مولکول‌ها در خدمت تندرستی")
    pdf.close()
    with open("chunks_sample.jsonl", "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(f"wrote {len(chunks)} chunks -> chunks_sample.jsonl")
