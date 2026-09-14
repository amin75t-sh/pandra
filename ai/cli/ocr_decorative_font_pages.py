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
from ai.ingest.chunking import _chapter_for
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
class OcrIncomplete(RuntimeError):
    """The model stopped for a reason other than finishing the page -- most often
    the provider's recitation filter (finish_reason "content_filter"), which cuts
    verbatim transcription of published text mid-page. Partial text must never be
    spliced in place of a page's existing chunks."""


def _parse_sse(lines):
    """Collect streamed delta content and the final finish_reason."""
    out, finish = [], None
    for line in lines:
        if isinstance(line, bytes):
            line = line.decode("utf-8", "replace")
        line = line.strip()
        if not line.startswith("data:"):
            continue
        d = line[5:].strip()
        if d == "[DONE]":
            break
        try:
            ch = json.loads(d)
        except json.JSONDecodeError:
            continue
        c0 = (ch.get("choices") or [{}])[0]
        delta = (c0.get("delta") or {}).get("content")
        if delta:
            out.append(delta)
        finish = c0.get("finish_reason") or finish
    return "".join(out), finish


def _ocr_image_png(b64: str, max_tokens=3000, timeout=180, attempts=4, prompt=None) -> str:
    payload = {"model": OCR_MODEL, "stream": True, "max_tokens": max_tokens,
               "temperature": 0.0, "reasoning_effort": "none",
               "messages": [{"role": "user", "content": [
                   {"type": "text", "text": prompt or OCR_PROMPT},
                   {"type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]}
    hdrs = {"Content-Type": "application/json"}
    if CHAT_API_KEY:
        hdrs["Authorization"] = f"Bearer {CHAT_API_KEY}"
    body = json.dumps(payload).encode()
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(CHAT_URL, data=body, headers=hdrs, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                txt, finish = _parse_sse(r)
            txt = txt.strip()
            if finish not in (None, "stop"):
                raise OcrIncomplete(f"finish_reason={finish} after {len(txt)} chars")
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


def _chapter_for_page(bm, pdf_page):
    """Same mapping as ingestion and restamp_chapters.py: an unverified
    printed_offset yields "unknown" rather than a guessed chapter."""
    return _chapter_for(pdf_page, bm.get("printed_offset"), bm.get("chapters") or [])


# ---- recitation-safe strips + verification -------------------------------------
STRIP_PROMPT = (
    "این تصویر نواری از یک صفحهٔ کتاب درسی است. متن داخل تصویر را کلمه‌به‌کلمه و کامل تایپ کن. "
    "هیچ چیزی اضافه، خلاصه یا توضیح نده. شمارهٔ صفحه، لوگو و واترمارک را ننویس. "
    "اگر این نوار هیچ متنی ندارد، فقط بنویس: ---"
)

# What the model writes about a textless photo strip instead of nothing, e.g.
# «تصویر متن ندارد. فقط گیره کاغذ و لبه کاغذ خالی دارد.» -- anchored at line start
# and requiring a negation, so captions («تصویر ۳ــ چرخهٔ آب») survive.
_COMMENTARY = re.compile(
    r"^\s*(?:این\s+)?(?:تصویر|عکس|نوار)(?:\s|[.،:])[^\n]*?"
    r"(?:متنی?\s*(?:خوانا\s*)?(?:ندارد|وجود\s*ندارد)|خالی)")


def _clean_strip_text(text):
    """Drop the model's commentary about textless strips and empty-strip markers."""
    kept = [line for line in text.split("\n")
            if not _COMMENTARY.search(line) and line.strip() != "---"]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
STRIPS = 4                    # 2-3 strips still tripped the recitation filter on test pages
# calibrated 2026-09-13 on 3 eye-verified pages (recall 0.96-1.0, ratio 1.00-1.27) vs a
# recitation-truncated page (0.06 / 0.31) and a fabricated page (0.11 / 1.02)
MIN_WORD_RECALL = 0.90
MIN_LETTER_RATIO, MAX_LETTER_RATIO = 0.85, 2.0
MIN_CLEAN_WORDS = 10


def _ink_rows(pil, dark=140, min_fraction=0.004):
    """True for pixel rows that contain text/ink (dark pixels above a floor)."""
    gray = pil.convert("L")
    w, h = gray.size
    px = gray.load()
    need = max(1, int(w * min_fraction))
    rows = []
    for y in range(h):
        n = 0
        for x in range(0, w, 2):
            if px[x, y] < dark:
                n += 2
                if n >= need:
                    break
        rows.append(n >= need)
    return rows


def _find_cuts(ink, strips):
    """Pick strips-1 cut rows, each in the middle of the blank run nearest its
    evenly-spaced target, so no text line is ever sliced in half."""
    h = len(ink)
    runs, start = [], None
    for y, has_ink in enumerate(ink + [True]):
        if not has_ink and start is None:
            start = y
        elif has_ink and start is not None:
            runs.append((start, y - 1)); start = None
    mids = [(a + b) // 2 for a, b in runs if a > 0 and b < h - 1]
    cuts = []
    for i in range(1, strips):
        target = h * i // strips
        if mids:
            best = min(mids, key=lambda m: abs(m - target))
            if best not in cuts:
                cuts.append(best)
    return sorted(cuts)


def _ocr_page_strips(page, strips=STRIPS, prompt=None):
    pil = page.render(scale=2.0).to_pil().convert("RGB")
    w, h = pil.size
    cuts = _find_cuts(_ink_rows(pil), strips)
    bounds = [0] + cuts + [h]
    parts = []
    for top, bot in zip(bounds, bounds[1:]):
        if bot - top < 20:
            continue
        buf = io.BytesIO()
        pil.crop((0, top, w, bot)).save(buf, format="JPEG", quality=80)
        parts.append(_ocr_image_png(base64.b64encode(buf.getvalue()).decode(), prompt=prompt or STRIP_PROMPT))
    return "\n\n".join(p for p in parts if p.strip())


# U+06xx also holds both digit sets and Arabic punctuation; the text layer and the
# OCR disagree on which digits they use (٠ vs ۰), so neither may count as a letter
_NON_LETTER = "\u0660-\u0669\u06F0-\u06F9\u060C\u061B\u061F\u066A-\u066D\u06D4"
_WORD = re.compile(r"(?:(?![" + _NON_LETTER + r"])[\u0600-\u06FF]){3,}")


def _letters(t):
    return re.sub(r"[^\u0600-\u06FF]|[" + _NON_LETTER + r"]", "", t.replace("ي", "ی").replace("ك", "ک"))


_HARAKAT = re.compile("[\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")   # diacritics + tatweel


def _norm_letters(t):
    """Letters only, as the comparison needs them: unify look-alike code points
    and drop harakat, which the text layer detaches from their letters."""
    t = (t.replace("ي", "ی").replace("ك", "ک").replace("ى", "ی").replace("ۀ", "ه")
          .replace("أ", "ا").replace("إ", "ا").replace("\u200c", ""))
    return _HARAKAT.sub("", t)


def _verify_ocr(reference, candidate):
    """Decide whether an OCR transcription may replace a page's damaged chunks.

    The damaged extraction is only trustworthy in parts: its clean words are
    real, but its letter-spaced boxes (the part being fixed) can also be in the
    wrong reading order -- rotated boxes, diagram labels, two columns. So:
      * word recall: clean words (3+ letters) of the reference must appear in the
        candidate. Catches a fabricated page and a truncated body.
      * letter ratio: letter COUNT is order-independent, so it stays valid for
        scrambled boxes. Catches truncation anywhere. Above 1 is normal (the OCR
        also reads diagram labels the text layer missed); far above means runaway
        duplication.
    Returns (ok, word_recall, letter_ratio)."""
    ref_words = _WORD.findall(_norm_letters(reference))
    if len(ref_words) < MIN_CLEAN_WORDS:
        return False, 0.0, 0.0
    cand = _norm_letters(candidate)
    cand_words = set(_WORD.findall(cand))
    cand_joined = _letters(cand)   # tolerate «می کند» vs «می‌کند»
    hits = sum(1 for w in ref_words if w in cand_words or w in cand_joined)
    word_recall = round(hits / len(ref_words), 3)
    ratio = round(len(_letters(cand)) / max(len(_letters(_norm_letters(reference))), 1), 3)
    ok = word_recall >= MIN_WORD_RECALL and MIN_LETTER_RATIO <= ratio <= MAX_LETTER_RATIO
    return ok, word_recall, ratio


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
def _splice(existing, new_records):
    """Replace a page's chunks only if that page produced new records."""
    replaced = {r["page_start"] for r in new_records}
    kept = [r for r in existing if r.get("page_start") not in replaced]
    return sorted(kept + new_records, key=lambda r: (r["page_start"], r["id"]))


def _load_cache(path):
    cache = {}
    if os.path.exists(path):
        for l in open(path, encoding="utf-8"):
            r = json.loads(l); cache[r["pdf_page"]] = r["text"]
    return cache


def run(book_id, pages, strips=False, strip_count=STRIPS, retry_cached=False):
    bm = get_book_meta(book_id=book_id)
    pdf_path = book_pdf_path(bm)
    out_dir = os.path.join(BOOKS_OUT, book_id)
    os.makedirs(out_dir, exist_ok=True)
    ocr_path = os.path.join(out_dir, "decorative_font_ocr.jsonl")
    chunks_path = os.path.join(out_dir, "chunks_clean.jsonl")
    offset = bm.get("printed_offset")

    cache = _load_cache(ocr_path)
    doc = pdfium.PdfDocument(pdf_path)
    print(f"[{book_id}] {len(pages)} flagged pages ({len(cache)} cached), model={OCR_MODEL}")

    existing = [json.loads(l) for l in open(chunks_path, encoding="utf-8")] \
        if os.path.exists(chunks_path) else []
    old_text = {}
    for r in existing:
        old_text.setdefault(r.get("page_start"), []).append(r.get("normalized_text") or r.get("text") or "")

    new_records, rejected = [], []
    with open(ocr_path, "a", encoding="utf-8") as ocr_f:
        for pg1 in pages:
            printed = pg1 - offset if offset is not None else None
            if pg1 in cache and not retry_cached:
                text = cache[pg1]
            else:
                try:
                    text = (_ocr_page_strips(doc[pg1 - 1], strip_count) if strips
                            else _ocr_image_png(_render_jpeg_b64(doc[pg1 - 1])))
                except Exception as e:
                    print(f"  page {pg1}: OCR FAILED ({type(e).__name__}: {e}) — old chunks kept")
                    rejected.append((pg1, type(e).__name__))
                    continue
                ocr_f.write(json.dumps({"pdf_page": pg1, "printed": printed,
                                        "text": text}, ensure_ascii=False) + "\n")
                ocr_f.flush()
            if strips:
                text = _clean_strip_text(text)
                ok, recall, ratio = _verify_ocr(" ".join(old_text.get(pg1, [])), text)
                if not ok:
                    print(f"  page {pg1}: REJECTED word_recall={recall} letter_ratio={ratio} — old chunks kept")
                    rejected.append((pg1, f"word_recall={recall} letter_ratio={ratio}"))
                    continue
                print(f"  page {pg1}: verified word_recall={recall} letter_ratio={ratio}")
            chapter, title = _chapter_for_page(bm, pg1)
            units = [u for u in _pack(_split_units(text)) if len(u.strip()) >= MIN_CHUNK_CHARS]
            for seq, u in enumerate(units):
                new_records.append(_record(bm, chapter, title, pg1, seq, u))
            print(f"  page {pg1}: {len(units)} chunks")

    combined = _splice(existing, new_records)
    dropped = len(existing) + len(new_records) - len(combined)
    with open(chunks_path, "w", encoding="utf-8") as f:
        for r in combined:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"[{book_id}] dropped {dropped} stale chunks, added {len(new_records)} OCR chunks "
          f"-> {len(combined)} total in {chunks_path}")
    if rejected:
        print(f"[{book_id}] {len(rejected)} page(s) NOT replaced: {rejected}")
    return new_records


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True)
    ap.add_argument("--pages", nargs="+", type=int, required=True)
    ap.add_argument("--strips", action="store_true",
                    help="OCR in whitespace-cut strips and verify against the damaged "
                         "text (use for pages that trip the recitation filter)")
    ap.add_argument("--strip-count", type=int, default=STRIPS,
                    help="more, shorter strips for pages that still trip the filter")
    ap.add_argument("--retry-cached", action="store_true",
                    help="re-OCR pages even if a cached transcription exists")
    a = ap.parse_args()
    run(a.book, a.pages, strips=a.strips, strip_count=a.strip_count, retry_cached=a.retry_cached)
