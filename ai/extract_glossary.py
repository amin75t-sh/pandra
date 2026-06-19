#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Extract the textbook glossary (واژه‌نامه) into output/glossary.json.
Each entry: {"fa": Persian term, "en": English term, "page": printed page}."""
import re, json
import pdfplumber
import ai.textbook_pipeline as TB

GLOSSARY_PDF_PAGES = (131, 132)   # 0-based pdf indices of the واژه‌نامه
OUT = "output/glossary.json"

def parse_line(t: str):
    t = t.strip()
    if not t or t.startswith("واژه نامه"):
        return None
    m = re.search(r"[A-Za-z]", t)             # English term starts at first Latin char
    if not m:
        return None
    fa = t[:m.start()].strip(" ،:()-")
    rest = t[m.start():]
    # page number = first standalone integer in the Latin/number region
    pm = re.search(r"\b(\d{1,3})\b", rest)
    if not pm:
        return None
    en = re.sub(r"[()]", "", rest[:pm.start()]).strip()
    en = re.sub(r"\s{2,}", " ", en)
    fa = re.sub(r"\s*\([^)]*\)\s*", " ", fa).strip()   # drop inline formulas like (Ka)
    if len(fa) < 2:
        return None
    return {"fa": TB.normalize_persian_text(fa), "en": en, "page": int(pm.group(1))}

def main():
    pdf = pdfplumber.open(TB.BOOK_META["source_file"])
    entries = []
    for idx in GLOSSARY_PDF_PAGES:
        for line in TB.group_words_into_lines(TB.extract_words_with_bboxes(pdf.pages[idx])):
            t = TB.fix_rtl_line(" ".join(w["text"] for w in line))
            e = parse_line(t)
            if e:
                entries.append(e)
    pdf.close()
    # de-dup by fa term
    seen, uniq = set(), []
    for e in entries:
        if e["fa"] not in seen:
            seen.add(e["fa"]); uniq.append(e)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(uniq, f, ensure_ascii=False, indent=2)
    print(f"{len(uniq)} glossary terms -> {OUT}")
    for e in uniq[:8]:
        print(f"  {e['fa']}  ({e['en']}, p{e['page']})")

if __name__ == "__main__":
    main()
