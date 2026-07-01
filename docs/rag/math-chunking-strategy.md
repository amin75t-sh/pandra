# Math Textbook Chunking Strategy

How the official high-school math textbooks (`riazi_10`, `riazi_11`, `riazi_12` —
`ریاضی ۱/۲/۳`) are turned into RAG chunks. Only the **original official** PDFs are
processed; supplementary / teacher-help (`*-komakdars.pdf`) and scanned/unofficial
books are excluded (they are simply not listed in `ai/config/books.py`).

The guiding principle is **educational chunking, not fixed-size chunking**: each chunk
is a self-contained pedagogical unit (a definition, a formula, a worked example, an
exercise …) rather than an arbitrary N-character window. This keeps formulas and
solutions intact and makes retrieved chunks directly citable.

Pipeline: `ai/cli/run_pipeline.py` → `ai/ingest/*` → `chunks_clean.jsonl` →
`ai/cli/prepare_embeddings.py` → `ai/cli/load_vectordb.py` → Chroma (`math_books`
collection) → retrieval in `backend/app/services/roadmap_rag_context_service.py`.

---

## 1. Chunk type taxonomy

Every chunk carries a `type`. The math taxonomy:

| type             | what it is                                    | Persian heading(s)                     |
| ---------------- | --------------------------------------------- | -------------------------------------- |
| `definition`     | a formal definition                           | `تعریف`                                |
| `rule`           | theorem / rule / property                     | `قضیه`, `قاعده`                        |
| `formula`        | a standalone formula / formula stack          | *(structural — formula-dense block)*   |
| `equation`       | reaction-style equation with a directional op | *(structural — `→`/`⇌`)*               |
| `worked_example` | a solved example WITH its full solution steps | `مثال`, `پاسخ` (in math books)         |
| `example`        | example (chemistry keeps this lighter type)   | `مثال` (non-math)                      |
| `exercise`       | a problem / drill                             | `تمرین`                                |
| `activity`       | class activity / exploration                  | `فعالیت`, `کار در کلاس`, `کاوش کنید`   |
| `callout`        | note / reminder aside                         | `نکته`, `یادآوری`                      |
| `table`          | tabular data                                  | *(structural)*                         |
| `diagram`        | figure / image region                         | *(structural / vision)*                |
| `main_text`      | ordinary prose                                | *(default)*                            |
| `sidebar`        | margin/secondary-column prose                 | *(structural — non-main column)*       |

Heading → type mapping lives in `CALLOUT_HEADINGS` (`ai/config/constants.py`);
structural typing (formula/equation/table/sidebar) is decided in
`ai/ingest/classify.py` + `ai/cli/run_pipeline.py`. All of these except `main_text`
are in `SMALL_TYPES` and are **atomic — never split**.

## 2. Chapter and lesson boundaries

- **Chapter** is derived from the PDF page via the verified `printed_offset` and the
  per-book `chapters` map in `ai/config/books.py` (`_chapter_for` in
  `ai/ingest/chunking.py`). Each math book has 7 chapters with page ranges. When the
  offset/chapters are unknown a chunk is honestly labelled `unknown` rather than guessed.
- **Lesson** is a finer boundary within a chapter. It is stored as the `lesson` field
  (currently derived from section headings; blank when not detected). Chunks are never
  merged across a chapter boundary.
- `chapter`, `chapter_title`, `section_title` are all stored per chunk.

## 3. Definitions

- A block starting with `تعریف` becomes a `definition` chunk (atomic).
- **Keep a definition together with an immediately-related formula** when they are
  tightly coupled (e.g. "تعریف مشتق" followed by its limit formula): they stay in one
  chunk so the formula is never retrieved without the words that define it.

## 4. Formulas (the priority)

Linear PDF extraction flattens 2-D math (fractions, exponents, limits) and the RTL
line order mangles it further. So for math books every formula is **reconstructed from
glyph geometry** into standard **LaTeX** (`ai/ingest/math_layout.py`):

- fractions → `\frac{num}{den}`
- powers / indices → `x^{2}`, `a_{n}`
- limits → `\lim_{x\to 5}`
- roots and operators → `\sqrt`, `\to`, `\times`, `\leq`, `\geq`, `\neq`, `\pi`,
  `\theta`, `\sum`, `\int`, `\infty`, `\in`, `\cup`, … (unicode → LaTeX map)

Rules:

- **Formulas are atomic** — never split mid-formula (`formula`/`equation` ∈ `SMALL_TYPES`).
- **Reconstruction runs on every math block**, not only "equation" blocks, so inline
  formulas inside Persian prose, inside worked examples and inside exercises are all
  captured.
- **Both representations are preserved**: the raw extracted line in `equation_text`,
  and the reconstructed LaTeX in `math_text`. `math_text` is also appended to the
  embedded `normalized_text` behind a `[ریاضی]` marker, so the formula is both a
  dedicated field AND searchable/readable in the chunk body.
- Multiple clean formulas in one block are joined with a Persian separator (`؛`),
  de-duplicated, in reading order.
- A reconstruction is only stored if it passes `is_clean_math` (rejects footer URLs,
  mashed multi-formula pileups, bare numbers). The gate is **relaxed for math** (longer
  strings and multi-term derivations are allowed) because real LaTeX is verbose.

## 5. Theorems / rules

- Blocks headed `قضیه` (theorem) or `قاعده` (rule) become `rule` chunks (atomic).
- A rule keeps its statement and its immediately-following formula together.

## 6. Worked examples

- Headed `مثال` / `پاسخ` in a math book → `worked_example` (atomic).
- **A worked example is kept whole with all of its solution steps** — never split the
  problem from its solution, and never split the solution mid-way. Formulas inside are
  reconstructed to LaTeX like any other formula.

## 7. Class activities

- `فعالیت`, `کار در کلاس`, `کاوش کنید` → `activity` (atomic). Kept whole so the task and
  its parts are retrieved together.

## 8. Exercises

- `تمرین` → `exercise` (atomic). **Each exercise is kept atomic** — an exercise (and,
  where numbered, each numbered item) is never split across chunks, and never split in
  the middle of a numbered item.

## 9. Tables

- Structurally-detected tabular blocks → `table` (atomic). Never split a table across
  chunks; the whole table stays in one chunk so rows/headers keep their meaning.

## 10. Diagrams / images

- Figure/image regions → `diagram`. Image-heavy content cannot be read from the text
  layer, so such pages are flagged `needs_vision: true` (see §13) for a later vision
  pass; the surrounding caption/prose is still chunked normally.

## 11. Multi-column pages

- Columns are detected (`detect_columns`) and ordered RTL (`order_blocks_rtl`) so the
  **main reading column (right) comes before the left/margin column**. Each column's
  blocks are chunked independently; `column_id` and `reading_order` are stored so the
  original layout can be reconstructed. Dense multi-column pages contribute a
  `dense_multicolumn` hard-page reason.

## 12. Persian RTL text & LTR math inside it

- Persian prose is normalised and de-mirrored to logical reading order
  (`ai/common/persian_text.py`).
- **Math runs left-to-right even inside an RTL line.** The geometry reconstruction
  orders glyphs by x-position (not by the RTL text stream), which is exactly what
  avoids the line-reversal that would otherwise scramble a formula. So a formula
  embedded in a Persian sentence is extracted correctly and rendered as LaTeX.

## 13. Page & chapter metadata

Every chunk stores: `id`, `book_id`, `book`, `grade`, `subject`, `chapter`,
`chapter_title`, `lesson`, `section_title`, `page_start`, `page_end`, `type`, `bbox`,
`column_id`, `reading_order`, `extraction_method`, `extraction_confidence`,
`needs_vision`, `hard_page_reason`, `source_file`, plus formula fields
(`equation_text`, `math_text`) and **source-authority** fields:

- `source_kind: "official_textbook"`
- `authority_rank: 100`
- `canonical_book_id` (= `book_id`, e.g. `riazi_11`)
- `is_official: true`

These let retrieval prefer official material and let answers cite an authoritative
source. (A future supplementary/komakdars book would carry `is_official: false`,
a lower `authority_rank`, and `source_kind: "supplementary"`.)

## 14. When to mark `needs_vision`

`needs_vision: true` means "the text layer isn't trustworthy here; a vision model
should look at the page image." It is set when:

- the page has many figures/images (`many_figures`), OR
- there are stacked/broken formulas or table-like formula density
  (`table_or_broken_formula`), uncertain equations (`uncertain_equations`), or broken
  parenthesis notation (`broken_notation`) — see `ai/ingest/hard_pages.py`, OR
- **a formula block contains real math but geometry reconstruction could not produce a
  clean LaTeX string** — the block is flagged with reason `formula_needs_vision` rather
  than dropping the formula (`ai/cli/run_pipeline.py`).

Flagged chunks are still stored (with their best-effort text) so retrieval degrades
gracefully; the flag marks them for a later higher-fidelity vision transcription.

## 15. How chunks should be cited in final answers

Retrieved chunks reach the LLM via `roadmap_rag_context_service.py` carrying `book`,
`grade`, `chapter`, `lesson`, `section_title`, `page_start`/`page_end`, `type`,
`math_text`, and the authority fields. Answers should:

- cite the **book + chapter + page**, e.g. *«ریاضی ۲، فصل ۳ (تابع)، ص ۵۲»*, using
  `canonical_book_id`/`book`, `chapter`(+`chapter_title`) and `page_start`;
- prefer chunks with `is_official: true` / higher `authority_rank` when sources
  conflict (retrieval already applies a small authority tiebreaker);
- when presenting a formula, use the reconstructed `math_text` (LaTeX) so it renders
  correctly, not the raw flattened line;
- never invent a page/chapter that isn't in the chunk metadata (a chunk may legitimately
  be `chapter: unknown`).

---

## Splitting rules (summary)

- Split **only** `main_text` prose, and only when it exceeds `TARGET_MAX` (1200 chars),
  on line/heading boundaries (`create_educational_chunks`).
- **Never** split: a formula, an equation, a table, a numbered exercise, a worked
  example, a definition, a rule, an activity, a callout (all in `SMALL_TYPES`).
- Always preserve `page_start`/`page_end`, `chapter`, `lesson`, `column_id`,
  `reading_order`.
- For every formula, preserve both the raw `equation_text` and the reconstructed LaTeX
  `math_text`.
- For image-heavy or unreconstructable-formula content, set `needs_vision: true`.
