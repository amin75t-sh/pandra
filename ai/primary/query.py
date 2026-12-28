#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic query understanding for primary textbooks.

Separates exact structural intent (page/section/exercise) from grade/subject
mentions. Numbers in fractions («۳ هفتم»), chapter ordinals («فصل ششم») and
exercise ordinals («سؤال چهارم») must never be mistaken for a grade.
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه", "ى": "ی"})

ORDINALS: Dict[str, int] = {
    "اول": 1, "یکم": 1, "دوم": 2, "دومین": 2, "سوم": 3, "سومین": 3,
    "چهارم": 4, "چهارمین": 4, "پنجم": 5, "پنجمین": 5, "ششم": 6, "ششمین": 6,
    "هفتم": 7, "هفتمین": 7, "هشتم": 8, "هشتمین": 8, "نهم": 9, "نهمین": 9,
    "دهم": 10, "دهمین": 10, "یازدهم": 11, "یازدهمین": 11,
    "دوازدهم": 12, "دوازدهمین": 12, "سیزدهم": 13, "چهاردهم": 14,
    "پانزدهم": 15, "شانزدهم": 16, "هفدهم": 17, "هجدهم": 18,
    "نوزدهم": 19, "بیستم": 20,
}
CARDINALS: Dict[str, int] = {
    "یک": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7,
    "هشت": 8, "نه": 9, "ده": 10, "یازده": 11, "دوازده": 12, "سیزده": 13,
    "چهارده": 14, "پانزده": 15, "شانزده": 16, "هفده": 17, "هجده": 18,
    "نوزده": 19, "بیست": 20,
}
GRADE_WORDS = {
    "سوم": "3", "چهارم": "4", "پنجم": "5", "ششم": "6",
    "دهم": "10", "یازدهم": "11", "دوازدهم": "12",
}
PRIMARY_GRADE_WORDS = {"سوم": "3", "چهارم": "4", "پنجم": "5", "ششم": "6"}

SUBJECT_KEYWORDS = {
    "ریاضی": "math",
    "فارسی": "farsi",
    "نگارش": "writing",
    "علوم تجربی": "science",
    "علوم": "science",
    "مطالعات اجتماعی": "social_studies",
    "مطالعات": "social_studies",
    "اجتماعی": "social_studies",
    "آموزش قرآن": "quran",
    "قرآن": "quran",
    "هدیه‌های آسمان": "gifts",
    "هدیه های آسمان": "gifts",
    "هدیه": "gifts",
    "تفکر و پژوهش": "thinking_research",
    "تفکر": "thinking_research",
    "کار و فناوری": "work_technology",
}

SECTIONS = (
    "ایستگاه فکر", "فرهنگ نوشتن", "مرور فصل", "کار در کلاس", "تمرین",
    "فعالیت", "آزمایش", "کاوشگری", "مثال", "بخوان و حفظ کن", "شعر",
    "پرسش و پاسخ", "خود را بیازمایید", "داستان", "واژه‌ها", "واژه",
    "درک مطلب", "دانش زبانی", "پیام", "پروژه", "مفهوم", "فهمیدیم",
    "با هم بیندیشیم", "سخنی با والدین", "فکر کنید",
)

_NUMBER_TOKEN = r"(?:[0-9]{1,2}|" + "|".join(
    sorted(list(ORDINALS) + list(CARDINALS), key=len, reverse=True)) + r")"
_EXERCISE_RE = re.compile(
    r"(?:تمرین|سؤال|سوال|پرسش|فعالیت|شماره|مورد|جزء|بند)\s*(?:شمارهٔ?\s*)?"
    r"(" + _NUMBER_TOKEN + r")(?![\u0600-\u06FF])")
_CHAPTER_RE = re.compile(r"(?:فصل)\s*(" + _NUMBER_TOKEN + r")")
_LESSON_RE = re.compile(r"(?:درس)\s*(" + _NUMBER_TOKEN + r")(?![\u0600-\u06FF])")
_OUTLINE_EXCLUDED_RES = tuple(re.compile(p) for p in (
    r"فصل[\u200c\s-]*(?:های|ها|هاي)\s+سال",
    r"فصول\s+سال",
    r"تغییر\s+فصل",
    r"پیدایش\s+فصل",
    r"(?:^|\s)(?:بهار|تابستان|پاییز|زمستان|گردش\s+زمین)(?=\s|$|[؟?،,.!])",
    r"فهرست\s+(?:مواد|وسایل|ابزار)",
))
_OUTLINE_EXPLICIT_RES = tuple(re.compile(p) for p in (
    r"(?:^|\s)فهرست(?=\s|$|[؟?،,.!])",
    r"(?:کل|همه|تمام)\s+(?:ی\s+)?(?:فصل|درس)",
    r"(?:اسم|نام|لیست|عنوان)\s*(?:کل\s*)?(?:فصل|درس)",
    r"چند\s*(?:تا\s*)?(?:فصل|درس)",
))
_OUTLINE_PLURAL_RES = tuple(re.compile(p) for p in (
    r"(?:^|\s)فصل[\u200c\s-]*(?:ها|های|هایی|هاش|هاشون|هاي)(?=\s|$|[؟?،,.!])",
    r"(?:^|\s)درس[\u200c\s-]*(?:ها|های|هایی|هاش|هاشون|هاي)(?=\s|$|[؟?،,.!])",
))
_OUTLINE_CUE_RE = re.compile(
    r"(?:^|\s)(?:بده|بگو|بنویس|چیه|چیست|چیا|چیاست|کدام|کدوم|داری|داره|دارد|"
    r"کتاب|فهرست|لیست|اسم|نام|عنوان|کل|همه|تمام|چند|شامل)(?=\s|$|[؟?،,.!])"
)
_PAGE_RE = re.compile(r"(?:pdf|پی\s*دی\s*اف)\s*(?:صفحه\s*)?([0-9]{1,4})")
_PAGE_FA_RE = re.compile(r"(?:صفحه|صفحهٔ|صفحه‌ی|ص)\s*[:\-]?\s*([0-9]{1,4})")
_SUBJECT_GRADE_RE = re.compile(
    r"(" + "|".join(sorted(SUBJECT_KEYWORDS, key=len, reverse=True)) + r")"
    r"\s*(?:پایه|کلاس)?\s*(?:[:\-]?\s*)(سوم|چهارم|پنجم|ششم|[3-6])(?!\d)")
_GRADE_PREFIX_RE = re.compile(
    r"(?:پایه|کلاس)\s*(?:[:\-]?\s*)(سوم|چهارم|پنجم|ششم|[3-6])(?!\d)")
_GRADE_SUFFIX_RE = re.compile(r"(سوم|چهارم|پنجم|ششم)\s*(?:دبستان|ابتدایی)")
_HIGH_SCHOOL_RE = re.compile(
    r"(?:(?:پایه|کلاس)\s*(دهم|یازدهم|دوازدهم|10|11|12)(?!\d))"
    r"|(?:(?:دهم|یازدهم|دوازدهم)\s*دبیرستان)")
_FRACTION_RE = re.compile(
    r"[0-9]+\s*(?:سوم|چهارم|پنجم|ششم|هفتم|هشتم|نهم|دهم|یازدهم|دوازدهم)")
_EXERCISE_NUMBER_SPAN_RE = re.compile(
    r"(?:تمرین|سؤال|سوال|پرسش|فعالیت|شماره|مورد|جزء|بند|فصل|درس)\s*(?:شمارهٔ?\s*)?"
    r"(?:[0-9]{1,2}|" + "|".join(
        sorted(list(ORDINALS) + list(CARDINALS), key=len, reverse=True)) + r")")


@dataclass
class QueryIntent:
    raw: str
    normalized: str
    page: Optional[int] = None
    page_kind: str = "printed"          # "printed" | "pdf"
    exercise_no: Optional[str] = None
    section: Optional[str] = None
    chapter_no: Optional[int] = None
    lesson_no: Optional[int] = None
    is_outline: bool = False
    grade_mentioned: Optional[str] = None
    subject_mentioned: Optional[str] = None
    is_fraction: bool = False
    masked: str = ""

    @property
    def is_exact(self) -> bool:
        return self.page is not None or self.exercise_no is not None

    def to_dict(self):
        return dict(vars(self))


def normalize_digits(text: str) -> str:
    return str(text or "").translate(_FA_DIGITS)


def fold_text(text: str) -> str:
    text = normalize_digits(text).translate(_FOLD)
    text = text.replace("کالس", "کلاس")
    text = re.sub(r"\s+", " ", text).strip()
    # Common primary-school typo: «فضل اول» means «فصل اول».
    return re.sub(r"(^|\s)فضل(?=\s|$)", r"\1فصل", text)


def _number_value(token: str) -> Optional[int]:
    token = token.strip()
    if re.fullmatch(r"[0-9]{1,3}", token):
        return int(token)
    if token in ORDINALS:
        return ORDINALS[token]
    if token in CARDINALS:
        return CARDINALS[token]
    return None


def _grade_token(token: str) -> Optional[str]:
    token = token.strip()
    if token in PRIMARY_GRADE_WORDS:
        return PRIMARY_GRADE_WORDS[token]
    if re.fullmatch(r"[3-6]", token):
        return token
    return None


def parse_query(text: str) -> QueryIntent:
    """Parse an exact/topical query without guessing grades from numbers."""
    raw = str(text or "")
    normalized = fold_text(raw)
    intent = QueryIntent(raw=raw, normalized=normalized)

    # page number (explicit PDF page wins over printed page)
    m_pdf = _PAGE_RE.search(normalized)
    m_printed = _PAGE_FA_RE.search(normalized)
    if m_pdf:
        intent.page = int(m_pdf.group(1))
        intent.page_kind = "pdf"
    elif m_printed:
        intent.page = int(m_printed.group(1))
        intent.page_kind = "printed"

    # exercise number (ordinal/cardinal/digit)
    m_ex = _EXERCISE_RE.search(normalized)
    if m_ex:
        value = _number_value(m_ex.group(1))
        if value is not None:
            intent.exercise_no = str(value)

    # chapter / lesson number (kept for context, never used as a grade)
    m_ch = _CHAPTER_RE.search(normalized)
    if m_ch:
        intent.chapter_no = _number_value(m_ch.group(1))
    m_ls = _LESSON_RE.search(normalized)
    if m_ls:
        intent.lesson_no = _number_value(m_ls.group(1))

    outline_text = normalized.replace("\u200c", " ")
    excluded_outline = any(rx.search(outline_text) for rx in _OUTLINE_EXCLUDED_RES)
    intent.is_outline = (
        not intent.is_exact
        and not excluded_outline
        and (
            any(rx.search(outline_text) for rx in _OUTLINE_EXPLICIT_RES)
            or (
                any(rx.search(outline_text) for rx in _OUTLINE_PLURAL_RES)
                and bool(_OUTLINE_CUE_RE.search(outline_text))
            )
        )
    )

    # section keyword: longest match wins
    for name in sorted(SECTIONS, key=len, reverse=True):
        if name in normalized:
            intent.section = name
            break

    # fraction detection: a number before an ordinal («۳ هفتم», «۳ چهارم»)
    fraction_spans = list(_FRACTION_RE.finditer(normalized))
    intent.is_fraction = bool(fraction_spans)

    # mask exercise/chapter/fraction mentions before looking for a grade
    masked = normalized
    for pattern in (_EXERCISE_NUMBER_SPAN_RE, _FRACTION_RE):
        masked = pattern.sub(lambda m: " " * len(m.group(0)), masked)
    intent.masked = masked

    # subject mention (longest keyword first)
    for keyword in sorted(SUBJECT_KEYWORDS, key=len, reverse=True):
        if keyword in masked:
            intent.subject_mentioned = SUBJECT_KEYWORDS[keyword]
            break

    # grade mention from primary patterns
    grade: Optional[str] = None
    m = _HIGH_SCHOOL_RE.search(masked)
    if m:
        token = m.group(1)
        if token in GRADE_WORDS:
            grade = GRADE_WORDS[token]
        elif token in ("10", "11", "12"):
            grade = token
        else:
            # the second alternation has no group 1
            word = re.search(r"(دهم|یازدهم|دوازدهم)", m.group(0))
            grade = GRADE_WORDS.get(word.group(1)) if word else None
    if grade is None:
        m = _GRADE_PREFIX_RE.search(masked)
        if m:
            grade = _grade_token(m.group(1))
    if grade is None:
        m = _GRADE_SUFFIX_RE.search(masked)
        if m:
            grade = _grade_token(m.group(1))
    if grade is None:
        m = _SUBJECT_GRADE_RE.search(masked)
        if m:
            grade = _grade_token(m.group(2))
    if grade is None:
        # a running subject+grade where the subject was not in our keyword map
        m = re.search(r"(?:ریاضی|فارسی|نگارش|علوم|مطالعات)\s*(?:پایه|کلاس)?\s*(سوم|چهارم|پنجم|ششم)", masked)
        if m:
            grade = _grade_token(m.group(1))
    intent.grade_mentioned = grade
    return intent
