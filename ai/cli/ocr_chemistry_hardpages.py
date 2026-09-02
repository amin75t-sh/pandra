#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Targeted vision-OCR fix for شیمی pages the geometry pipeline (run_pipeline.py)
flagged as `needs_vision` (table_or_broken_formula / broken_notation /
many_figures / ...). These are pages with Lewis-structure diagrams, molecule
tables and dense formula layouts that pdfplumber's word-order extraction
scrambles into meaningless character soup — confirmed by hand on
شیمی۱۰ ص۵۱ (an O2/H2O Lewis-structure table came out as vertical letter
fragments) and شیمی۱۲ ص۲۶ (an HF/HCl ionization figure came out as
"+ H Cl − Cl + H −").

The other ~65% of each book extracts fine via the geometry pipeline and is
left untouched -- only the flagged pages are replaced.

Pipeline per book:
  read extraction_report.json's hard_pages -> render each flagged pdf_page
  (pypdfium2) -> vision-LLM OCR (LaTeX for formulas, prose for diagrams) ->
  chunk -> splice into output/books/<book_id>/chunks_clean.jsonl, replacing
  every existing chunk whose page_start is a flagged page.

Design notes (mirrors ai/cli/ocr_math_supplement.py):
  * OCR is cached per page in output/books/<book_id>/hardpage_ocr.jsonl so
    re-runs resume and never re-pay for a page already read.
  * New chunk ids use a `-hp-` marker (distinct from the geometry pipeline's
    md5-hash ids) so they can never collide, and so a re-run can find and
    replace its own prior output.
  * Splicing removes stale chunks from chunks_clean.jsonl, but their vectors
    stay in Chroma until pruned -- run prune_orphans() (or the equivalent
    one-off script) after re-embedding, same as the adabiat_11/12 cleanup.

Usage:
  python3 -m ai.cli.ocr_chemistry_hardpages --book shimi_10
  python3 -m ai.cli.ocr_chemistry_hardpages --book shimi_10 --pages 51 26
"""
import argparse, base64, io, json, os, re, sys, time, urllib.request, urllib.error
import pypdfium2 as pdfium

from ai.config import OUTPUT_DIR, get_book_meta, book_pdf_path
from ai.rag.clients import CHAT_URL, CHAT_API_KEY

OCR_MODEL = os.environ.get("OCR_MODEL", "ag/gemini-3-flash")
BOOKS_OUT = os.path.join(OUTPUT_DIR, "books")
TARGET_MIN, TARGET_MAX = 400, 1100
RECORD_TYPE = "chemistry_hardpage_ocr"

OCR_PROMPT = (
    "این صفحهٔ کتاب شیمی دبیرستان است. یک الگوریتم استخراج متن این صفحه را قبلاً پردازش "
    "کرده و به‌دلیل جدول یا شکل پیچیده (ساختار لوویس، مدل مولکول، جدول ترکیب‌ها) نتیجه "
    "به‌هم‌ریخته بوده؛ حالا تو باید کل صفحه را از روی تصویر درست بازخوانی کنی.\n"
    "فرمول‌ها: هر فرمول یا معادلهٔ شیمیایی/ریاضی را به LaTeX تبدیل کن — داخل جمله بین یک "
    "دلار ($H_2O$, $CO_2$)، معادلهٔ مستقل بین دو دلار در خط جدا ($$...$$). ضرایب و اندیس‌ها "
    "را با _ و ^ درست بنویس (مثل $2H_2 + O_2 \\rightarrow 2H_2O$). متن فارسیِ داخل فرمول را "
    "در \\text{} بگذار.\n"
    "شکل و نمودار: اگر صفحه شکل، ساختار لوویس، مدل فضایی مولکول یا نمودار دارد، خودِ شکل را "
    "ترسیم نکن — با جمله توضیح بده چه چیزی نشان می‌دهد (مثلاً «ساختار لوویس مولکول آب: اتم "
    "اکسیژن با دو جفت‌الکترون ناپیوندی و دو پیوند اشتراکی به دو اتم هیدروژن متصل است»).\n"
    "جدول: هر ردیف جدول را در یک خط جدا و با «|» بین ستون‌ها بنویس، خط اول عنوان ستون‌ها.\n"
    "ساختار: عنوان، جعبه‌های «مثال»، «فعالیت»، «آزمایش کنید»، «نکته» را جدا نگه دار؛ هر جعبه "
    "را با «***» از بعدی جدا کن.\n"
    "نادیده بگیر: شمارهٔ صفحه، لوگو، واترمارک.\n"
    "بسیار مهم: هیچ توضیح، یادداشت، تحلیلِ فرایند، یا واژهٔ انگلیسی (جز خودِ LaTeX) ننویس؛ فقط "
    "متنِ نهاییِ فارسیِ صفحه."
)


# ---- vision OCR (SSE, resilient) -------------------------------------------
def _ocr_image_png(b64: str, max_tokens=3500, timeout=180, attempts=4) -> str:
    payload = {"model": OCR_MODEL, "stream": True, "max_tokens": max_tokens,
               "temperature": 0.0, "reasoning_effort": "none",
               "messages": [{"role": "user", "content": [
                   {"type": "text", "text": OCR_PROMPT},
                   {"type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]}
    hdrs = {"Content-Type": "application/json"}
    if CHAT_API_KEY:
        hdrs["Authorization"] = f"Bearer {CHAT_API_KEY}"
    body = json.dumps(payload).encode()
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(CHAT_URL, data=body, headers=hdrs, method="POST")
            out = []
            with urllib.request.urlopen(req, timeout=timeout) as r:
                for line in r:
                    line = line.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    d = line[5:].strip()
                    if d == "[DONE]":
                        break
                    try:
                        ch = json.loads(d)
                    except json.JSONDecodeError:
                        continue
                    delta = (ch.get("choices") or [{}])[0].get("delta", {}).get("content")
                    if delta:
                        out.append(delta)
            txt = "".join(out).strip()
            if txt:
                return txt
            raise RuntimeError("empty OCR result")
        except (urllib.error.HTTPError, urllib.error.URLError, RuntimeError, TimeoutError) as e:
            if attempt >= attempts:
                raise
            time.sleep(0.8 * 2 ** (attempt - 1))
    return ""


def _render_jpeg_b64(page, scale=2.0, quality=80) -> str:
    pil = page.render(scale=scale).to_pil().convert("RGB")
    buf = io.BytesIO(); pil.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode()


def _chapter_for_printed(printed_page, chapters):
    hit = None
    for c in chapters:
        if c["page_start"] <= printed_page <= c["page_end"]:
            hit = c; break
    if hit is None:
        for c in chapters:
            if printed_page >= c["page_start"]:
                hit = c
    return (hit["chapter"], hit["title"]) if hit else ("", "")


# ---- chunking (same shape as ocr_math_supplement.py) ------------------------
_WS = re.compile(r"[ \t]+")
MIN_CHUNK_CHARS = 40
AD_MARKERS = ("مافیا کتاب", "پوستر تبلیغاتی", "دانشچی", "ویپ‌کتاب")

def _norm(t: str) -> str:
    t = t.replace("ي", "ی").replace("ك", "ک").replace("ـ", "")
    t = re.sub(r"\n{3,}", "\n\n", t)
    return _WS.sub(" ", t).strip()

def _is_ad(text: str) -> bool:
    return any(m in text for m in AD_MARKERS)

def _split_units(page_text: str):
    blocks = re.split(r"\n\s*(?:\*\*\*|---|___)\s*\n", page_text)
    return [b.strip() for b in blocks if b.strip()]

def _pack(units):
    out, buf = [], ""
    for u in units:
        if len(u) >= TARGET_MIN:
            if buf:
                out.append(buf); buf = ""
            out.append(u)
        else:
            buf = (buf + "\n\n" + u).strip() if buf else u
            if len(buf) >= TARGET_MAX:
                out.append(buf); buf = ""
    if buf:
        out.append(buf)
    return out


def _record(bm, chapter, title, page_start, seq, text):
    cid = f"{bm['chunk_id_prefix']}-hp-p{page_start}-{seq}"
    return {
        "id": cid, "book_id": bm["book_id"], "book": bm["book"],
        "grade": bm["grade"], "subject": bm["subject"],
        "chapter": chapter, "chapter_title": title,
        "section_title": title, "page_start": page_start, "page_end": page_start,
        "type": RECORD_TYPE, "normalized_text": _norm(text),
        "math_text": None, "equation_text": None,
        "extraction_method": f"ocr_hardpage:{OCR_MODEL}", "extraction_confidence": 0.9,
        "needs_vision": False, "source_file": bm["source_file"],
        "source_kind": bm.get("source_kind", "official_textbook"),
        "authority_rank": bm.get("authority_rank", 100),
        "canonical_book_id": bm.get("canonical_book_id", bm["book_id"]),
        "is_official": bm.get("is_official", True),
    }


# ---- driver ----------------------------------------------------------------
def _load_cache(path):
    cache = {}
    if os.path.exists(path):
        for l in open(path, encoding="utf-8"):
            r = json.loads(l); cache[r["pdf_page"]] = r["text"]
    return cache


def _hard_pages(book_id):
    report_path = os.path.join(BOOKS_OUT, book_id, "extraction_report.json")
    d = json.load(open(report_path, encoding="utf-8"))
    return sorted(h["page"] for h in d["hard_pages"])


def run(book_id, pages=None):
    bm = get_book_meta(book_id=book_id)
    pdf_path = book_pdf_path(bm)
    out_dir = os.path.join(BOOKS_OUT, book_id)
    ocr_path = os.path.join(out_dir, "hardpage_ocr.jsonl")
    chunks_path = os.path.join(out_dir, "chunks_clean.jsonl")
    offset = bm.get("printed_offset") or 0
    chapters = bm.get("chapters") or []

    pages = pages or _hard_pages(book_id)
    cache = _load_cache(ocr_path)
    doc = pdfium.PdfDocument(pdf_path)
    print(f"[{book_id}] {len(pages)} flagged pages ({len(cache)} cached), model={OCR_MODEL}")

    new_records = []
    with open(ocr_path, "a", encoding="utf-8") as ocr_f:
        for pg1 in pages:
            printed = pg1 - offset
            if pg1 in cache:
                text = cache[pg1]
            else:
                b64 = _render_jpeg_b64(doc[pg1 - 1])
                try:
                    text = _ocr_image_png(b64)
                except Exception as e:
                    print(f"  page {pg1}: OCR FAILED ({type(e).__name__}) — skipped")
                    continue
                ocr_f.write(json.dumps({"pdf_page": pg1, "printed": printed,
                                        "text": text}, ensure_ascii=False) + "\n")
                ocr_f.flush()
            chapter, title = _chapter_for_printed(printed, chapters)
            units = [u for u in _pack(_split_units(text))
                     if len(u.strip()) >= MIN_CHUNK_CHARS and not _is_ad(u)]
            for seq, u in enumerate(units):
                new_records.append(_record(bm, chapter, title, pg1, seq, u))
            print(f"  page {pg1}: {len(units)} chunks")

    # splice: drop every existing chunk on a flagged page, then append the new ones
    flagged = set(pages)
    existing = [json.loads(l) for l in open(chunks_path, encoding="utf-8")] \
        if os.path.exists(chunks_path) else []
    kept = [r for r in existing if r.get("page_start") not in flagged]
    dropped = len(existing) - len(kept)
    combined = sorted(kept + new_records, key=lambda r: (r["page_start"], r["id"]))
    with open(chunks_path, "w", encoding="utf-8") as f:
        for r in combined:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"[{book_id}] dropped {dropped} stale chunks, added {len(new_records)} OCR chunks "
          f"-> {len(combined)} total in {chunks_path}")
    return new_records


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--pages", nargs="*", type=int)
    a = ap.parse_args()
    run(a.book, a.pages)
