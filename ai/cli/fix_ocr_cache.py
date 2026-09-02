#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Repair the OCR cache (`ocr_pages.jsonl`) for the فارسی books in place.

The cache is the expensive artifact — it cost real vision-model calls and is not
in git — so every run writes a `.bak` next to the file before touching it.

Fixes, in the order applied per page:
  1. drop publisher ad pages (exact-text match, 6 identical pages in فارسی ۲)
  2. `$\\leftarrow$` -> `←`      (LaTeX leaked from the OCR model, 307 occurrences)
  3. `ناهمساز` -> `ناهمسان`      (OCR typo; the official textbook and 121 other
                                 occurrences in this same corpus both spell it ناهمسان)
  4. drop the OCR model's own transcription monologue — English scaffolding
     markers (`*Item 796:*`) and a hand-audited list of leaked reasoning lines
  5. Persian letter normalization (ي/ك/tatweel)
  6. rewrite sorted by pdf_page (the cache is in OCR-completion order)

Usage:
  python3 -m ai.cli.fix_ocr_cache            # فارسی ۲ + فارسی ۳
  python3 -m ai.cli.fix_ocr_cache --dry-run
"""
import argparse, json, os, re, shutil, sys, collections

BOOKS = ["adabiat_11", "adabiat_12"]
PATH = "ai/output/books/%s/ocr_pages.jsonl"

AD_PAGE = (
    "برای تهیه کتب بیشتر\n"
    "و دسترسی به کتاب های کنکوری و درسی\n"
    "به کانال تلگرامی مافیا کتاب با آدرس ذکر شده مراجعه فرمایید\n"
    "گروه پشتیبانی مافیا کتاب"
)

# English scaffolding the OCR model emitted around its own transcription.
# Anchored to a whole line so it can never eat a Persian line that merely
# contains a Latin word.
SCAFFOLD = re.compile(r"^\s*\*?\s*\*?(Item|Segment|Paragraph|Verse|Block)\s*\d+\s*:?\*?\*?\s*$", re.I)
FENCE = re.compile(r"^\s*```\s*$")

# Hand-audited leaked-reasoning lines. Keyed by (book, pdf_page, exact stripped
# line). Value None = drop the line; a string = replace it with that text.
# Every replacement keeps only text the model itself transcribed — nothing here
# is reconstructed from the page image.
EDITS = {
 ("adabiat_11", 67): {
   '*(Wait, the text has "حملهٔ روس" - let\'s write "حملهٔ روس")*': None},
 ("adabiat_11", 68): {
   '*   Double check 287:': None},
 ("adabiat_11", 74): {
   'Wait, look at the image for Verse 2: `ت: (هردو) مضاف‌الیه ۱. خداییِ خدایِ تو ۲. کمالِ پادشاهیِ تو` -> Ah, it\'s `خداییِ خدایِ تو` or `خداییِ خداییِ تو`?':
     'ت: (هردو) مضاف‌الیه ۱. خداییِ خدایِ تو ۲. کمالِ پادشاهیِ تو',
   'The text says: "۱. خداييِ خدايِ تو" (خداییِ خدایِ تو). Yes.': None},
 ("adabiat_11", 86): {
   '(Note: "متحیّب‌وار" or "متحیّر‌وار"? Let\'s look closely at the': None},
 ("adabiat_11", 201): {
   '*   *Paragraph 3:*': None},
 ("adabiat_11", 256): {
   'گرد و غبار» (Actually it says «بسیاری گرد و غبار»)': 'گرد و غبار» («بسیاری گرد و غبار»)'},
 ("adabiat_11", 276): {
   'الف تشخیص (۰/۵)" -> wait, in 12: "الف تشخیص (۰/۵)" (in the image, it is: "۱۲ - الف: تشخیص (۰/۵)")':
     '۱۲ - الف: تشخیص (۰/۵)'},
 ("adabiat_12", 16): {
   'Let me double-check the final part of "لغات مهم املایی"': None},
 ("adabiat_12", 42): {
   'Wait, in 143:': None},
 ("adabiat_12", 112): {
   'قلم نویسنده تا چه حد بوده است." -> In the image: "قدرت قلم نویسنده" (with "نویسنده" underlined).':
     'قدرت قلم نویسنده تا چه حد بوده است.'},
 ("adabiat_12", 200): {
   'Let me transcribe this final block carefully:': None},
 ("adabiat_12", 236): {
   'مهری نشسته» گفتم: «بیرون نمی‌توان کرد حتی به روزگاران»" -> Wait, look closely at 16:': None,
   '"گفتی: «به روزگاران مهری نشسته» گفتم: «بیرون نمی‌توان کرد حتی به روزگاران»" -> Ah, "به روزگاران مهری نشسته" is correct.':
     'گفتی: «به روزگاران مهری نشسته» گفتم: «بیرون نمی‌توان کرد حتی به روزگاران»'},
 ("adabiat_12", 253): {
   'افتاده‌اند. ( Wait, in 318 it is: "همه همراه با نالهٔ من نالیده‌اند. (۰/۵)") Let\'s look closely at 318:':
     'افتاده‌اند.'},
}


def fix_text(text, book, page, stats):
    if "$\\leftarrow$" in text:
        stats["latex_leftarrow"] += text.count("$\\leftarrow$")
        text = text.replace("$\\leftarrow$", "←")
    if "ناهمساز" in text:
        stats["nahamsaz"] += text.count("ناهمساز")
        text = text.replace("ناهمساز", "ناهمسان")

    edits = EDITS.get((book, page), {})
    out = []
    for line in text.split("\n"):
        s = line.strip()
        if SCAFFOLD.match(s) or FENCE.match(s):
            stats["scaffold"] += 1
            continue
        if s in edits:
            repl = edits[s]
            stats["cot_removed" if repl is None else "cot_rewritten"] += 1
            if repl is None:
                continue
            line = repl
        out.append(line)
    text = "\n".join(out)

    n = sum(text.count(c) for c in "يكـ")
    if n:
        stats["arabic_letters"] += n
        text = text.replace("ي", "ی").replace("ك", "ک").replace("ـ", "")
    return text


def run(book, dry_run=False):
    path = PATH % book
    rows = [json.loads(l) for l in open(path, encoding="utf-8")]
    stats = collections.Counter()
    out = []
    for r in sorted(rows, key=lambda r: r["pdf_page"]):
        if (r.get("text") or "").strip() == AD_PAGE:
            stats["ad_pages_dropped"] += 1
            continue
        r["text"] = fix_text(r.get("text") or "", book, r["pdf_page"], stats)
        out.append(r)

    reordered = [r["pdf_page"] for r in rows] != [r["pdf_page"] for r in out]
    print("%s: %d -> %d pages%s" % (book, len(rows), len(out),
                                    "  (reordered by pdf_page)" if reordered else ""))
    for k in ("latex_leftarrow", "nahamsaz", "cot_removed", "cot_rewritten",
              "scaffold", "arabic_letters", "ad_pages_dropped"):
        if stats[k]:
            print("    %-18s %d" % (k, stats[k]))
    if dry_run:
        print("    (dry run — nothing written)")
        return
    bak = path + ".bak"
    if not os.path.exists(bak):
        shutil.copy2(path, bak)
        print("    backup -> %s" % bak)
    with open(path, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("    wrote %s" % path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--book", action="append", choices=BOOKS)
    a = ap.parse_args()
    for b in (a.book or BOOKS):
        run(b, a.dry_run)


if __name__ == "__main__":
    main()
