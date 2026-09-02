#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OCR-based ingest for scanned SUPPLEMENTARY (کمک‌درسی) ریاضی books, e.g. گاج
«فرمول بیست» — same shape as ai/cli/ocr_literature.py but for math content:
formulas need LaTeX (the answer prompt in ai/rag/retrieve.py already requires
LaTeX and the frontend renders it), and the natural atomic unit is a
تعریف/قضیه/نکته/مثال+حل/سؤال+پاسخ box, not a بیت+قلمرو block.

Pipeline per book:
  render page (pypdfium2) -> vision-LLM OCR -> LaTeX-tagged Persian markdown ->
  box-aware chunking -> records written to
  output/books/<book_id>/chunks_clean.jsonl (same schema the rest of the
  pipeline consumes, so prepare_embeddings + load_vectordb work unchanged).

Design notes:
  * OCR is cached per page in output/books/<book_id>/ocr_pages.jsonl so re-runs
    resume and never re-pay for a page already read.
  * The model is asked to separate each تعریف/قضیه/نکته/مثال+حل/سؤال+پاسخ box
    with a `***` rule -- the atomic chunking unit -- exactly like
    ocr_literature.py does for بیت+قلمرو blocks.
  * Page -> فصل (chapter) is resolved from the book's own چاپترز + printed_offset
    (a supplementary book has its OWN pagination, distinct from the official
    book it companions -- register with chapters=[] until OCR'd, then derive
    from its own فهرست, same as done for farsi_10).

Usage:
  python3 -m ai.cli.ocr_math_supplement --book riazi_12_komak all
  python3 -m ai.cli.ocr_math_supplement --book riazi_12_komak 8 9 10   # pdf pages (1-based)
"""
import base64, io, json, os, re, sys, time, urllib.request, urllib.error
import pypdfium2 as pdfium

from ai.config import OUTPUT_DIR, get_book_meta, book_pdf_path
from ai.rag.clients import CHAT_URL, CHAT_API_KEY

OCR_MODEL = os.environ.get("OCR_MODEL", "ag/gemini-3-flash")
BOOKS_OUT = os.path.join(OUTPUT_DIR, "books")
TARGET_MIN, TARGET_MAX = 400, 1100          # chars per packed prose chunk
RECORD_TYPE = "math_supplement"

OCR_PROMPT = (
    "این صفحهٔ اسکن‌شدهٔ یک کتاب کمک‌درسی ریاضی دبیرستان است. فقط و فقط متنِ فارسیِ "
    "داخل تصویر را دقیق و کامل بازخوانی (OCR) کن.\n"
    "فرمول‌ها: هر فرمول یا عبارت ریاضی را به LaTeX تبدیل کن — داخل جمله بین یک دلار "
    "($x^2+1$)، معادلهٔ مستقل بین دو دلار در خط جدا ($$...$$). متن فارسیِ داخل فرمول را "
    "در \\text{} بگذار.\n"
    "ساختار: عنوان فصل/درس، جعبه‌های «تعریف»، «قضیه»، «نکته»، «یادآوری»، «مثال» با «حل»‌اش، "
    "و «سؤال» با «پاسخ»‌اش را جدا نگه دار؛ هر جعبه (یک تعریف، یک قضیه، یک مثالِ کامل با حل، "
    "یا یک سؤالِ کامل با پاسخ) را با «***» از جعبهٔ بعدی جدا کن.\n"
    "نادیده بگیر: لوگو ناشر، واترمارک، شمارهٔ صفحه، تبلیغ.\n"
    "بسیار مهم: هیچ توضیح، یادداشت، تحلیلِ فرایند، یا واژهٔ انگلیسی (جز خودِ LaTeX) ننویس؛ "
    "فقط متنِ نهاییِ فارسیِ صفحه. اگر صفحه تقریباً خالی یا فقط تصویر/نمودار بدون متن قابل "
    "توجه است، فقط همان چند کلمه را بنویس."
)


# ---- vision OCR (SSE, resilient) -------------------------------------------
def _ocr_image_png(b64: str, max_tokens=3500, timeout=180, attempts=4) -> str:
    payload = {"model": OCR_MODEL, "stream": True, "max_tokens": max_tokens,
               "temperature": 0.0,
               # OCR_MODEL is a reasoning model; without this its English chain-of-
               # thought leaks into the OCR output ("Self-Correction…", "I'll…").
               "reasoning_effort": "none",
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
            code = getattr(e, "code", "")
            if attempt >= attempts:
                raise
            time.sleep(0.8 * 2 ** (attempt - 1))
    return ""


def _render_jpeg_b64(page, scale=2.0, quality=80) -> str:
    pil = page.render(scale=scale).to_pil().convert("RGB")
    buf = io.BytesIO(); pil.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode()


# ---- page -> فصل (chapter) resolution --------------------------------------
def _chapter_for_printed(printed_page, chapters):
    """Return (chapter, title) whose printed range covers printed_page, else last."""
    hit = None
    for c in chapters:
        if c["page_start"] <= printed_page <= c["page_end"]:
            hit = c
            break
    if hit is None:                              # before/after known ranges
        for c in chapters:
            if printed_page >= c["page_start"]:
                hit = c
    return (hit["chapter"], hit["title"]) if hit else ("", "")


# ---- math-box chunking -------------------------------------------------------
_WS = re.compile(r"[ \t]+")
MIN_CHUNK_CHARS = 40   # drop bare headers with nothing after them
AD_MARKERS = ("مافیا کتاب", "پوستر تبلیغاتی", "دانشچی", "wwwvipketab", "vip ketab",
              "ویپ‌کتاب", "وی‌آی‌پی‌کتاب")

def _norm(t: str) -> str:
    t = t.replace("ي", "ی").replace("ك", "ک").replace("ـ", "")
    t = re.sub(r"\n{3,}", "\n\n", t)
    return _WS.sub(" ", t).strip()


def _is_ad(text: str) -> bool:
    low = text.lower()
    return any(m.lower() in low for m in AD_MARKERS)


def _split_units(page_text: str):
    """Split OCR markdown into atomic units on the model's `***` box separators."""
    blocks = re.split(r"\n\s*(?:\*\*\*|---|___)\s*\n", page_text)
    return [b.strip() for b in blocks if b.strip()]


def _pack(units):
    """A تعریف/قضیه/مثال+حل box is atomic (emitted as-is) once it's long enough to
    be a real box, not a stray heading. Short fragments are packed together up to
    TARGET_MAX so we don't emit dozens of tiny chunks."""
    out, buf = [], ""
    def is_atomic(u):
        return len(u) >= TARGET_MIN
    for u in units:
        if is_atomic(u):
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
    cid = f"{bm['chunk_id_prefix']}-p{page_start}-{seq}"
    return {
        "id": cid, "book_id": bm["book_id"], "book": bm["book"],
        "grade": bm["grade"], "subject": bm["subject"],
        "chapter": chapter, "chapter_title": title,
        "section_title": title, "page_start": page_start, "page_end": page_start,
        "type": RECORD_TYPE, "normalized_text": _norm(text),
        "math_text": None, "equation_text": None,
        "extraction_method": f"ocr:{OCR_MODEL}", "extraction_confidence": 0.9,
        "needs_vision": False, "source_file": bm["source_file"],
        "source_kind": bm.get("source_kind", "supplementary"),
        "authority_rank": bm.get("authority_rank", 40),
        "canonical_book_id": bm.get("canonical_book_id", bm["book_id"]),
        "is_official": bm.get("is_official", False),
    }


# ---- driver ----------------------------------------------------------------
def _load_ocr_cache(path):
    cache = {}
    if os.path.exists(path):
        for l in open(path, encoding="utf-8"):
            r = json.loads(l); cache[r["pdf_page"]] = r["text"]
    return cache

def run(book_id, pdf_pages_1based=None):
    bm = get_book_meta(book_id=book_id)
    pdf_path = book_pdf_path(bm)
    out_dir = os.path.join(BOOKS_OUT, book_id); os.makedirs(out_dir, exist_ok=True)
    ocr_path = os.path.join(out_dir, "ocr_pages.jsonl")
    chunks_path = os.path.join(out_dir, "chunks_clean.jsonl")
    offset = bm.get("printed_offset") or 0
    chapters = bm.get("chapters") or []

    doc = pdfium.PdfDocument(pdf_path)
    n = len(doc)
    pages = pdf_pages_1based or list(range(1, n + 1))
    cache = _load_ocr_cache(ocr_path)
    print(f"[{book_id}] {pdf_path} — {n} pdf pages; OCR {len(pages)} pages "
          f"({len(cache)} cached), model={OCR_MODEL}")

    all_records = []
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
                all_records.append(_record(bm, chapter, title, printed, seq, u))
            print(f"  page {pg1} (printed {printed}) فصل={chapter or '-'}: "
                  f"{len(units)} chunks")

    # rewrite the per-book chunks file from ALL cached pages for determinism
    with open(chunks_path, "w", encoding="utf-8") as f:
        for r in all_records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"[{book_id}] wrote {len(all_records)} chunks -> {chunks_path}")
    return all_records


if __name__ == "__main__":
    args = sys.argv[1:]
    book_id = "riazi_12_komak"
    if "--book" in args:
        i = args.index("--book"); book_id = args[i + 1]; del args[i:i + 2]
    mode = args[0] if args else "all"
    pages = None if mode == "all" else [int(x) for x in args]
    run(book_id, pages)
