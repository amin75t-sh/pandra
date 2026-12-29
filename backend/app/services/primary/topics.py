#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Canonical roadmap topics for primary chats.

A learner's words are a question, not a syllabus heading: «درباره چوب تو علوم
چی گفته؟» belongs to «درس ۵: گرما و ماده», and «فصل‌های کتابم چیه» is a
book-outline lookup with no single topic at all. Resolve the roadmap topic from
the grounded book units that answered the turn (their lesson/chapter in the
book outline), never from the raw message text.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Set, Tuple

from ai.primary.outline import outline_for_book
from backend.app.services.primary.access import (
    PRIMARY_GRADE_WORDS, SUBJECT_ALIASES, SUBJECT_LABELS)


def _outline_titles(release, book_id: str) -> Tuple[Dict[str, str], Dict[str, str]]:
    """(lesson_id -> title, chapter_id -> title) for one primary book."""
    lesson_titles: Dict[str, str] = {}
    chapter_titles: Dict[str, str] = {}
    try:
        outline = outline_for_book(release, book_id) or {}
    except Exception:  # noqa: BLE001 -- missing outline just means no title
        return lesson_titles, chapter_titles
    for lesson in outline.get("lessons") or []:
        lid = str(lesson.get("lesson_id") or "")
        title = str(lesson.get("title") or "").strip()
        if lid and title:
            lesson_titles[lid] = title
    for chapter in outline.get("chapters") or []:
        cid = str(chapter.get("chapter_id") or "")
        title = str(chapter.get("title") or "").strip()
        if cid and title:
            chapter_titles[cid] = title
        for lesson in chapter.get("lessons") or []:
            lid = str(lesson.get("lesson_id") or "")
            ltitle = str(lesson.get("title") or "").strip()
            if lid and ltitle:
                lesson_titles.setdefault(lid, ltitle)
    return lesson_titles, chapter_titles


def resolve_primary_topic(
    scope, sources: List[Dict], release
) -> Tuple[Optional[str], bool]:
    """Return (topic_title, meta_only) for a grounded primary answer.

    `topic_title` is the book's own lesson (preferred) or chapter title of the
    first grounded content unit. `meta_only` is True when the answer came only
    from book-outline rows (a «what are the chapters?» style lookup), which name
    no single topic and must not be turned into a roadmap suggestion.
    """
    if release is None:
        return None, False
    units = []
    outline_seen = False
    for source in sources or []:
        chunk_id = str((source or {}).get("chunk_id") or "")
        if not chunk_id:
            continue
        if chunk_id.startswith("outline:"):
            outline_seen = True
            continue
        unit = release.unit(chunk_id)
        if unit is not None:
            units.append(unit)
    if not units:
        return None, outline_seen

    lesson_titles, chapter_titles = _outline_titles(release, scope.book_id)
    for unit in units:
        lesson_id = getattr(unit, "lesson_id", None)
        if lesson_id and lesson_titles.get(str(lesson_id)):
            return lesson_titles[str(lesson_id)], False
        chapter_id = getattr(unit, "chapter_id", None)
        if chapter_id and chapter_titles.get(str(chapter_id)):
            return chapter_titles[str(chapter_id)], False
    return None, False


# ---- roadmap-topic-worthiness gate ----------------------------------------

_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه",
                       "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4",
                       "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9"})
_WORD_RE = re.compile(r"[\w\u0600-\u06ff]+", re.UNICODE)
_STRUCTURAL_RE = re.compile(
    r"(?:درس|فصل|بخش|صفحه|تمرین|فعالیت|آزمایش|پرسش|سوال|سؤال|شعر|بخوان|بند)"
    r"\s*(?:های)?\s*(?:شماره)?\s*"
    r"(?:[0-9]+|اول|دوم|سوم|چهارم|پنجم|ششم|هفتم|هشتم|نهم|دهم|یازدهم|دوازدهم"
    r"|اولی|دومی|آخر)")

_FILLER: Set[str] = {
    "این", "آن", "اون", "همین", "همون", "اینجا", "اونجا", "چیه", "چیست", "چی",
    "چیه؟", "چرا", "چطور", "چگونه", "کجا", "کی", "کدام", "چه", "چند", "رو", "را",
    "و", "در", "به", "از", "با", "برای", "تا", "که", "یه", "یک", "من", "تو",
    "او", "ما", "شما", "درباره", "مورد", "راجع", "راجب", "باره", "چیز", "چیزها",
    "بده", "بگو", "بگویم", "بگید", "بگی", "توضیح", "بفرست", "کن", "کنید", "کنم",
    "کمک", "لطفا", "ممنون", "مرسی", "سپاس", "سلام", "درود", "خوبی", "خوبید",
    "چطوری", "چطورید", "حال", "احوال", "کتاب", "کتابم", "کتابهای", "کتاب‌های",
    "کتابت", "های", "ای", "است", "هست", "هستش", "داره", "دارید", "بدید", "بزن",
    "شه", "شود", "بشه", "میشه", "می‌شه", "نمی‌شه", "لطفاً", "دیگه", "خیلی",
    "پایه", "کلاس", "اول", "دوم", "سوم", "چهارم", "پنجم", "ششم", "هفتم",
    "هشتم", "نهم", "دهم", "یازدهم", "دوازدهم", "ممنونم", "متشکرم", "تشکر",
    "آقا", "خانم", "معلم", "استاد", "عزیز", "بازی", "کنیم", "کنی", "هستی",
    "کیستی", "باشه", "بله", "نه", "خب", "اوکی", "قربونت", "دستت", "درد",
    "نکنه", "چیکار", "میکنی", "می‌کنی", "باشه", "باشد",
}
_PERSIAN_LETTER_RE = re.compile(r"[\u0621-\u06D3]")
for _word in list(PRIMARY_GRADE_WORDS) + list(PRIMARY_GRADE_WORDS.values()):
    _FILLER.add(str(_word))
for _mapping in (SUBJECT_ALIASES, SUBJECT_LABELS):
    for _key, _value in _mapping.items():
        for _part in (_key, _value):
            for _token in _WORD_RE.findall(str(_part).translate(_FOLD)
                                           .replace("\u200c", " ")):
                _FILLER.add(_token)


def _normalize(text: str) -> str:
    return " ".join(str(text or "").translate(_FOLD).replace("\u200c", " ")
                    .casefold().split())


_PUNCT = "؟?،,؛;:!.()[]{}«»\"'…-–"


def _tokens(text: str) -> List[str]:
    out = []
    for token in _WORD_RE.findall(_normalize(text)):
        token = token.strip(_PUNCT)
        if token:
            out.append(token)
    return out


def is_roadmap_topic_worthy(text: str) -> bool:
    """Whether a learner's message names a real topic worth a roadmap.

    Subject-only messages («فارسی ششم»), bare pronouns/questions («این چیه»)
    and greetings («سلام خوبی؟») must not become roadmap suggestions just
    because retrieval found some unit. Explicit lesson/chapter/page/exercise
    references count as specific even when the rest is filler.
    """
    normalized = _normalize(text)
    if not normalized:
        return False
    if _STRUCTURAL_RE.search(normalized):
        return True
    for token in _tokens(normalized):
        if len(token) <= 1 or token.isdigit():
            continue
        if token in _FILLER:
            continue
        # A meaningful topic token must be Persian text: Latin gibberish like
        # «xyzqwerty» is not a textbook topic even if dense retrieval matched.
        if not _PERSIAN_LETTER_RE.search(token):
            continue
        return True
    return False
