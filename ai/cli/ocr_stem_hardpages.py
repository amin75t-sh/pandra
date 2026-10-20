#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Targeted vision-OCR fix for STEM book pages the geometry pipeline
(run_pipeline.py) flagged as `needs_vision` (table_or_broken_formula /
broken_notation / many_figures / ...) -- generalized from
ai/cli/ocr_chemistry_hardpages.py (which did this for شیمی) to also cover
ریاضی، فیزیک، and زیست‌شناسی. Those three were embedded via the free
geometry pipeline like شیمی was, picked up the same hard_pages flags in
their own extraction_report.json, but never got the OCR pass -- found via a
full-corpus audit (see conversation / project_corpus_expansion memory):
157 pages in ریاضی, 116 in فیزیک, 36 in زیست‌شناسی, live and unfixed.
Confirmed on riazi_11 p132 (a limit-table page reduced to unreadable
reversed-glyph soup) and riazi_12 p78 (a derivative/secant-slope lesson
scrambled past recognition).

Only OCR_PROMPT differs meaningfully from ocr_chemistry_hardpages.py (it
was hardcoded to "این صفحهٔ کتاب شیمی..." there; this version fills in the
book's own subject so a ریاضی/فیزیک/زیست‌شناسی page gets accurately-framed
instructions, and drops the Lewis-structure-specific example). Everything
else (caching, chunk-splicing, id scheme) is identical on purpose --
proven correct on شیمی، keep it that way rather than re-deriving it.

Usage:
  python3 -m ai.cli.ocr_stem_hardpages --book riazi_11
  python3 -m ai.cli.ocr_stem_hardpages --book riazi_10 --pages 157   # extra page not in the report
"""
import argparse, base64, io, json, os, re
import pypdfium2 as pdfium

from ai.config import OUTPUT_DIR, get_book_meta, book_pdf_path
from ai.rag.clients import StreamIncomplete, ocr_image

# 3.8-flash, not 3-flash: on a فیزیک ۳ page 3-flash dropped the zeros of «۲۰ s»
# and «۴۰ m» and then "fixed" the arithmetic to match; 3.8-flash read every
# number right (with the digit rule below). ~4x slower per page.
OCR_MODEL = os.environ.get("OCR_MODEL", "arv/GPT-5.6-Sol")
FALLBACK_OCR_MODEL = os.environ.get("FALLBACK_OCR_MODEL", "arv/Gemini-3.1-Flash-Lite-Preview")
BOOKS_OUT = os.path.join(OUTPUT_DIR, "books")
TARGET_MIN, TARGET_MAX = 400, 1100
RECORD_TYPE = "stem_hardpage_ocr"

# Persian digits as these books print them: zero is a small circle, which
# models read as \circ or skip — «۲۰ s» became "2 s" and the arithmetic was then
# "fixed" to match. Shared by every STEM OCR prompt.
DIGIT_RULE = (
    "اعداد: کتاب با ارقام فارسی چاپ شده و رقم صفر (۰) به شکل یک دایرهٔ کوچک است؛ آن را همیشه "
    "رقم صفر بخوان، نه نماد \\circ یا درجه. همهٔ اعداد را با ارقام لاتین 0 تا 9 بنویس و هیچ "
    "رقمی را جا نینداز (۲۰ → 20، ۴۰ → 40، ۵۰ → 50). ممیز اعشاری «/» را با نقطه بنویس "
    "(۲/۵ → 2.5، ۲/۰ → 2.0).\n"
)

OCR_PROMPT_TMPL = (
    "این صفحهٔ کتاب {subject} دبیرستان است. یک الگوریتم استخراج متن این صفحه را قبلاً پردازش "
    "کرده و به‌دلیل جدول یا شکل پیچیده (فرمول، نمودار، جدول عددی) نتیجه به‌هم‌ریخته بوده؛ حالا "
    "تو باید کل صفحه را از روی تصویر درست بازخوانی کنی.\n"
    "فرمول‌ها: هر فرمول یا معادله را به LaTeX تبدیل کن — داخل جمله بین یک دلار "
    "($x^2+1$)، معادلهٔ مستقل بین دو دلار در خط جدا ($$...$$). کسر، توان، اندیس، حد، انتگرال و "
    "علامت‌های ریاضی را با نماد صحیح LaTeX بنویس (\\frac{{}}{{}}, \\lim, \\int, \\sqrt{{}}, ...). "
    "متن فارسیِ داخل فرمول را در \\text{{}} بگذار.\n"
    "شکل و نمودار: اگر صفحه شکل، نمودار یا مدار دارد، خودِ شکل را ترسیم نکن — با جمله توضیح بده "
    "چه چیزی نشان می‌دهد.\n"
    "جدول: هر ردیف جدول را در یک خط جدا و با «|» بین ستون‌ها بنویس، خط اول عنوان ستون‌ها.\n"
    "ساختار: عنوان، جعبه‌های «مثال»، «فعالیت»، «تمرین»، «نکته» را جدا نگه دار؛ هر جعبه را با "
    "«***» از بعدی جدا کن.\n"
    + DIGIT_RULE.replace("{", "{{").replace("}", "}}") +
    "نادیده بگیر: شمارهٔ صفحه، لوگو، واترمارک.\n"
    "بسیار مهم: هیچ توضیح، یادداشت، تحلیلِ فرایند، یا واژهٔ انگلیسی (جز خودِ LaTeX) ننویس؛ فقط "
    "متنِ نهاییِ فارسیِ صفحه."
)


# ---- vision OCR (clients.ocr_image: streamed, completion-checked, retried) --
def ocr_with_fallback(b64: str, prompt: str, model: str, max_tokens=3500,
                      timeout=180, attempts=4) -> str:
    """OCR with `model`; a page its recitation filter refuses goes to
    FALLBACK_OCR_MODEL. Every 3.8-flash variant refuses some textbook pages
    outright (`content_filter`, deterministic, so retrying is pointless) that
    3-flash transcribes; 3-flash's weaker digits beat losing the page."""
    try:
        return ocr_image(b64, prompt, model=model, max_tokens=max_tokens,
                         timeout=timeout, attempts=attempts)
    except StreamIncomplete as e:
        if "content_filter" not in str(e) or model == FALLBACK_OCR_MODEL:
            raise
        print(f"    content_filter on {model}; retrying with {FALLBACK_OCR_MODEL}")
        return ocr_image(b64, prompt, model=FALLBACK_OCR_MODEL, max_tokens=max_tokens,
                         timeout=timeout, attempts=attempts)


def _ocr_image_png(b64: str, prompt: str, max_tokens=3500, timeout=180, attempts=4) -> str:
    # OCR_MODEL is read per call: reocr_truncated.py repoints it at runtime.
    return ocr_with_fallback(b64, prompt, OCR_MODEL, max_tokens=max_tokens,
                             timeout=timeout, attempts=attempts)


def _render_jpeg_b64(page, scale=2.0, quality=80) -> str:
    pil = page.render(scale=scale).to_pil().convert("RGB")
    buf = io.BytesIO(); pil.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode()


def _jpeg_b64(pil, quality=80) -> str:
    buf = io.BytesIO(); pil.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode()


def ocr_page_or_halves(page, prompt: str, model: str, scale=2.0) -> str:
    """OCR a whole page; if every model's recitation filter refuses it, OCR
    its top and bottom halves (overlapping 4%) and join them. Shorter verbatim
    stretches get through where the whole page does not (فیزیک ۳ p44)."""
    pil = page.render(scale=scale).to_pil().convert("RGB")
    try:
        return ocr_with_fallback(_jpeg_b64(pil), prompt, model)
    except StreamIncomplete as e:
        if "content_filter" not in str(e):
            raise
    print("    content_filter on the whole page; OCR in two halves")
    w, h = pil.size
    part = prompt.replace("این صفحهٔ کتاب", "این بخشی از یک صفحهٔ کتاب", 1)
    halves = [pil.crop((0, 0, w, int(h * 0.52))), pil.crop((0, int(h * 0.48), w, h))]
    return "\n\n***\n\n".join(ocr_with_fallback(_jpeg_b64(x), part, model) for x in halves)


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


# ---- chunking (same shape as ocr_chemistry_hardpages.py) --------------------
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


# ---- driver ------------------------------------------------------------------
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


def run(book_id, pages=None, extra_pages=None):
    bm = get_book_meta(book_id=book_id)
    pdf_path = book_pdf_path(bm)
    out_dir = os.path.join(BOOKS_OUT, book_id)
    ocr_path = os.path.join(out_dir, "hardpage_ocr.jsonl")
    chunks_path = os.path.join(out_dir, "chunks_clean.jsonl")
    offset = bm.get("printed_offset") or 0
    chapters = bm.get("chapters") or []
    prompt = OCR_PROMPT_TMPL.format(subject=bm["subject"])

    pages = sorted(set((pages or _hard_pages(book_id)) + (extra_pages or [])))
    cache = _load_cache(ocr_path)
    doc = pdfium.PdfDocument(pdf_path)
    print(f"[{book_id}] {len(pages)} flagged pages ({len(cache)} cached), model={OCR_MODEL}")

    new_records, failed = [], set()
    with open(ocr_path, "a", encoding="utf-8") as ocr_f:
        for pg1 in pages:
            printed = pg1 - offset
            if pg1 in cache:
                text = cache[pg1]
            else:
                try:
                    text = ocr_page_or_halves(doc[pg1 - 1], prompt, OCR_MODEL)
                except Exception as e:
                    print(f"  page {pg1}: OCR FAILED ({type(e).__name__}) — old chunks kept")
                    failed.add(pg1)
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

    # A page whose OCR failed keeps its old chunks: dropping them with nothing
    # to replace them would erase the page from the corpus.
    flagged = set(pages) - failed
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
    ap.add_argument("--pages", nargs="*", type=int, help="override the report's hard_pages entirely")
    ap.add_argument("--extra-pages", nargs="*", type=int, help="add pages on top of hard_pages")
    a = ap.parse_args()
    run(a.book, a.pages, a.extra_pages)
