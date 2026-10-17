#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Multi-book registry and book lookup helpers.

The knowledge base can hold several books across grades/subjects. Only books that
physically exist are listed here. Chapter/page detail is included ONLY where it has
been verified; for not-yet-extracted books we leave chapters=[] so the system never
invents structure it cannot back up.

`grade` keeps the numeric convention already stamped into the indexed chunks
("10"/"11"/"12") so retrieval filters keep matching; `grade_label` is the
human-readable Persian ordinal for display.

Per-book extraction fields:
  pdf_filename     : the actual file inside ai/books/ (extraction reads this)
  chunk_id_prefix  : keeps chunk ids unique + traceable across books
  printed_offset   : pdf_page - printed_page; only set when verified, else None
"""
import json as _json
import os as _os

from .constants import BOOK_META, CHAPTERS
from .paths import BOOKS_DIR

BOOKS_META = [
    {
        "book_id": "shimi_10",
        "book": "شیمی ۱",
        "grade": "10",
        "grade_label": "دهم",
        "subject": "شیمی",
        "source_file": "shimi(1)-1404.pdf",
        "pdf_filename": "shimi(1)-1404.pdf",
        "chunk_id_prefix": "sh1",
        "printed_offset": 10,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 100% of chapter titles on their start page   # unknown -> chapters reported as "unknown" (no invention)
        "chapters": [],           # not yet extracted; do not invent chapters/pages
    },
    {
        "book_id": "shimi_11",
        "book": "شیمی ۲",
        "grade": "11",
        "grade_label": "یازدهم",
        "subject": "شیمی",
        "source_file": "shimi(2)-1404.pdf",
        "pdf_filename": "shimi(2)-1404.pdf",
        "chunk_id_prefix": "sh2",
        "printed_offset": 8,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": BOOK_META["book_id"],
        "book": BOOK_META["book"],
        "grade": BOOK_META["grade"],
        "grade_label": BOOK_META["grade_label"],
        "subject": BOOK_META["subject"],
        "source_file": BOOK_META["source_file"],
        "pdf_filename": "shimi(3)-1404.pdf",   # actual file in ai/books/
        "chunk_id_prefix": "sh3",              # matches already-indexed shimi 3 chunk ids
        "printed_offset": 9,
        "chapters": [
            {"chapter": str(n), "title": t, "page_start": lo, "page_end": hi}
            for n, t, lo, hi in CHAPTERS
        ],
    },
    # ---- ریاضی (math) -- PDFs live in ai/books/math/ ; chapters not yet verified
    {
        "book_id": "riazi_10",
        "book": "ریاضی ۱",
        "grade": "10",
        "grade_label": "دهم",
        "subject": "ریاضی",
        "source_file": "10-math.pdf",
        # math/riazi(1)-1404.pdf is corrupted (every page 0 chars, 0 images, 0
        # words — pdfplumber sees nothing). new_books/10-math.pdf is the same
        # official edition (same 176 pages) from a clean source; use that instead.
        "pdf_filename": "new_books/10-math.pdf",
        "chunk_id_prefix": "ri1",
        "printed_offset": 6,                    # verified from page-number footers
        # chapters transcribed from the book's printed فهرست (printed pages)
        "chapters": [
            {"chapter": "1", "title": "مجموعه، الگو و دنباله", "page_start": 1, "page_end": 28},
            {"chapter": "2", "title": "مثلثات", "page_start": 29, "page_end": 47},
            {"chapter": "3", "title": "توان‌های گویا و عبارت‌های جبری", "page_start": 48, "page_end": 69},
            {"chapter": "4", "title": "معادله‌ها و نامعادله‌ها", "page_start": 70, "page_end": 94},
            {"chapter": "5", "title": "تابع", "page_start": 95, "page_end": 118},
            {"chapter": "6", "title": "شمارش، بدون شمردن", "page_start": 119, "page_end": 141},
            {"chapter": "7", "title": "آمار و احتمال", "page_start": 142, "page_end": 999},
        ],
    },
    {
        "book_id": "riazi_11",
        "book": "ریاضی ۲",
        "grade": "11",
        "grade_label": "یازدهم",
        "subject": "ریاضی",
        "source_file": "riazi(2)-1404.pdf",
        "pdf_filename": "math/riazi(2)-1404.pdf",
        "chunk_id_prefix": "ri2",
        "printed_offset": 8,                    # verified from page-number footers
        "chapters": [
            {"chapter": "1", "title": "هندسهٔ تحلیلی و جبر", "page_start": 1, "page_end": 24},
            {"chapter": "2", "title": "هندسه", "page_start": 25, "page_end": 46},
            {"chapter": "3", "title": "تابع", "page_start": 47, "page_end": 70},
            {"chapter": "4", "title": "مثلثات", "page_start": 71, "page_end": 94},
            {"chapter": "5", "title": "توابع نمایی و لگاریتمی", "page_start": 95, "page_end": 118},
            {"chapter": "6", "title": "حد و پیوستگی", "page_start": 119, "page_end": 142},
            {"chapter": "7", "title": "آمار و احتمال", "page_start": 143, "page_end": 999},
        ],
    },
    {
        "book_id": "riazi_12",
        "book": "ریاضی ۳",
        "grade": "12",
        "grade_label": "دوازدهم",
        "subject": "ریاضی",
        "source_file": "riazi(3)-1404.pdf",
        "pdf_filename": "math/riazi(3)-1404.pdf",
        "chunk_id_prefix": "ri3",
        "printed_offset": 8,                    # verified from page-number footers
        "chapters": [
            {"chapter": "1", "title": "تابع", "page_start": 1, "page_end": 30},
            {"chapter": "2", "title": "مثلثات", "page_start": 31, "page_end": 48},
            {"chapter": "3", "title": "حد بی‌نهایت و حد در بی‌نهایت", "page_start": 49, "page_end": 64},
            {"chapter": "4", "title": "مشتق", "page_start": 65, "page_end": 100},
            {"chapter": "5", "title": "کاربرد مشتق", "page_start": 101, "page_end": 120},
            {"chapter": "6", "title": "هندسه", "page_start": 121, "page_end": 142},
            {"chapter": "7", "title": "احتمال", "page_start": 143, "page_end": 999},
        ],
    },
    {
        "book_id": "riazi_12_komak",
        "book": "ریاضی ۳ (فرمول بیست، کمک‌درسی)",
        "grade": "12",
        "grade_label": "دوازدهم",
        "subject": "ریاضی",
        "source_file": "riazi(3)-1404-komakdars.pdf",
        "pdf_filename": "math/riazi(3)-1404-komakdars.pdf",
        "chunk_id_prefix": "ri3k",
        "printed_offset": 0,              # unverified — scanned; refine once OCR'd
        "source_kind": "supplementary",
        "is_official": False,
        "authority_rank": 40,
        "canonical_book_id": "riazi_12",  # companion to the official ریاضی ۳
        "publisher": "گاج (فرمول بیست)",
        "chapters": [],                   # unknown until OCR'd (its own pagination, not riazi_12's)
    },
    # ---- فارسی (Persian literature) -- PDFs in ai/books/adabiat/.
    # SUPPLEMENTARY (کمک‌درسی) گاج «فرمول بیست» guide, NOT the official ministry
    # textbook -> tagged is_official=False / authority_rank=40 (see _stamp_authority).
    # Scanned image PDFs (no text layer) -> require OCR before extraction; chapters
    # below are transcribed from the printed فهرست. chunk_id_prefix + printed_offset
    # keep chapter-stamping correct once OCR'd. درس numbers 4/13 (فارسی۲) and 4/15
    # (فارسی۳) are روان‌خوانی, not separately listed in the فهرست.
    {
        "book_id": "adabiat_11",
        # Named apart from the ministry «فارسی ۲» (farsi_11): a citation
        # «فارسی ۲، صفحهٔ ۴۵» must never be ambiguous about whose page 45 it is.
        # Same convention as riazi_12_komak above.
        "book": "فارسی ۲ (فرمول بیست، کمک‌درسی)",
        "grade": "11",
        "grade_label": "یازدهم",
        "subject": "فارسی",
        "source_file": "adabiat_11.pdf",
        "pdf_filename": "adabiat/adabiat_11.pdf",
        "chunk_id_prefix": "ad11",
        "printed_offset": 2,            # verified: printed p6 == pdf page 8
        "source_kind": "supplementary",
        "is_official": False,
        "authority_rank": 40,
        "publisher": "گاج (فرمول بیست)",
        "chapters": [
            {"chapter": "1",  "title": "لطف خدا / نیکی / همّت", "page_start": 6, "page_end": 18},
            {"chapter": "2",  "title": "قاضی بُست / زاغ و کبک", "page_start": 19, "page_end": 34},
            {"chapter": "3",  "title": "در امواج سند / چو سرو باش", "page_start": 35, "page_end": 48},
            {"chapter": "5",  "title": "آغازگری تنها / تا غزل بعد", "page_start": 49, "page_end": 65},
            {"chapter": "6",  "title": "پروردهٔ عشق / مردان واقعی", "page_start": 66, "page_end": 77},
            {"chapter": "7",  "title": "باران محبّت / آفتاب حُسن", "page_start": 78, "page_end": 92},
            {"chapter": "8",  "title": "در کوی عاشقان / چنان باش", "page_start": 93, "page_end": 105},
            {"chapter": "9",  "title": "ذوق لطیف / میثاق دوستی", "page_start": 106, "page_end": 118},
            {"chapter": "10", "title": "بانگ جَرَس / به یاد ۲۲ بهمن", "page_start": 119, "page_end": 129},
            {"chapter": "11", "title": "یاران عاشق / صبح بی تو", "page_start": 130, "page_end": 140},
            {"chapter": "12", "title": "کاوهٔ دادخواه / کاردانی", "page_start": 141, "page_end": 150},
            {"chapter": "14", "title": "حملهٔ حیدری / وطن", "page_start": 151, "page_end": 176},
            {"chapter": "15", "title": "کبوتر طوق‌دار / مهمان ناخوانده", "page_start": 177, "page_end": 189},
            {"chapter": "16", "title": "قصّهٔ عینکم / دیدار", "page_start": 190, "page_end": 207},
            {"chapter": "17", "title": "خاموشی دریا / تجسّم عشق", "page_start": 208, "page_end": 214},
            {"chapter": "18", "title": "خوان عدل / آذرباد / الهی", "page_start": 215, "page_end": 255},
        ],
    },
    {
        "book_id": "adabiat_12",
        "book": "فارسی ۳ (فرمول بیست، کمک‌درسی)",
        "grade": "12",
        "grade_label": "دوازدهم",
        "subject": "فارسی",
        "source_file": "adabiat_12.pdf",
        "pdf_filename": "adabiat/adabiat_12.pdf",
        "chunk_id_prefix": "ad12",
        "printed_offset": -1,           # verified: printed p8/p10 == pdf page 7/9
        "source_kind": "supplementary",
        "is_official": False,
        "authority_rank": 40,
        "publisher": "گاج (فرمول بیست)",
        # فارسی۳ groups دروس into 8 فصل; فصل noted in each title.
        "chapters": [
            {"chapter": "0",  "title": "ستایش: ملکا، ذکر تو گویم", "page_start": 8, "page_end": 9},
            {"chapter": "1",  "title": "شکرِ نعمت (فصل ۱: ادبیات تعلیمی)", "page_start": 10, "page_end": 22},
            {"chapter": "2",  "title": "مست و هُشیار (فصل ۱: ادبیات تعلیمی)", "page_start": 23, "page_end": 35},
            {"chapter": "3",  "title": "آزادی (فصل ۲: ادبیات پایداری)", "page_start": 36, "page_end": 45},
            {"chapter": "5",  "title": "دماوندیه (فصل ۲: ادبیات پایداری)", "page_start": 46, "page_end": 60},
            {"chapter": "6",  "title": "نی‌نامه (فصل ۳: ادبیات غنایی)", "page_start": 61, "page_end": 74},
            {"chapter": "7",  "title": "در حقیقت عشق (فصل ۳: ادبیات غنایی)", "page_start": 75, "page_end": 88},
            {"chapter": "8",  "title": "از پاریز تا پاریس (فصل ۴: گونه‌شناسی)", "page_start": 89, "page_end": 100},
            {"chapter": "9",  "title": "کویر (فصل ۴: گونه‌شناسی)", "page_start": 101, "page_end": 116},
            {"chapter": "10", "title": "فصلِ شکوفایی (فصل ۵: ادبیات انقلاب اسلامی)", "page_start": 117, "page_end": 124},
            {"chapter": "11", "title": "آن شب عزیز (فصل ۵: ادبیات انقلاب اسلامی)", "page_start": 125, "page_end": 138},
            {"chapter": "12", "title": "گذر سیاوش از آتش (فصل ۶: ادبیات حماسی)", "page_start": 139, "page_end": 156},
            {"chapter": "13", "title": "خوانِ هشتم (فصل ۶: ادبیات حماسی)", "page_start": 157, "page_end": 172},
            {"chapter": "14", "title": "سی مرغ و سیمرغ (فصل ۷: ادبیات داستانی)", "page_start": 173, "page_end": 188},
            {"chapter": "16", "title": "کباب غاز (فصل ۷: ادبیات داستانی)", "page_start": 189, "page_end": 208},
            {"chapter": "17", "title": "خندهٔ تو (فصل ۸: ادبیات جهان)", "page_start": 209, "page_end": 217},
            {"chapter": "18", "title": "عشق جاودانی (فصل ۸: ادبیات جهان)", "page_start": 218, "page_end": 223},
            {"chapter": "19", "title": "نیایش: لطف تو", "page_start": 224, "page_end": 230},
        ],
    },
    # ---- فارسی (Persian literature) -- OFFICIAL ministry textbooks, PDFs in
    # ai/books/new_books/. Distinct book_ids from adabiat_11/12 (the supplementary
    # گاج guide above) so both sit in the same فارسی corpus at different authority
    # ranks. فارسی۱۱/۱۲ have a real text layer (pdfplumber extraction, no OCR);
    # فارسی۱۰ is a scanned image PDF and goes through ai/cli/ocr_literature.py.
    {
        "book_id": "farsi_10",
        "book": "فارسی ۱",
        "grade": "10",
        "grade_label": "دهم",
        "subject": "فارسی",
        "source_file": "farsi-10-110201.pdf",
        "pdf_filename": "new_books/farsi-10-110201.pdf",
        "chunk_id_prefix": "fa10",
        "printed_offset": 0,             # verified: OCR page headers == pdf_page (vision OCR reads
                                          # the printed number directly, no bbox-order issue)
        # derived from the OCR'd body text itself (grepped for each درس heading's
        # first appearance), not the فهرست column, since page 6 of the فهرست
        # dropped its page-number column during OCR.
        "chapters": [
            {"chapter": "0",  "title": "ستایش: به نام کردگار", "page_start": 10, "page_end": 12},
            {"chapter": "1",  "title": "چشمه (فصل یکم: ادبیات تعلیمی)", "page_start": 13, "page_end": 17},
            {"chapter": "2",  "title": "از آموختن، ننگ مدار / دیوار", "page_start": 18, "page_end": 28},
            {"chapter": "3",  "title": "پاسداری از حقیقت (فصل دوم: ادبیات پایداری)", "page_start": 29, "page_end": 36},
            {"chapter": "4",  "title": "درس آزاد (ادبیات بومی ۱) / فارسی واژه‌ها", "page_start": 37, "page_end": 40},
            {"chapter": "5",  "title": "بیداد ظالمان / همای رحمت", "page_start": 41, "page_end": 46},
            {"chapter": "6",  "title": "مهر و وفا (فصل سوم: ادبیات غنایی)", "page_start": 47, "page_end": 52},
            {"chapter": "7",  "title": "جمال و کمال / بوی گل و ریحان‌ها", "page_start": 53, "page_end": 58},
            {"chapter": "8",  "title": "سفر به بصره (فصل چهارم: ادبیات سفر و زندگی)", "page_start": 59, "page_end": 65},
            {"chapter": "9",  "title": "کلاس نقاشی / پیرمرد چشم ما بود", "page_start": 66, "page_end": 74},
            {"chapter": "10", "title": "دریادلان صف‌شکن (فصل پنجم: ادبیات انقلاب اسلامی)", "page_start": 75, "page_end": 83},
            {"chapter": "11", "title": "خاک آزادگان / شیرزنان ایران", "page_start": 84, "page_end": 94},
            {"chapter": "12", "title": "رستم و اشکبوس (فصل ششم: ادبیات حماسی)", "page_start": 95, "page_end": 103},
            {"chapter": "13", "title": "گردآفرید / دلیران و مردان ایران زمین", "page_start": 104, "page_end": 112},
            {"chapter": "14", "title": "طوطی و بقّال (فصل هفتم: ادبیات داستانی)", "page_start": 113, "page_end": 119},
            {"chapter": "15", "title": "درس آزاد (ادبیات بومی ۲) / خسرو / طرّاران", "page_start": 120, "page_end": 132},
            {"chapter": "16", "title": "سپیده دم (فصل هشتم: ادبیات جهان)", "page_start": 133, "page_end": 141},
            {"chapter": "17", "title": "عظمتِ نگاه / سه پرسش", "page_start": 142, "page_end": 151},
            {"chapter": "18", "title": "نیایش: الهی", "page_start": 152, "page_end": 152},
        ],
    },
    {
        "book_id": "farsi_11",
        "book": "فارسی ۲",
        "grade": "11",
        "grade_label": "یازدهم",
        "subject": "فارسی",
        "source_file": "farsi-11-111201.pdf",
        "pdf_filename": "new_books/farsi-11-111201.pdf",
        "chunk_id_prefix": "fa11",
        "printed_offset": 0,             # verified: margin page numbers == pdf_page
        "chapters": [
            {"chapter": "0",  "title": "ستایش: لطف خدا", "page_start": 10, "page_end": 11},
            {"chapter": "1",  "title": "نیکی (فصل یکم: ادبیات تعلیمی)", "page_start": 12, "page_end": 16},
            {"chapter": "2",  "title": "قاضی بُست / زاغ و کبک", "page_start": 17, "page_end": 27},
            {"chapter": "3",  "title": "در امواج سند / چو سرو باش (فصل دوم: ادبیات پایداری)", "page_start": 28, "page_end": 33},
            {"chapter": "4",  "title": "درس آزاد (ادبیات بومی ۱) / فارسی واژه‌ها در عربی", "page_start": 34, "page_end": 37},
            {"chapter": "5",  "title": "آغازگری تنها / تا غزل بعد", "page_start": 38, "page_end": 50},
            {"chapter": "6",  "title": "پروردهٔ عشق (فصل سوم: ادبیات غنایی)", "page_start": 51, "page_end": 56},
            {"chapter": "7",  "title": "باران محبّت / آفتاب حُسن", "page_start": 57, "page_end": 64},
            {"chapter": "8",  "title": "در کوی عاشقان / چنان باش (فصل چهارم: ادبیات سفر و زندگی)", "page_start": 65, "page_end": 74},
            {"chapter": "9",  "title": "ذوق لطیف / میثاق دوستی", "page_start": 75, "page_end": 84},
            {"chapter": "10", "title": "بانگ جَرَس (فصل پنجم: ادبیات انقلاب اسلامی)", "page_start": 85, "page_end": 90},
            {"chapter": "11", "title": "یاران عاشق / صبح بی‌تو", "page_start": 91, "page_end": 96},
            {"chapter": "12", "title": "کاوهٔ دادخواه (فصل ششم: ادبیات حماسی)", "page_start": 97, "page_end": 103},
            {"chapter": "13", "title": "درس آزاد (ادبیات بومی ۲)", "page_start": 104, "page_end": 109},
            {"chapter": "14", "title": "حملهٔ حیدری / وطن", "page_start": 110, "page_end": 116},
            {"chapter": "15", "title": "کبوتر طوق‌دار / مهمان ناخوانده (فصل هفتم: ادبیات داستانی)", "page_start": 117, "page_end": 123},
            {"chapter": "16", "title": "قصّهٔ عینکم / دیدار", "page_start": 124, "page_end": 138},
            {"chapter": "17", "title": "خاموشی دریا (فصل هشتم: ادبیات جهان)", "page_start": 139, "page_end": 144},
            {"chapter": "18", "title": "خوان عدل / آذرباد / الهی (نیایش)", "page_start": 145, "page_end": 155},
        ],
    },
    {
        "book_id": "farsi_12",
        "book": "فارسی ۳",
        "grade": "12",
        "grade_label": "دوازدهم",
        "subject": "فارسی",
        "source_file": "farsi-12-112201.pdf",
        "pdf_filename": "new_books/farsi-12-112201.pdf",
        "chunk_id_prefix": "fa12",
        "printed_offset": 0,             # verified against فهرست: printed page == pdf page
        "chapters": [
            {"chapter": "0",  "title": "ستایش: ملکا، ذکر تو گویم", "page_start": 10, "page_end": 11},
            {"chapter": "1",  "title": "شکرِ نعمت (فصل یکم: ادبیات تعلیمی)", "page_start": 12, "page_end": 18},
            {"chapter": "2",  "title": "مست و هُشیار / در مکتب حقایق", "page_start": 19, "page_end": 25},
            {"chapter": "3",  "title": "آزادی (فصل دوم: ادبیات پایداری)", "page_start": 26, "page_end": 31},
            {"chapter": "4",  "title": "درس آزاد (ادبیات بومی ۱) / فارسی واژه‌ها", "page_start": 32, "page_end": 35},
            {"chapter": "5",  "title": "دماوندیه", "page_start": 36, "page_end": 46},
            {"chapter": "6",  "title": "نی‌نامه (فصل سوم: ادبیات غنایی)", "page_start": 47, "page_end": 53},
            {"chapter": "7",  "title": "در حقیقت عشق / صبحِ ستاره‌باران", "page_start": 54, "page_end": 61},
            {"chapter": "8",  "title": "از پاریز تا پاریس (فصل چهارم: ادبیات سفر و زندگی)", "page_start": 62, "page_end": 71},
            {"chapter": "9",  "title": "کویر", "page_start": 72, "page_end": 84},
            {"chapter": "10", "title": "فصلِ شکوفایی (فصل پنجم: ادبیات انقلاب اسلامی)", "page_start": 85, "page_end": 89},
            {"chapter": "11", "title": "آن شب عزیز / شکوه چشمان تو", "page_start": 90, "page_end": 101},
            {"chapter": "12", "title": "گذر سیاوش از آتش (فصل ششم: ادبیات حماسی)", "page_start": 102, "page_end": 110},
            {"chapter": "13", "title": "خوانِ هشتم", "page_start": 111, "page_end": 120},
            {"chapter": "14", "title": "سی مرغ و سیمرغ (فصل هفتم: ادبیات داستانی)", "page_start": 121, "page_end": 130},
            {"chapter": "15", "title": "درس آزاد (ادبیات بومی ۲)", "page_start": 131, "page_end": 133},
            {"chapter": "16", "title": "کباب غاز", "page_start": 134, "page_end": 150},
            {"chapter": "17", "title": "خندهٔ تو (فصل هشتم: ادبیات جهان)", "page_start": 151, "page_end": 156},
            {"chapter": "18", "title": "عشق جاودانی / آخرین درس", "page_start": 157, "page_end": 164},
            {"chapter": "19", "title": "نیایش: لطف تو", "page_start": 165, "page_end": 165},
        ],
    },
    # ---- فیزیک، عربی، زیست‌شناسی -- official textbooks, PDFs in
    # ai/books/new_books/. Text-layer PDFs (confirmed clean, no OCR needed), same
    # extraction path as شیمی/ریاضی (ai/cli/run_pipeline.py). chapters=[] until
    # each book's فهرست is transcribed (same deferred-chapters policy as
    # farsi_10/riazi_12_komak before they were derived).
    {
        "book_id": "physics_10", "book": "فیزیک ۱", "grade": "10", "grade_label": "دهم",
        "subject": "فیزیک", "source_file": "10-physics.pdf",
        "pdf_filename": "new_books/10-physics.pdf", "chunk_id_prefix": "phy10",
        "printed_offset": 11,   # verified: in-body فصل۱ anchor on pdf_page 12 == printed 1
        "chapters": [
            {"chapter": "1", "title": "فیزیک: دانش بنیادی", "page_start": 1, "page_end": 22},
            {"chapter": "2", "title": "ویژگی‌های فیزیکی مواد", "page_start": 23, "page_end": 52},
            {"chapter": "3", "title": "کار، انرژی و توان", "page_start": 53, "page_end": 82},
            {"chapter": "4", "title": "دما و گرما", "page_start": 83, "page_end": 999},
        ],
    },
    {
        "book_id": "physics_11", "book": "فیزیک ۲", "grade": "11", "grade_label": "یازدهم",
        "subject": "فیزیک", "source_file": "11-physics.pdf",
        "pdf_filename": "new_books/11-physics.pdf", "chunk_id_prefix": "phy11",
        "printed_offset": 9,    # verified: in-body فصل۱ anchor on pdf_page 10 == printed 1
        "chapters": [
            {"chapter": "1", "title": "الکتریسیتهٔ ساکن", "page_start": 1, "page_end": 38},
            {"chapter": "2", "title": "جریان الکتریکی و مدارهای جریان مستقیم", "page_start": 39, "page_end": 64},
            {"chapter": "3", "title": "مغناطیس و القای الکترومغناطیسی", "page_start": 65, "page_end": 999},
        ],
    },
    {
        "book_id": "physics_12", "book": "فیزیک ۳", "grade": "12", "grade_label": "دوازدهم",
        "subject": "فیزیک", "source_file": "12-physics.pdf",
        "pdf_filename": "new_books/12-physics.pdf", "chunk_id_prefix": "phy12",
        "printed_offset": 9,    # verified: in-body فصل۱ anchor on pdf_page 10 == printed 1
        "chapters": [
            {"chapter": "1", "title": "حرکت بر خط راست", "page_start": 1, "page_end": 26},
            {"chapter": "2", "title": "دینامیک", "page_start": 27, "page_end": 52},
            {"chapter": "3", "title": "نوسان و امواج", "page_start": 53, "page_end": 94},
            {"chapter": "4", "title": "آشنایی با فیزیک اتمی و هسته‌ای", "page_start": 95, "page_end": 999},
        ],
    },
    {
        "book_id": "arabic_10", "book": "عربی ۱", "grade": "10", "grade_label": "دهم",
        "subject": "عربی", "source_file": "10-arabic.pdf",
        "pdf_filename": "new_books/10-arabic.pdf", "chunk_id_prefix": "arb10",
        "printed_offset": 8,    # verified: footer page-number sequence (pdf10=printed2 .. pdf14=printed6)
        "chapters": [
            {"chapter": "1", "title": "الدرس الاول: ذاک هو اللّٰه / التعارف", "page_start": 1, "page_end": 14},
            {"chapter": "2", "title": "الدرس الثانی: المواعظ العددیة / الاعداد", "page_start": 15, "page_end": 26},
            {"chapter": "3", "title": "الدرس الثالث: مطر السمک / اشکال الافعال (۱)", "page_start": 27, "page_end": 44},
            {"chapter": "4", "title": "الدرس الرابع: التعایش السلمی / اشکال الافعال (۲)", "page_start": 45, "page_end": 60},
            {"chapter": "5", "title": "الدرس الخامس: هذا خلق اللّٰه / الجملة الفعلیة و الاسمیة", "page_start": 61, "page_end": 76},
            {"chapter": "6", "title": "الدرس السادس: ذوالقرنین / الفعل المجهول", "page_start": 77, "page_end": 88},
            {"chapter": "7", "title": "الدرس السابع: یا من فی البحار عجائبه / الجار و المجرور", "page_start": 89, "page_end": 104},
            {"chapter": "8", "title": "الدرس الثامن: صناعة التلمیع / اسم الفاعل و المفعول", "page_start": 105, "page_end": 999},
        ],
    },
    {
        "book_id": "arabic_11", "book": "عربی ۲", "grade": "11", "grade_label": "یازدهم",
        "subject": "عربی", "source_file": "11-arabic.pdf",
        "pdf_filename": "new_books/11-arabic.pdf", "chunk_id_prefix": "arb11",
        "printed_offset": 10,   # verified: footer page-number sequence (pdf11=printed1 .. pdf16=printed6)
        "chapters": [
            {"chapter": "1", "title": "الدرس الاول: من آیات الاخلاق / اسم التفضیل و اسم المکان", "page_start": 1, "page_end": 18},
            {"chapter": "2", "title": "الدرس الثانی: فی محضر المعلم / اسلوب الشرط", "page_start": 19, "page_end": 32},
            {"chapter": "3", "title": "الدرس الثالث: عجائب الاشجار / المعرفة و النکرة", "page_start": 33, "page_end": 48},
            {"chapter": "4", "title": "الدرس الرابع: آداب الکلام / الجملة بعد النکرة", "page_start": 49, "page_end": 62},
            {"chapter": "5", "title": "الدرس الخامس: الکذب مفتاح لکل شر / ترجمة الفعل المضارع (۱)", "page_start": 63, "page_end": 74},
            {"chapter": "6", "title": "الدرس السادس: آنه ماری شیمل / ترجمة الفعل المضارع (۲)", "page_start": 75, "page_end": 88},
            {"chapter": "7", "title": "الدرس السابع: تاثیر اللغة الفارسیة", "page_start": 89, "page_end": 999},
        ],
    },
    {
        "book_id": "arabic_12", "book": "عربی ۳", "grade": "12", "grade_label": "دوازدهم",
        "subject": "عربی", "source_file": "12-arabic.pdf",
        "pdf_filename": "new_books/12-arabic.pdf", "chunk_id_prefix": "arb12",
        "printed_offset": 12,   # verified: footer page-number sequence (pdf16=printed4 .. pdf20=printed8)
        # TOC is a compact table; only the first 4 دروس were legible from extraction —
        # remaining chunks (if any درس follows page 49) still index fine, just fall
        # back to chapter 4's label via _chapter_for_printed's last-known fallback.
        "chapters": [
            {"chapter": "1", "title": "الدرس الاول: الدین و التدین", "page_start": 1, "page_end": 16},
            {"chapter": "2", "title": "الدرس الثانی: مکة المکرمة و المدینة المنورة", "page_start": 17, "page_end": 32},
            {"chapter": "3", "title": "الدرس الثالث: الکتب طعام الفکر / الاستثناء", "page_start": 33, "page_end": 48},
            {"chapter": "4", "title": "الدرس الرابع: الفرزدق / المفعول المطلق", "page_start": 49, "page_end": 999},
        ],
    },
    {
        "book_id": "biology_10", "book": "زیست‌شناسی ۱", "grade": "10", "grade_label": "دهم",
        "subject": "زیست‌شناسی", "source_file": "10-biology.pdf",
        "pdf_filename": "new_books/10-biology.pdf", "chunk_id_prefix": "bio10",
        "printed_offset": 6,    # verified: margin page-number sequence (pdf7=printed1 .. pdf12=printed6)
        "chapters": [
            {"chapter": "1", "title": "دنیای زنده", "page_start": 1, "page_end": 16},
            {"chapter": "2", "title": "گوارش و جذب مواد", "page_start": 17, "page_end": 32},
            {"chapter": "3", "title": "تبادلات گازی", "page_start": 33, "page_end": 46},
            {"chapter": "4", "title": "گردش مواد در بدن", "page_start": 47, "page_end": 68},
            {"chapter": "5", "title": "تنظیم اسمزی و دفع مواد زائد", "page_start": 69, "page_end": 78},
            {"chapter": "6", "title": "از یاخته تا گیاه", "page_start": 79, "page_end": 96},
            {"chapter": "7", "title": "جذب و انتقال مواد در گیاهان", "page_start": 97, "page_end": 999},
        ],
    },
    {
        "book_id": "biology_11", "book": "زیست‌شناسی ۲", "grade": "11", "grade_label": "یازدهم",
        "subject": "زیست‌شناسی", "source_file": "11-biology.pdf",
        "pdf_filename": "new_books/11-biology.pdf", "chunk_id_prefix": "bio11",
        "printed_offset": 8,    # verified: margin page-number sequence (pdf9=printed1 .. pdf12=printed4)
        "chapters": [
            {"chapter": "1", "title": "تنظیم عصبی", "page_start": 1, "page_end": 18},
            {"chapter": "2", "title": "حواس", "page_start": 19, "page_end": 36},
            {"chapter": "3", "title": "دستگاه حرکتی", "page_start": 37, "page_end": 52},
            {"chapter": "4", "title": "تنظیم شیمیایی", "page_start": 53, "page_end": 62},
            {"chapter": "5", "title": "ایمنی", "page_start": 63, "page_end": 78},
            {"chapter": "6", "title": "تقسیم یاخته", "page_start": 79, "page_end": 96},
            {"chapter": "7", "title": "تولیدمثل", "page_start": 97, "page_end": 118},
            {"chapter": "8", "title": "تولیدمثل نهان‌دانگان", "page_start": 119, "page_end": 136},
            {"chapter": "9", "title": "پاسخ گیاهان به محرک‌ها", "page_start": 137, "page_end": 999},
        ],
    },
    {
        "book_id": "biology_12", "book": "زیست‌شناسی ۳", "grade": "12", "grade_label": "دوازدهم",
        "subject": "زیست‌شناسی", "source_file": "12-biology.pdf",
        "pdf_filename": "new_books/12-biology.pdf", "chunk_id_prefix": "bio12",
        "printed_offset": 8,    # verified: footer page-number sequence (pdf9=printed1 .. pdf13=printed5)
        "chapters": [
            {"chapter": "1", "title": "مولکول‌های اطلاعاتی", "page_start": 1, "page_end": 20},
            {"chapter": "2", "title": "جریان اطلاعات در یاخته", "page_start": 21, "page_end": 36},
            {"chapter": "3", "title": "انتقال اطلاعات در نسل‌ها", "page_start": 37, "page_end": 46},
            {"chapter": "4", "title": "تغییر در اطلاعات وراثتی", "page_start": 47, "page_end": 62},
            {"chapter": "5", "title": "از ماده به انرژی", "page_start": 63, "page_end": 76},
            {"chapter": "6", "title": "از انرژی به ماده", "page_start": 77, "page_end": 90},
            {"chapter": "7", "title": "فناوری‌های نوین زیستی", "page_start": 91, "page_end": 106},
            {"chapter": "8", "title": "رفتارهای جانوران", "page_start": 107, "page_end": 999},
        ],
    },
    # ---- newly onboarded non-STEM subjects (ai/books/new_books/); chapters not
    # yet verified -> chapters=[] per the module docstring (never invent structure)
    {
        "book_id": "defense_10", "book": "آمادگی دفاعی", "grade": "10", "grade_label": "دهم",
        "subject": "دفاعی", "source_file": "10-defense.pdf",
        "pdf_filename": "new_books/10-defense.pdf", "chunk_id_prefix": "def10",
        "printed_offset": 8,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 78% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "entrepreneurship_10", "book": "کارآفرینی و تولید", "grade": "10", "grade_label": "دهم",
        "subject": "کارآفرینی", "source_file": "10-entrepreneurship.pdf",
        "pdf_filename": "new_books/10-entrepreneurship.pdf", "chunk_id_prefix": "ent10",
        "printed_offset": 8,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 82% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "geography_10", "book": "جغرافیای ایران", "grade": "10", "grade_label": "دهم",
        "subject": "جغرافیا", "source_file": "10-geography.pdf",
        "pdf_filename": "new_books/10-geography.pdf", "chunk_id_prefix": "geo10",
        "printed_offset": 6,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 100% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "lab_10", "book": "آزمایشگاه علوم تجربی (۱)", "grade": "10", "grade_label": "دهم",
        "subject": "آزمایشگاه علوم تجربی", "source_file": "10-lab.pdf",
        "pdf_filename": "new_books/10-lab.pdf", "chunk_id_prefix": "lab10",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "media_literacy_10", "book": "سواد رسانه‌ای و اطلاعاتی", "grade": "10", "grade_label": "دهم",
        "subject": "سواد رسانه‌ای", "source_file": "10-media-literacy.pdf",
        "pdf_filename": "new_books/10-media-literacy.pdf", "chunk_id_prefix": "mdl10",
        "printed_offset": 10,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 95% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "religion_10", "book": "دین و زندگی (۱)", "grade": "10", "grade_label": "دهم",
        "subject": "دین و زندگی", "source_file": "10-religion.pdf",
        "pdf_filename": "new_books/10-religion.pdf", "chunk_id_prefix": "rel10",
        "printed_offset": 10,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "writing_10", "book": "نگارش (۱)", "grade": "10", "grade_label": "دهم",
        "subject": "نگارش", "source_file": "10-writing.pdf",
        "pdf_filename": "new_books/10-writing.pdf", "chunk_id_prefix": "wrt10",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "english_10", "book": "زبان انگلیسی (۱)", "grade": "10", "grade_label": "دهم",
        "subject": "زبان انگلیسی", "source_file": "10-english.pdf",
        "pdf_filename": "new_books/10-english.pdf", "chunk_id_prefix": "eng10",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "english_10_workbook", "book": "زبان انگلیسی (۱) - کتاب کار", "grade": "10", "grade_label": "دهم",
        "subject": "زبان انگلیسی", "source_file": "10-english-workbook.pdf",
        "pdf_filename": "new_books/10-english-workbook.pdf", "chunk_id_prefix": "ewb10",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "art_11", "book": "هنر", "grade": "11", "grade_label": "یازدهم",
        "subject": "هنر", "source_file": "11-art.pdf",
        "pdf_filename": "new_books/11-art.pdf", "chunk_id_prefix": "art11",
        "printed_offset": 0,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 100% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "contemporary_history_11", "book": "تاریخ معاصر ایران", "grade": "11", "grade_label": "یازدهم",
        "subject": "تاریخ معاصر", "source_file": "11-contemporary-history.pdf",
        "pdf_filename": "new_books/11-contemporary-history.pdf", "chunk_id_prefix": "cht11",
        "printed_offset": 8,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 100% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "english_11", "book": "زبان انگلیسی (۲)", "grade": "11", "grade_label": "یازدهم",
        "subject": "زبان انگلیسی", "source_file": "11-english.pdf",
        "pdf_filename": "new_books/11-english.pdf", "chunk_id_prefix": "eng11",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "english_11_workbook", "book": "زبان انگلیسی (۲) - کتاب کار", "grade": "11", "grade_label": "یازدهم",
        "subject": "زبان انگلیسی", "source_file": "11-english-workbook.pdf",
        "pdf_filename": "new_books/11-english-workbook.pdf", "chunk_id_prefix": "ewb11",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "geology_11", "book": "زمین‌شناسی", "grade": "11", "grade_label": "یازدهم",
        "subject": "زمین‌شناسی", "source_file": "11-geology.pdf",
        "pdf_filename": "new_books/11-geology.pdf", "chunk_id_prefix": "geo11",
        "printed_offset": 0,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 71% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "human_environment_11", "book": "انسان و محیط زیست", "grade": "11", "grade_label": "یازدهم",
        "subject": "انسان و محیط زیست", "source_file": "11-human-environment.pdf",
        "pdf_filename": "new_books/11-human-environment.pdf", "chunk_id_prefix": "hme11",
        "printed_offset": None,
        "chapters": [],
    },
    {
        "book_id": "lab_11", "book": "آزمایشگاه علوم تجربی (۲)", "grade": "11", "grade_label": "یازدهم",
        "subject": "آزمایشگاه علوم تجربی", "source_file": "11-lab.pdf",
        "pdf_filename": "new_books/11-lab.pdf", "chunk_id_prefix": "lab11",
        "printed_offset": 6,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "religion_11", "book": "دین و زندگی (۲)", "grade": "11", "grade_label": "یازدهم",
        "subject": "دین و زندگی", "source_file": "11-religion.pdf",
        "pdf_filename": "new_books/11-religion.pdf", "chunk_id_prefix": "rel11",
        "printed_offset": 0,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 100% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "writing_11", "book": "نگارش (۲)", "grade": "11", "grade_label": "یازدهم",
        "subject": "نگارش", "source_file": "11-writing.pdf",
        "pdf_filename": "new_books/11-writing.pdf", "chunk_id_prefix": "wrt11",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "english_12", "book": "زبان انگلیسی (۳)", "grade": "12", "grade_label": "دوازدهم",
        "subject": "زبان انگلیسی", "source_file": "12-english.pdf",
        "pdf_filename": "new_books/12-english.pdf", "chunk_id_prefix": "eng12",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "english_12_workbook", "book": "زبان انگلیسی (۳) - کتاب کار", "grade": "12", "grade_label": "دوازدهم",
        "subject": "زبان انگلیسی", "source_file": "12-english-workbook.pdf",
        "pdf_filename": "new_books/12-english-workbook.pdf", "chunk_id_prefix": "ewb12",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "family_boys_12", "book": "مدیریت خانواده و سبک زندگی (پسران)", "grade": "12", "grade_label": "دوازدهم",
        "subject": "مدیریت خانواده و سبک زندگی", "source_file": "12-family-boys.pdf",
        "pdf_filename": "new_books/12-family-boys.pdf", "chunk_id_prefix": "fmb12",
        "printed_offset": 8,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 91% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "family_girls_12", "book": "مدیریت خانواده و سبک زندگی (دختران)", "grade": "12", "grade_label": "دوازدهم",
        "subject": "مدیریت خانواده و سبک زندگی", "source_file": "12-family-girls.pdf",
        "pdf_filename": "new_books/12-family-girls.pdf", "chunk_id_prefix": "fmg12",
        "printed_offset": 6,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 100% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "health_12", "book": "سلامت و بهداشت", "grade": "12", "grade_label": "دوازدهم",
        "subject": "سلامت و بهداشت", "source_file": "12-health.pdf",
        "pdf_filename": "new_books/12-health.pdf", "chunk_id_prefix": "hlt12",
        "printed_offset": 6,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 100% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "religion_12", "book": "دین و زندگی (۳)", "grade": "12", "grade_label": "دوازدهم",
        "subject": "دین و زندگی", "source_file": "12-religion.pdf",
        "pdf_filename": "new_books/12-religion.pdf", "chunk_id_prefix": "rel12",
        "printed_offset": 6,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 80% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "social_identity_12", "book": "هویت اجتماعی", "grade": "12", "grade_label": "دوازدهم",
        "subject": "هویت اجتماعی", "source_file": "12-social-identity.pdf",
        "pdf_filename": "new_books/12-social-identity.pdf", "chunk_id_prefix": "sid12",
        "printed_offset": 8,  # detected 2026-09-13: printed page numbers in page text (uniform across all 4 quartiles) + 100% of chapter titles on their start page
        "chapters": [],
    },
    {
        "book_id": "writing_12", "book": "نگارش (۳)", "grade": "12", "grade_label": "دوازدهم",
        "subject": "نگارش", "source_file": "12-writing.pdf",
        "pdf_filename": "new_books/12-writing.pdf", "chunk_id_prefix": "wrt12",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    # ---- رشته-specific books (official 1405-1406 editions from chap.sch.ir; the
    # code in each file name is the book's کد کتاب). Their رشته lives in
    # BOOK_MAJORS below. chapters=[] until each فهرست is extracted.
    {
        "book_id": "physics_riazi_10", "book": "فیزیک ۱ (رشته ریاضی)", "grade": "10", "grade_label": "دهم",
        "subject": "فیزیک", "source_file": "10-physics-110209.pdf",
        "pdf_filename": "new_books/riazi/10-physics-110209.pdf", "chunk_id_prefix": "phr10",
        "printed_offset": 8,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [  # hand-verified 2026-10-15 from the printed فهرست (the extractor got it wrong)
            {"chapter": "1", "title": "فیزیک و اندازه‌گیری", "page_start": 1, "page_end": 22},
            {"chapter": "2", "title": "ویژگی‌های فیزیکی مواد", "page_start": 23, "page_end": 52},
            {"chapter": "3", "title": "کار، انرژی و توان", "page_start": 53, "page_end": 82},
            {"chapter": "4", "title": "دما و گرما", "page_start": 83, "page_end": 126},
            {"chapter": "5", "title": "ترمودینامیک", "page_start": 127, "page_end": 999},
        ],
    },
    {
        "book_id": "geometry_10", "book": "هندسه ۱", "grade": "10", "grade_label": "دهم",
        "subject": "هندسه", "source_file": "10-geometry-110213.pdf",
        "pdf_filename": "new_books/riazi/10-geometry-110213.pdf", "chunk_id_prefix": "gmt10",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "physics_riazi_11", "book": "فیزیک ۲ (رشته ریاضی)", "grade": "11", "grade_label": "یازدهم",
        "subject": "فیزیک", "source_file": "11-physics-111209.pdf",
        "pdf_filename": "new_books/riazi/11-physics-111209.pdf", "chunk_id_prefix": "phr11",
        "printed_offset": 8,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "geometry_11", "book": "هندسه ۲", "grade": "11", "grade_label": "یازدهم",
        "subject": "هندسه", "source_file": "11-geometry-111213.pdf",
        "pdf_filename": "new_books/riazi/11-geometry-111213.pdf", "chunk_id_prefix": "gmt11",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "calculus_11", "book": "حسابان ۱", "grade": "11", "grade_label": "یازدهم",
        "subject": "حسابان", "source_file": "11-calculus-111214.pdf",
        "pdf_filename": "new_books/riazi/11-calculus-111214.pdf", "chunk_id_prefix": "clc11",
        "printed_offset": None,
        "chapters": [],
    },
    {
        "book_id": "statistics_probability_11", "book": "آمار و احتمال", "grade": "11", "grade_label": "یازدهم",
        "subject": "آمار و احتمال", "source_file": "11-statistics-probability-111215.pdf",
        "pdf_filename": "new_books/riazi/11-statistics-probability-111215.pdf", "chunk_id_prefix": "stp11",
        "printed_offset": 6,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "physics_riazi_12", "book": "فیزیک ۳ (رشته ریاضی)", "grade": "12", "grade_label": "دوازدهم",
        "subject": "فیزیک", "source_file": "12-physics-112209.pdf",
        "pdf_filename": "new_books/riazi/12-physics-112209.pdf", "chunk_id_prefix": "phr12",
        "printed_offset": 10,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "geometry_12", "book": "هندسه ۳", "grade": "12", "grade_label": "دوازدهم",
        "subject": "هندسه", "source_file": "12-geometry-112213.pdf",
        "pdf_filename": "new_books/riazi/12-geometry-112213.pdf", "chunk_id_prefix": "gmt12",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "calculus_12", "book": "حسابان ۲", "grade": "12", "grade_label": "دوازدهم",
        "subject": "حسابان", "source_file": "12-calculus-112214.pdf",
        "pdf_filename": "new_books/riazi/12-calculus-112214.pdf", "chunk_id_prefix": "clc12",
        "printed_offset": None,
        "chapters": [],
    },
    {
        "book_id": "discrete_math_12", "book": "ریاضیات گسسته", "grade": "12", "grade_label": "دوازدهم",
        "subject": "ریاضیات گسسته", "source_file": "12-discrete-math-112215.pdf",
        "pdf_filename": "new_books/riazi/12-discrete-math-112215.pdf", "chunk_id_prefix": "dsc12",
        "printed_offset": 8,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "literary_sciences_10", "book": "علوم و فنون ادبی ۱", "grade": "10", "grade_label": "دهم",
        "subject": "علوم و فنون ادبی", "source_file": "10-literary-sciences-110203.pdf",
        "pdf_filename": "new_books/ensani/10-literary-sciences-110203.pdf", "chunk_id_prefix": "lit10",
        "printed_offset": None,
        "chapters": [],
    },
    {
        "book_id": "religion_ensani_10", "book": "دین و زندگی (۱) (رشته انسانی)", "grade": "10", "grade_label": "دهم",
        "subject": "دین و زندگی", "source_file": "10-religion-110205.pdf",
        "pdf_filename": "new_books/ensani/10-religion-110205.pdf", "chunk_id_prefix": "rle10",
        "printed_offset": 10,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [  # hand-verified 2026-10-15 from the printed فهرست (the extractor got it wrong)
            {"chapter": "1", "title": "درس اول: هدف زندگی", "page_start": 2, "page_end": 11},
            {"chapter": "2", "title": "درس دوم: قدرت پرواز", "page_start": 12, "page_end": 21},
            {"chapter": "3", "title": "درس سوم: خود حقیقی", "page_start": 22, "page_end": 28},
            {"chapter": "4", "title": "درس چهارم: چیستی مرگ", "page_start": 29, "page_end": 37},
            {"chapter": "5", "title": "درس پنجم: چگونگی مرگ", "page_start": 38, "page_end": 45},
            {"chapter": "6", "title": "درس ششم: آیندهٔ روشن", "page_start": 46, "page_end": 54},
            {"chapter": "7", "title": "درس هفتم: منزلگاه بعد", "page_start": 55, "page_end": 66},
            {"chapter": "8", "title": "درس هشتم: فرجام کار", "page_start": 67, "page_end": 79},
            {"chapter": "9", "title": "درس نهم: آهنگ سفر", "page_start": 80, "page_end": 92},
            {"chapter": "10", "title": "درس دهم: اعتماد بر او", "page_start": 93, "page_end": 98},
            {"chapter": "11", "title": "درس یازدهم: یاری از دو یار عزیز", "page_start": 99, "page_end": 113},
            {"chapter": "12", "title": "درس دوازدهم: فضیلت آراستگی", "page_start": 114, "page_end": 126},
            {"chapter": "13", "title": "درس سیزدهم: پیام پوشیدگی", "page_start": 127, "page_end": 999},
        ],
    },
    {
        "book_id": "arabic_ensani_10", "book": "عربی ۱ (رشته انسانی)", "grade": "10", "grade_label": "دهم",
        "subject": "عربی", "source_file": "10-arabic-110207.pdf",
        "pdf_filename": "new_books/ensani/10-arabic-110207.pdf", "chunk_id_prefix": "are10",
        "printed_offset": 12,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "math_statistics_10", "book": "ریاضی و آمار ۱", "grade": "10", "grade_label": "دهم",
        "subject": "ریاضی و آمار", "source_file": "10-math-statistics-110212.pdf",
        "pdf_filename": "new_books/ensani/10-math-statistics-110212.pdf", "chunk_id_prefix": "mst10",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [  # hand-verified 2026-10-15 from the printed فهرست (the extractor got it wrong)
            {"chapter": "1", "title": "معادلهٔ درجهٔ دوم", "page_start": 9, "page_end": 38},
            {"chapter": "2", "title": "تابع", "page_start": 39, "page_end": 70},
            {"chapter": "3", "title": "کار با داده‌های آماری", "page_start": 71, "page_end": 98},
            {"chapter": "4", "title": "نمایش داده‌ها", "page_start": 99, "page_end": 999},
        ],
    },
    {
        "book_id": "history_10", "book": "تاریخ ۱ (ایران و جهان باستان)", "grade": "10", "grade_label": "دهم",
        "subject": "تاریخ", "source_file": "10-history-110219.pdf",
        "pdf_filename": "new_books/ensani/10-history-110219.pdf", "chunk_id_prefix": "hst10",
        "printed_offset": 10,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "sociology_10", "book": "جامعه‌شناسی ۱", "grade": "10", "grade_label": "دهم",
        "subject": "جامعه‌شناسی", "source_file": "10-sociology-110220.pdf",
        "pdf_filename": "new_books/ensani/10-sociology-110220.pdf", "chunk_id_prefix": "soc10",
        "printed_offset": 8,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "economics_10", "book": "اقتصاد", "grade": "10", "grade_label": "دهم",
        "subject": "اقتصاد", "source_file": "10-economics-110221.pdf",
        "pdf_filename": "new_books/ensani/10-economics-110221.pdf", "chunk_id_prefix": "eco10",
        "printed_offset": 8,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "logic_10", "book": "منطق", "grade": "10", "grade_label": "دهم",
        "subject": "منطق", "source_file": "10-logic-110223.pdf",
        "pdf_filename": "new_books/ensani/10-logic-110223.pdf", "chunk_id_prefix": "lgc10",
        "printed_offset": 10,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "literary_sciences_11", "book": "علوم و فنون ادبی ۲", "grade": "11", "grade_label": "یازدهم",
        "subject": "علوم و فنون ادبی", "source_file": "11-literary-sciences-111203.pdf",
        "pdf_filename": "new_books/ensani/11-literary-sciences-111203.pdf", "chunk_id_prefix": "lit11",
        "printed_offset": None,
        "chapters": [],
    },
    {
        "book_id": "religion_ensani_11", "book": "دین و زندگی (۲) (رشته انسانی)", "grade": "11", "grade_label": "یازدهم",
        "subject": "دین و زندگی", "source_file": "11-religion-111205.pdf",
        "pdf_filename": "new_books/ensani/11-religion-111205.pdf", "chunk_id_prefix": "rle11",
        "printed_offset": 8,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "arabic_ensani_11", "book": "عربی ۲ (رشته انسانی)", "grade": "11", "grade_label": "یازدهم",
        "subject": "عربی", "source_file": "11-arabic-111207.pdf",
        "pdf_filename": "new_books/ensani/11-arabic-111207.pdf", "chunk_id_prefix": "are11",
        "printed_offset": 10,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "math_statistics_11", "book": "ریاضی و آمار ۲", "grade": "11", "grade_label": "یازدهم",
        "subject": "ریاضی و آمار", "source_file": "11-math-statistics-111212.pdf",
        "pdf_filename": "new_books/ensani/11-math-statistics-111212.pdf", "chunk_id_prefix": "mst11",
        "printed_offset": 8,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "geography_11", "book": "جغرافیا ۲ (جغرافیای ناحیه‌ای)", "grade": "11", "grade_label": "یازدهم",
        "subject": "جغرافیا", "source_file": "11-geography-111218.pdf",
        "pdf_filename": "new_books/ensani/11-geography-111218.pdf", "chunk_id_prefix": "gph11",
        "printed_offset": None,
        "chapters": [  # hand-verified 2026-10-15 from the printed فهرست (the extractor got it wrong)
            {"chapter": "1", "title": "ناحیه چیست؟", "page_start": 1, "page_end": 18},
            {"chapter": "2", "title": "نواحی طبیعی", "page_start": 19, "page_end": 66},
            {"chapter": "3", "title": "نواحی انسانی", "page_start": 67, "page_end": 114},
            {"chapter": "4", "title": "نواحی سیاسی", "page_start": 115, "page_end": 999},
        ],
    },
    {
        "book_id": "history_11", "book": "تاریخ ۲", "grade": "11", "grade_label": "یازدهم",
        "subject": "تاریخ", "source_file": "11-history-111219.pdf",
        "pdf_filename": "new_books/ensani/11-history-111219.pdf", "chunk_id_prefix": "hst11",
        "printed_offset": 10,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "sociology_11", "book": "جامعه‌شناسی ۲", "grade": "11", "grade_label": "یازدهم",
        "subject": "جامعه‌شناسی", "source_file": "11-sociology-111222.pdf",
        "pdf_filename": "new_books/ensani/11-sociology-111222.pdf", "chunk_id_prefix": "soc11",
        "printed_offset": 8,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "psychology_11", "book": "روان‌شناسی", "grade": "11", "grade_label": "یازدهم",
        "subject": "روان‌شناسی", "source_file": "11-psychology-111224.pdf",
        "pdf_filename": "new_books/ensani/11-psychology-111224.pdf", "chunk_id_prefix": "psy11",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "philosophy_11", "book": "فلسفه ۱", "grade": "11", "grade_label": "یازدهم",
        "subject": "فلسفه", "source_file": "11-philosophy-111226.pdf",
        "pdf_filename": "new_books/ensani/11-philosophy-111226.pdf", "chunk_id_prefix": "phl11",
        "printed_offset": 6,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "literary_sciences_12", "book": "علوم و فنون ادبی ۳", "grade": "12", "grade_label": "دوازدهم",
        "subject": "علوم و فنون ادبی", "source_file": "12-literary-sciences-112203.pdf",
        "pdf_filename": "new_books/ensani/12-literary-sciences-112203.pdf", "chunk_id_prefix": "lit12",
        "printed_offset": None,
        "chapters": [],
    },
    {
        "book_id": "religion_ensani_12", "book": "دین و زندگی (۳) (رشته انسانی)", "grade": "12", "grade_label": "دوازدهم",
        "subject": "دین و زندگی", "source_file": "12-religion-112205.pdf",
        "pdf_filename": "new_books/ensani/12-religion-112205.pdf", "chunk_id_prefix": "rle12",
        "printed_offset": 6,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "arabic_ensani_12", "book": "عربی ۳ (رشته انسانی)", "grade": "12", "grade_label": "دوازدهم",
        "subject": "عربی", "source_file": "12-arabic-112207.pdf",
        "pdf_filename": "new_books/ensani/12-arabic-112207.pdf", "chunk_id_prefix": "are12",
        "printed_offset": 12,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "math_statistics_12", "book": "ریاضی و آمار ۳", "grade": "12", "grade_label": "دوازدهم",
        "subject": "ریاضی و آمار", "source_file": "12-math-statistics-112212.pdf",
        "pdf_filename": "new_books/ensani/12-math-statistics-112212.pdf", "chunk_id_prefix": "mst12",
        "printed_offset": 6,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "geography_12", "book": "جغرافیا ۳ (کاربردی)", "grade": "12", "grade_label": "دوازدهم",
        "subject": "جغرافیا", "source_file": "12-geography-112218.pdf",
        "pdf_filename": "new_books/ensani/12-geography-112218.pdf", "chunk_id_prefix": "gph12",
        "printed_offset": None,
        "chapters": [],
    },
    {
        "book_id": "history_12", "book": "تاریخ ۳ (ایران و جهان معاصر)", "grade": "12", "grade_label": "دوازدهم",
        "subject": "تاریخ", "source_file": "12-history-112219.pdf",
        "pdf_filename": "new_books/ensani/12-history-112219.pdf", "chunk_id_prefix": "hst12",
        "printed_offset": 10,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "sociology_12", "book": "جامعه‌شناسی ۳", "grade": "12", "grade_label": "دوازدهم",
        "subject": "جامعه‌شناسی", "source_file": "12-sociology-112222.pdf",
        "pdf_filename": "new_books/ensani/12-sociology-112222.pdf", "chunk_id_prefix": "soc12",
        "printed_offset": 8,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "cultural_analysis_12", "book": "تحلیل فرهنگی", "grade": "12", "grade_label": "دوازدهم",
        "subject": "تحلیل فرهنگی", "source_file": "12-cultural-analysis-112223.pdf",
        "pdf_filename": "new_books/ensani/12-cultural-analysis-112223.pdf", "chunk_id_prefix": "cul12",
        "printed_offset": 0,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
    {
        "book_id": "philosophy_12", "book": "فلسفه ۲", "grade": "12", "grade_label": "دوازدهم",
        "subject": "فلسفه", "source_file": "12-philosophy-112226.pdf",
        "pdf_filename": "new_books/ensani/12-philosophy-112226.pdf", "chunk_id_prefix": "phl12",
        "printed_offset": 6,  # detected 2026-10-18: PDF footer page numbers agree with chunk text
        "chapters": [],
    },
]

# The رشته (major) that studies each book, from the official 1405-1406 catalogue
# (chap.sch.ir › متوسطه نظری › <رشته> › <پایه>). A book missing here is studied
# by every رشته. Retrieval narrows a learner to their own رشته's books
# (ai.config.grades.grade_scope); without this, a تجربی learner asking about
# فیزیک ۳ would be answered from the ریاضی edition, which teaches more.
MAJORS = ("riazi", "tajrobi", "ensani")
_RT = ("riazi", "tajrobi")
BOOK_MAJORS = {
    # shared by ریاضی and تجربی only
    "shimi_10": _RT, "shimi_11": _RT, "shimi_12": _RT, "riazi_10": _RT,
    "arabic_10": _RT, "arabic_11": _RT, "arabic_12": _RT,
    "religion_10": _RT, "religion_11": _RT, "religion_12": _RT,
    "lab_10": _RT, "lab_11": _RT, "geology_11": _RT,
    "contemporary_history_11": _RT, "social_identity_12": _RT,
    # تجربی only
    "riazi_11": ("tajrobi",), "riazi_12": ("tajrobi",), "riazi_12_komak": ("tajrobi",),
    "physics_10": ("tajrobi",), "physics_11": ("tajrobi",), "physics_12": ("tajrobi",),
    "biology_10": ("tajrobi",), "biology_11": ("tajrobi",), "biology_12": ("tajrobi",),
    # ریاضی only
    **{b: ("riazi",) for b in (
        "physics_riazi_10", "physics_riazi_11", "physics_riazi_12",
        "geometry_10", "geometry_11", "geometry_12", "calculus_11", "calculus_12",
        "statistics_probability_11", "discrete_math_12")},
    # انسانی only
    **{b: ("ensani",) for b in (
        "literary_sciences_10", "literary_sciences_11", "literary_sciences_12",
        "religion_ensani_10", "religion_ensani_11", "religion_ensani_12",
        "arabic_ensani_10", "arabic_ensani_11", "arabic_ensani_12",
        "math_statistics_10", "math_statistics_11", "math_statistics_12",
        "history_10", "history_11", "history_12",
        "sociology_10", "sociology_11", "sociology_12",
        "geography_11", "geography_12", "economics_10", "logic_10",
        "psychology_11", "philosophy_11", "philosophy_12", "cultural_analysis_12")},
}

_BOOK_KEYS = ("book_id", "book", "grade", "grade_label", "subject", "source_file")


def _stamp_majors(b):
    """Every book carries `majors`: the رشته that study it (see BOOK_MAJORS)."""
    b.setdefault("majors", BOOK_MAJORS.get(b.get("book_id"), MAJORS))
    return b


def _stamp_authority(b):
    """Fill source-authority metadata so every chunk can be traced to its source.

    All books currently in BOOKS_META are original official textbooks, so they get
    the official defaults. A future supplementary / teacher-help (komakdars) book
    would OVERRIDE these in its own BOOKS_META entry, e.g.
    ``"source_kind": "supplementary", "is_official": False, "authority_rank": 40``.
    """
    b.setdefault("source_kind", "official_textbook")
    b.setdefault("authority_rank", 100)
    b.setdefault("is_official", True)
    b.setdefault("canonical_book_id", b.get("book_id", ""))
    # PRD I-03: a supplementary book can never be published as official. Two
    # گاج guides shipped that way (RAG-004) with a `#must be false` comment next
    # to the wrong value, so the rule is enforced here, where every book passes,
    # rather than trusted to review.
    if b["source_kind"] == "supplementary" and b["is_official"] is not False:
        raise ValueError(
            f"{b.get('book_id')}: source_kind='supplementary' requires is_official=False")
    return b


def book_pdf_path(book_meta):
    """Absolute path to a book's PDF inside ai/books/. Tries pdf_filename, then the
    basename of source_file. Returns the best candidate even if missing (callers
    check existence and report honestly)."""
    for name in (book_meta.get("pdf_filename"),
                 _os.path.basename(book_meta.get("source_file") or "")):
        if name:
            p = _os.path.join(BOOKS_DIR, name)
            if _os.path.exists(p):
                return p
    # fall back to the first candidate (so the error message is meaningful)
    name = book_meta.get("pdf_filename") or _os.path.basename(
        book_meta.get("source_file") or "book.pdf")
    return _os.path.join(BOOKS_DIR, name)


_EXTRACTED_CHAPTERS_PATH = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                         "chapters_extracted.json")
_extracted_chapters_cache = None


def get_extracted_chapters():
    """Chapters read out of each book's own printed فهرست by
    ``ai/cli/extract_chapters.py``, keyed by book_id.

    Kept in a sidecar JSON rather than inlined above so machine-extracted
    structure stays visibly separate from the hand-verified entries in this
    file -- easy to review, re-run, or drop wholesale. Missing file is normal
    (nothing has been extracted yet)."""
    global _extracted_chapters_cache
    if _extracted_chapters_cache is None:
        try:
            with open(_EXTRACTED_CHAPTERS_PATH, encoding="utf-8") as f:
                _extracted_chapters_cache = _json.load(f)
        except (OSError, ValueError):
            _extracted_chapters_cache = {}
    return _extracted_chapters_cache


def _merge_extracted_chapters(b):
    """Fill in chapters for a book that has none. A hand-verified list in
    BOOKS_META always wins -- extraction only ever fills a gap, it never
    overrides a chapter list a human already checked."""
    if b.get("chapters"):
        return b
    entry = get_extracted_chapters().get(b.get("book_id"))
    if entry and entry.get("chapters"):
        b["chapters"] = [dict(c) for c in entry["chapters"]]
        b["chapters_source"] = "extracted"
    return b


def get_books_meta():
    """All configured books. Backward-compatible: if BOOKS_META is absent/empty,
    wrap the single BOOK_META so single-book setups keep working unchanged.

    Reads the live ``ai.config.BOOKS_META`` attribute (not this module's local) so
    that overriding the registry at runtime -- e.g. ``ai.config.BOOKS_META = []`` to
    simulate a single-book setup -- is honoured."""
    import ai.config as _cfg
    books = getattr(_cfg, "BOOKS_META", None)
    if not books:
        return [_merge_extracted_chapters(_stamp_majors(_stamp_authority(dict(BOOK_META))))]
    return [_merge_extracted_chapters(_stamp_majors(_stamp_authority(dict(b)))) for b in books]


def get_book_meta(book_id=None, book=None, grade=None):
    """Find a book by book_id, display name, or grade (first match wins).
    Falls back to the primary BOOK_META when nothing matches/was requested."""
    books = get_books_meta()
    for b in books:
        if book_id is not None and b.get("book_id") == book_id:
            return b
    for b in books:
        if book is not None and b.get("book") == book:
            return b
    for b in books:
        if grade is not None and str(b.get("grade")) == str(grade):
            return b
    # default: the configured primary book if present, else first
    for b in books:
        if b.get("book_id") == BOOK_META.get("book_id"):
            return b
    return books[0] if books else dict(BOOK_META)


def get_available_subjects():
    """Distinct subjects across configured books (order-preserving)."""
    seen, out = set(), []
    for b in get_books_meta():
        s = b.get("subject")
        if s and s not in seen:
            seen.add(s); out.append(s)
    return out
