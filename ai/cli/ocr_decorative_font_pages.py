#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Targeted vision-OCR fix for pages the geometry pipeline (run_pipeline.py)
garbles because the page uses a decorative font -- Quranic calligraphy or a
poem set in a stylized typeface. pdfplumber's ToUnicode mapping breaks down
on these glyphs: some map to nothing (literal "�" replacement chars),
others map to visually-unrelated Unicode points, producing character soup
like "رون‌ها ن ک � �ر من ی ا‌ن ا‌ ت‌" instead of the actual verse/poem line.
Same root cause as the poem-font quirk already known from فارسی literature
books (see project memory) -- now also hit in دین‌وزندگی/هنر/هویت‌اجتماعی
wherever they quote a Quranic verse or a poem.

These pages are NOT reliably caught by extraction_report.json's hard_pages
(that heuristic targets table/formula breakage, not decorative-font glyph
loss) -- callers must supply --pages explicitly (found by scanning for
literal "�" in the geometry-extracted text; see the driver script used
to generate the page lists this was run with).

Pipeline per book: render each flagged pdf_page (pypdfium2) -> vision-LLM
OCR (verbatim transcription, verse/poem line breaks preserved) -> chunk ->
splice into output/books/<book_id>/chunks_clean.jsonl, replacing every
existing chunk whose page_start is a flagged page. Mirrors
ai/cli/ocr_chemistry_hardpages.py structurally; OCR_PROMPT is the only real
difference (verbatim transcription of verse/poem text, not
formula-to-LaTeX + diagram-to-prose).

Usage:
  python3 -m ai.cli.ocr_decorative_font_pages --book religion_11 --pages 10 13 18 20 30
"""
import argparse, base64, io, json, os, re, time, urllib.request, urllib.error
import pypdfium2 as pdfium

from ai.config import OUTPUT_DIR, get_book_meta, book_pdf_path
from ai.rag.clients import CHAT_URL, CHAT_API_KEY

OCR_MODEL = os.environ.get("OCR_MODEL", "ag/gemini-3-flash")
BOOKS_OUT = os.path.join(OUTPUT_DIR, "books")
TARGET_MIN, TARGET_MAX = 300, 1100
RECORD_TYPE = "decorative_font_hardpage_ocr"

OCR_PROMPT = (
    "این صفحهٔ کتاب درسی دبیرستان است. یک الگوریتم استخراج متن این صفحه را قبلاً پردازش "
    "کرده و چون بخشی از صفحه با فونت تزئینی (آیهٔ قرآن یا شعر) چاپ شده، آن بخش به‌هم‌ریخته "
    "و ناخوانا استخراج شده؛ حالا تو باید کل صفحه را از روی تصویر عیناً بازخوانی کنی.\n"
    "متن را کلمه‌به‌کلمه، دقیقاً همان‌طور که نوشته شده، تایپ کن — هیچ کلمه‌ای عوض، خلاصه یا "
    "اضافه نکن. آیهٔ قرآن را با رسم‌الخط عربی صحیح (اعراب‌گذاری اگر روی صفحه هست) بنویس و اگر "
    "ترجمه یا شأن نزول زیرش آمده، آن را هم عیناً بیاور. شعر را با همان شکست خط اصلی (هر مصرع "
    "در یک خط) بنویس.\n"
    "منبع آیه (مثل «بقره/۱۵۳») یا نام شاعر را اگر زیر متن آمده، عیناً حفظ کن.\n"
    "ساختار: عنوان درس، جعبه‌های «بیندیشیم»، «فعالیت»، «کاوش» را جدا نگه دار؛ هر جعبه را با "
    "«***» از بعدی جدا کن.\n"
    "نادیده بگیر: شمارهٔ صفحه، لوگو، واترمارک.\n"
    "بسیار مهم: هیچ توضیح، یادداشت یا تحلیلی از خودت اضافه نکن؛ فقط متنِ عینیِ صفحه."
)


# ---- vision OCR (SSE, resilient) -------------------------------------------
def _ocr_image_png(b64: str, max_tokens=3000, timeout=180, attempts=4) -> str:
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


# ---- chunking ---------------------------------------------------------------
_WS = re.compile(r"[ \t]+")
MIN_CHUNK_CHARS = 20  # verse/poem lines are legitimately short; don't drop them

def _norm(t: str) -> str:
    t = t.replace("ي", "ی").replace("ك", "ک")
    t = re.sub(r"\n{3,}", "\n\n", t)
    return _WS.sub(" ", t).strip()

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
    cid = f"{bm['chunk_id_prefix']}-df-p{page_start}-{seq}"
    return {
        "id": cid, "book_id": bm["book_id"], "book": bm["book"],
        "grade": bm["grade"], "subject": bm["subject"],
        "chapter": chapter, "chapter_title": title,
        "section_title": title, "page_start": page_start, "page_end": page_start,
        "type": RECORD_TYPE, "normalized_text": _norm(text),
        "math_text": None, "equation_text": None,
        "extraction_method": f"ocr_decorative_font:{OCR_MODEL}", "extraction_confidence": 0.9,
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


def run(book_id, pages):
    bm = get_book_meta(book_id=book_id)
    pdf_path = book_pdf_path(bm)
    out_dir = os.path.join(BOOKS_OUT, book_id)
    os.makedirs(out_dir, exist_ok=True)
    ocr_path = os.path.join(out_dir, "decorative_font_ocr.jsonl")
    chunks_path = os.path.join(out_dir, "chunks_clean.jsonl")
    offset = bm.get("printed_offset") or 0
    chapters = bm.get("chapters") or []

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
            units = [u for u in _pack(_split_units(text)) if len(u.strip()) >= MIN_CHUNK_CHARS]
            for seq, u in enumerate(units):
                new_records.append(_record(bm, chapter, title, pg1, seq, u))
            print(f"  page {pg1}: {len(units)} chunks")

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
    ap.add_argument("--pages", nargs="+", type=int, required=True)
    a = ap.parse_args()
    run(a.book, a.pages)
