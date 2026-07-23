# Strategy — ingesting ادبیات (Persian literature) into the tutor

Status: DECIDED 2026-07-23. Created 2026-07-23.

## Decisions (locked)
- **OCR**: vision-LLM, page-by-page (best quality for Persian poetry + watermark).
- **Subject label**: «فارسی» (general Persian textbook, not علوم و فنون).
  → subject_en `farsi`, collection `farsi_books`.
- **Chapters**: OCR the فهرست (TOC) pages and transcribe into metadata.
- **Provenance**: IDENTIFIED as a گاج «فرمول بیست» **supplementary/کمک‌درسی** guide
  (author محمدرضا ملک‌محمدی), NOT the official textbook. Carries an `@MafiaKetab`
  piracy watermark + گاج copyright notice. Reproduces the official فارسی text
  verbatim + adds قلمرو analysis/workshops/tests; organized as 18 دروس.
  → metadata: `source_kind: "supplementary"`, `is_official: False`,
  `authority_rank: 40`, `publisher: "گاج (فرمول بیست)"`. User confirmed: ingest
  as supplementary.
- `adabiat_11.pdf` = فارسی ۲ (grade 11). `adabiat_12.pdf` = فارسی ۳ (grade 12).
- Open sub-question: which vision model? Must confirm the local gateway
  (`localhost:20128`) serves a vision-capable model; if not, use Claude API OCR.
  (For the فهرست only, a handful of pages can be transcribed directly.)

## The books
- `ai/books/adabiat/adabiat_11.pdf` — 279 pages, **395 MB**
- `ai/books/adabiat/adabiat_12.pdf` — 289 pages, **204 MB**

## Blocker #1 — these are scanned image PDFs (NO text layer)
Verified with pdfplumber: every sampled page has `images=1` and ~0 real
characters. adabiat_11 carries a reversed piracy watermark (`bateKaifaM@`) as
its only "text"; adabiat_12 has literally 0 chars/page.

**Consequence:** the current pipeline (`run_pipeline.py` → `extract_words_with_bboxes`)
reads the text layer and will emit **0 chunks** — the exact "no extractable text
layer … needs OCR" warning path already coded in `run_book()`.

→ **OCR is mandatory before any RAG step.** This is the single biggest difference
from شیمی/ریاضی, whose PDFs had clean text layers.

## Blocker #2 — literature is a different content domain than chem/math
The extraction pipeline is tuned for prose + formulas. Literature needs its own
handling:
- **No formulas/equations** → skip `equations.py` + `math_layout.py` entirely.
- **Poetry (شعر)**: verses sit in two columns (مصراع اول | مصراع دوم). Generic RTL
  column-detection interleaves them wrongly. A بیت/stanza is an *atomic* unit —
  never split a verse across chunks (destroys meaning + rhyme).
- **Literature block types** differ from chemistry callouts: شعر، نثر، معنی واژه،
  آرایه‌های ادبی، قلمرو زبانی/ادبی/فکری، خودارزیابی، کارگاه متن‌پژوهی، تاریخ ادبیات.
- **Attribution matters**: poet/author + work name should ride in chunk metadata.

## Blocker #3 — subject not registered
`ai/config/subjects.py` SUBJECTS has شیمی/فیزیک/ریاضی/عربی/زیست‌شناسی — **no
literature entry**. Must add one (label decision below) → collection
`literature_books`.

## Blocker #4 — chapters can't be filled without reading the TOC
Repo rule (books.py docstring): *never invent chapters/pages.* Literature
"chapters" = فصل/ستایش → درس (lesson). The printed فهرست is itself an image, so
chapter titles + page ranges must come from OCR of the TOC pages (or you supply
them). Until then `chapters: []`, same as the not-yet-verified chem books.

## Proposed metadata shape (BOOKS_META entries)
```python
{
  "book_id": "adabiat_11", "book": "فارسی ۲"/"علوم و فنون ۲",  # depends on which series
  "grade": "11", "grade_label": "یازدهم",
  "subject": "<decided label>",
  "source_file": "adabiat_11.pdf",
  "pdf_filename": "adabiat/adabiat_11.pdf",   # subdir pattern, like math/
  "chunk_id_prefix": "ad11",
  "printed_offset": None,                      # set once verified from footers
  "chapters": [                                # filled from OCR'd TOC; درس-keyed
     {"chapter": "1", "title": "<درس عنوان>", "page_start": N, "page_end": M}, ...
  ],
}
```
(adabiat_12 analogous: prefix `ad12`, grade 12.)

## Progress
- [x] Identify books (فارسی ۲/۳, گاج supplementary, scanned/no text layer).
- [x] Register subject فارسی → `farsi_books` (`ai/config/subjects.py`).
- [x] Add BOOKS_META entries (adabiat_11/12) as supplementary, with chapters
      transcribed from the فهرست + verified printed_offset (`ai/config/books.py`).
- [x] OCR route: gateway `ag/gemini-3-flash` (vision) — excellent Persian OCR
      (poetry + قلمرو preserved, watermark ignored). Key was 403 on ag/* briefly
      but works; deepseek is text-only. Tool: `ai/cli/ocr_literature.py`
      (render→OCR→literature chunk, per-page OCR cache = resumable).
- [x] Literature-aware chunking: بیت + قلمرو block = 1 atomic chunk (split on the
      `***` rules gemini emits); prose packed to ~1100 chars. type="literature".
- [x] Validated end-to-end on درس اول (pages 8–11 → 13 chunks): embed → farsi_books
      (13 vectors) → grounded cited answer to a قلمرو ادبی question. Normalizer
      فارسی hint added; answer persona already subject-aware.
- [ ] Full OCR run: all 279+289 pages (background, resumable) → embed → load.

## Phased plan
1. **Decide** subject label + which book series (see Decisions).
2. **OCR** both PDFs → per-page Persian text. Validate quality on ~5 pages
   (poetry + prose) before committing to the full 568 pages.
3. **Transcribe TOC** → chapter list (chapter/title/page_start/page_end) +
   verify `printed_offset` from a footer page.
4. **Register**: add SUBJECTS entry (`literature_books`) + 2 BOOKS_META entries.
5. **Literature extraction path**: `is_literature` branch — poem-aware chunking,
   literature block classifier, no equation/math machinery. Feed OCR text
   (not pdfplumber words) into `create_educational_chunks`.
6. **Ingest**: embed (existing resilient path) → load into `literature_books`.
7. **Tune retrieval**: add `_SUBJECT_HINTS[<label>]` in query_normalizer;
   answer persona is already subject-aware. Restart backend, test end-to-end.

## Open decisions (need user)
- **OCR engine**: (a) Tesseract w/ Persian `fas` traineddata — free, local, weaker
  on poetry/watermark; (b) vision-LLM OCR page-by-page — best quality, ~568 calls,
  cost/time; (c) you provide a text/EPUB version. → drives quality + effort.
- **Subject label**: «فارسی» vs «ادبیات» vs «علوم و فنون ادبی» — must match what
  the book actually is (confirm from cover). Affects subject token + UI.
- **Chapters source**: OCR the فهرست automatically, or you paste the TOC?
- **Watermark**: adabiat_11's `bateKaifaM@` overlay may sit over content — check
  it doesn't obscure text during OCR.
```
