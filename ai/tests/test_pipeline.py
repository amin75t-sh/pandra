#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Small sample checks for the extraction pipeline. Run: python3 test_pipeline.py"""
import pdfplumber
import ai.ingest.pipeline as TB

PDF = TB.book_pdf_path(TB.get_book_meta(book_id="shimi_12"))  # ai/books/shimi(3)-1404.pdf
_pdf = pdfplumber.open(PDF)
def words(idx): return TB.extract_words_with_bboxes(_pdf.pages[idx])

passed = failed = 0
def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1; print(f"  PASS  {name}")
    else:
        failed += 1; print(f"  FAIL  {name}  {detail}")

print("1) Persian normalization")
n = TB.normalize_persian_text("علــمي كتاب ﻻزم")   # tatweel + arabic ي/ك + ligature
check("arabic ya/kaf normalized", "ي" not in n and "ك" not in n, n)
check("tatweel removed", "ـ" not in n, n)
check("lam-alef expanded", "لا" in n, n)

print("2) Equation detection + repair (page 40)")
eqs = []
for line in TB.group_words_into_lines(words(39)):
    prose = TB.fix_rtl_line(" ".join(w["text"] for w in line))
    is_eq, _ = TB.detect_equation_lines(prose)
    if is_eq:
        eqs.append(TB.repair_chemical_equation(line)[0])
check("found the neutralization equation",
      any("Mg(OH)₂" in e and "→" in e for e in eqs), eqs)
check("subscripts present", any("₂" in e for e in eqs), eqs)
check("table row NOT misread as equation",
      all("ماده" not in e for e in eqs), eqs)

print("3) Equation operator gate")
is_eq, _ = TB.detect_equation_lines("2HCl(aq) + Mg(OH)2(s) → MgCl2(aq)")
check("arrow line is equation", is_eq)
check("formula-only line is NOT equation (table)",
      not TB.detect_equation_lines("NaHCO3 Al(OH)3 Mg(OH)2")[0])
check("formula-dense detected", TB.is_formula_dense("NaHCO3 Al(OH)3 Mg(OH)2"))

print("4) Single-column page stays one main block (page 40)")
blocks, multi = TB.detect_columns(words(39), _pdf.pages[39].width)
check("single column -> not multicolumn", not multi, f"blocks={len(blocks)}")
check("has a main block", any(b.column_id == "main" for b in blocks))

print("5) Sidebar page separates callout (page 11)")
blocks, multi = TB.detect_columns(words(10), _pdf.pages[10].width)
check("page 11 is multicolumn", multi)
side = [b for b in blocks if b.column_id != "main"]
check("a sidebar block exists", len(side) >= 1, f"blocks={[b.column_id for b in blocks]}")
# the callout must be typed did_you_know and the main must NOT contain its heading
side_txt = TB.render_block(side[0])[0] if side else ""
check("callout classified did_you_know",
      TB.classify_block_type(side_txt, True, False) == "did_you_know", side_txt[:40])
main = [b for b in blocks if b.column_id == "main"][0]
main_txt = TB.render_block(main)[0]
check("main text does not start with the callout heading",
      not main_txt.strip().startswith("آیا می دانید"), main_txt[:40])

print("6) Callout heading classification")
check("self_test", TB.classify_block_type("خود را بیازمایید\n...", True, False) == "self_test")
check("lets_think", TB.classify_block_type("با هم بیندیشیم\n...", True, False) == "lets_think")
check("activity", TB.classify_block_type("فعالیت\n...", False, False) == "activity")

print("7) Reading order is RTL (main before left sidebar)")
ordered = TB.order_blocks_rtl(blocks)
check("main has reading_order 0", ordered[0].column_id == "main")

print("8) JSONL records carry full schema")
import ai.cli.run_pipeline as R
_bm = TB.get_book_meta(book_id="shimi_12")
recs, _ = R.process_page(_pdf.pages[10], 11, _bm, _bm.get("chapters") or TB.CHAPTERS,
                         _bm.get("printed_offset"))
REQ = {"id","book","grade","subject","chapter","section_title","page_start","page_end",
       "type","text","normalized_text","char_length","bbox","column_id","reading_order",
       "extraction_method","extraction_confidence","needs_vision","hard_page_reason",
       "source_file","created_at"}
check("all required fields present", recs and REQ <= set(recs[0].keys()),
      str(REQ - set(recs[0].keys())) if recs else "no records")
check("page citation preserved", all(r["page_start"] == 11 for r in recs))

print("9) Ligature glyphs survive the RTL flip")
# A ligature glyph carries SEVERAL characters already in logical order; reversing
# them individually silently transposed words corpus-wide (نماد -> مناد).
check("multi-char unit kept intact", TB.fix_rtl_units(["د", "ا", "نم"]) == "نماد",
      TB.fix_rtl_units(["د", "ا", "نم"]))
check("single-char units unaffected", TB.fix_rtl_units(list("دامن")) == "نماد",
      TB.fix_rtl_units(list("دامن")))
# latin glyphs arrive one per char, in visual order, so the run is re-flipped after
_latin = TB.fix_rtl_units(["د", "ا", "نم", " ", "H", "2", "O"])
check("latin runs stay LTR", _latin == "H2O نماد", _latin)

print("10) Extracted prose is not transposed (page 33 of شیمی ۱)")
_sh1 = pdfplumber.open(TB.book_pdf_path(TB.get_book_meta(book_id="shimi_10")))
_page_text = " ".join(
    TB.fix_rtl_units(TB.line_units(ln))
    for ln in TB.group_words_into_lines(TB.extract_words_with_bboxes(_sh1.pages[32])))
_sh1.close()
check("نماد not transposed to مناد", "مناد" not in _page_text)
check("کالا not transposed to کاال", "کاال" not in _page_text)

_pdf.close()
print(f"\n{passed} passed, {failed} failed")
raise SystemExit(1 if failed else 0)
