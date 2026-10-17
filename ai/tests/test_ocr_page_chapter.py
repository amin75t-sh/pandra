#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OCR splice tools must stamp chapters exactly like ingestion and re-stamping do.

Otherwise one book ends up with two conventions: pages OCR'd later get a chapter
from a guessed offset (or "" for front matter), while the rest of the book says
"unknown" / "front_matter" -- and chapter-pinned retrieval splits on it."""
from ai.cli.ocr_decorative_font_pages import _chapter_for_page

CHAPTERS = [{"chapter": "1", "title": "سلامت", "page_start": 10, "page_end": 20},
            {"chapter": "2", "title": "تغذیه", "page_start": 21, "page_end": 30}]


def test_verified_offset_maps_pdf_page_to_chapter():
    bm = {"printed_offset": 6, "chapters": CHAPTERS}
    assert _chapter_for_page(bm, 28) == ("2", "تغذیه")      # printed 22


def test_unknown_offset_is_never_treated_as_zero():
    """`printed_offset or 0` would stamp pdf page 15 as chapter 1."""
    bm = {"printed_offset": None, "chapters": CHAPTERS}
    assert _chapter_for_page(bm, 15) == ("unknown", "")


def test_front_matter_is_labelled_like_ingestion():
    bm = {"printed_offset": 6, "chapters": CHAPTERS}
    assert _chapter_for_page(bm, 8) == ("front_matter", "")  # printed 2


# ---- recitation-safe OCR: strip cutting, stream parsing, verification ---------
from ai.cli.ocr_decorative_font_pages import _find_cuts, _verify_ocr


def test_cuts_land_in_blank_rows_never_through_a_text_line():
    """Fixed-position cuts with overlap slice a line in half: the model then
    guesses the missing half and duplicates the overlap at the seam."""
    ink = [False] * 400
    for top in (20, 110, 205, 300):            # four text lines, 40 rows tall
        for r in range(top, top + 40):
            ink[r] = True
    cuts = _find_cuts(ink, strips=4)
    assert len(cuts) == 3
    assert all(not ink[c] for c in cuts)       # every cut is in whitespace
    assert cuts == sorted(cuts)


def test_content_filter_finish_is_reported_not_swallowed(monkeypatch):
    """The provider's recitation filter stops mid-page with finish_reason
    'content_filter'; returning that partial text as a successful OCR silently
    deletes the rest of the page from the corpus."""
    import pytest
    import ai.rag.clients as clients
    lines = ['data: {"choices":[{"delta":{"content":"آیا می‌دانید"}}]}',
             'data: {"choices":[{"delta":{},"finish_reason":"content_filter"}]}',
             "data: [DONE]"]

    class Stream:
        def __iter__(self):
            return iter((l + "\n").encode("utf-8") for l in lines)
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False
    monkeypatch.setattr(clients.urllib.request, "urlopen", lambda req, timeout=None: Stream())

    with pytest.raises(clients.StreamIncomplete) as err:
        clients.ocr_image("AAAA", "prompt", model="m", attempts=1)
    assert err.value.reason == "content_filter"


# A page like the real ones: a clean paragraph plus a letter-spaced side box.
CLEAN = ("فشار خون در طول روز ثابت نیست و تحت تاثیر عوامل مختلفی از جمله وضعیت بدن "
         "فعالیت مغز فعالیت گوارشی فعالیت عضلانی تحریکات عصبی دمای محیط میزان صدا")
SPACED_BOX = "ا ز ه ر د ه د ا ن ش آ م و ز ت ق ر ی ب ا ً ی ک ن ف ر"
DAMAGED_PAGE = CLEAN + " " + SPACED_BOX
FULL_OCR = CLEAN + "\n\nآیا می‌دانید؟!\nاز هر ده دانش‌آموز تقریباً یک نفر"


def test_complete_transcription_passes():
    ok, recall, ratio = _verify_ocr(DAMAGED_PAGE, FULL_OCR)
    assert ok and recall == 1.0


def test_reordered_columns_still_pass():
    """Two-column and diagram pages come out of pdfplumber in a different
    reading order than the OCR; an order-sensitive check rejected correct pages."""
    reordered = "آیا می‌دانید؟!\nاز هر ده دانش‌آموز تقریباً یک نفر\n\n" + CLEAN
    assert _verify_ocr(DAMAGED_PAGE, reordered)[0]


def test_truncated_transcription_is_rejected():
    ok, recall, ratio = _verify_ocr(DAMAGED_PAGE, "فشار خون در طول روز")
    assert not ok and ratio < 0.85


def test_fabricated_page_is_rejected_even_at_plausible_length():
    """A gateway route that dropped the image returned a fluent, full-length page
    about a different lesson with finish_reason=stop."""
    fabricated = ("خداوند متعال انسان را از میان تمام موجودات برگزید و ویژگی های منحصربه فردی "
                  "به او عطا کرد یکی از مهم ترین این ویژگی ها خلاقیت است یعنی توانایی ایجاد چیزی نو")
    ok, recall, ratio = _verify_ocr(DAMAGED_PAGE, fabricated)
    assert not ok and recall < 0.5


def test_page_without_enough_clean_text_is_not_verifiable():
    """With no trustworthy words to check against, accepting would be a guess."""
    assert not _verify_ocr(SPACED_BOX, "از هر ده دانش‌آموز تقریباً یک نفر")[0]

from ai.cli.ocr_decorative_font_pages import _splice


def test_page_whose_ocr_failed_keeps_its_old_chunks():
    """Dropping every *requested* page instead of every *replaced* page deletes a
    page from the corpus whenever its OCR fails or is rejected by verification."""
    existing = [{"id": "old-p5", "page_start": 5}, {"id": "old-p6", "page_start": 6},
                {"id": "old-p7", "page_start": 7}]
    new = [{"id": "df-p5-0", "page_start": 5}]            # p6 was requested but failed
    ids = [r["id"] for r in _splice(existing, new)]
    assert ids == ["df-p5-0", "old-p6", "old-p7"]


def test_digit_variants_are_not_counted_as_missing_words():
    """The text layer writes Arabic-Indic digits (٠٠٠), the OCR Persian ones (۰۰۰);
    both sit in U+06xx, so a letters-only word pattern must exclude digits or a
    correct page full of statistics is rejected."""
    ref = CLEAN + " حداقل ١٠,٠٠٠,٠٠٠ نفر سیگاری ٩٠٠ نخ"
    ocr = CLEAN + " حداقل ۱۰,۰۰۰,۰۰۰ نفر سیگاری ۹۰۰ نخ"
    ok, recall, ratio = _verify_ocr(ref, ocr)
    assert ok and recall == 1.0


from ai.cli.ocr_decorative_font_pages import _clean_strip_text

# verbatim lines the OCR model wrote about textless photo strips (health_12,
# human_environment_11) -- none of this is on the page
MODEL_COMMENTARY = [
    "تصویر متن ندارد. فقط گیره کاغذ و لبه کاغذ خالی دارد.",
    "تصویر متن ندارد. فقط عدد «۴» وجود دارد. کاربر خواسته شماره صفحه نوشته نشود.",
    'عکس متن خوانا ندارد. فقط چند حرف نامشخص (مانند "g") بالاش گوشه چپ دیده می‌شود.',
    "تصویر متنی ندارد. فقط سه عکس و چند خط‌چین دیده می‌شود.",
    "تصویر خالی. متنی وجود ندارد.",
    "تصویر متنی ندارد. فقط پل و آسمان غبارآلود دارد.",
]


def test_model_commentary_about_textless_strips_is_removed():
    page = "درس ۳ هوا، نَفَسِ زندگی\n\n" + "\n\n".join(MODEL_COMMENTARY)
    assert _clean_strip_text(page) == "درس ۳ هوا، نَفَسِ زندگی"


def test_real_captions_and_prose_mentioning_images_are_kept():
    text = ("شکل ۱۲ـ ورود آلاینده‌ها به آب\n"
            "تصویر ۳ــ چرخهٔ آب در طبیعت\n"
            "در تصویر زیر منابع آلودگی آب‌ها کدام‌اند؟")
    assert _clean_strip_text(text) == text


def test_quranic_verse_matches_despite_detached_harakat():
    """The text layer splits harakat off their letters («ِفِی», «ِمن»); the OCR
    attaches them. Harakat are marks, not letters -- comparing them rejected
    every page that quotes a verse."""
    ref = CLEAN + " وَ ِمن آیاتِ ِه اَن یُر ِسلَ ال ّر یاح ُمبَ ّشرات سورهٔ روم"
    ocr = CLEAN + " وَ مِنْ آياتِهِ أَنْ يُرْسِلَ الرِّياحَ مُبَشِّراتٍ سورۀ روم"
    ok, recall, ratio = _verify_ocr(ref, ocr)
    assert ok, (recall, ratio)
