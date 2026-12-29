#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Neutral initial photo reading and strict same-subject question filtering."""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from backend.app.models.auth import User

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه", "\u200c": " "})

_EXPLICIT_NUM_RE = re.compile(
    r"(?:فقط\s*)?(?:سؤال|سوال|تمرین|پرسش|شماره)\s*(?:شماره\s*)?(\d+)"
)


@dataclass(frozen=True)
class PhotoQuestion:
    id: str
    number: str
    text: str
    subject: str
    unclear: bool = False


@dataclass(frozen=True)
class PhotoReading:
    kind: str
    reading: str
    subject: str
    grade_hint: str
    topics: List[str] = field(default_factory=list)
    questions: List[PhotoQuestion] = field(default_factory=list)
    verbatim: List[str] = field(default_factory=list)
    query: str = ""
    unclear: List[str] = field(default_factory=list)
    raw: Dict = field(default_factory=dict)


def _fold(value: Optional[str]) -> str:
    return " ".join(str(value or "").translate(_FOLD).strip().lower().split())


def _canonical_number(raw: Optional[str]) -> str:
    translated = str(raw or "").translate(_DIGITS)
    match = re.search(r"\d+", translated)
    if not match:
        return ""
    return match.group(0).lstrip("0") or "0"


def _canonical_subject(raw: Optional[str]) -> str:
    token = _fold(raw)
    if not token:
        return ""
    try:
        from backend.app.services.primary.access import normalize_primary_subject
        prim = normalize_primary_subject(token)
        if prim:
            return prim
    except Exception:  # noqa: BLE001
        pass
    try:
        import ai.config as CFG
        rec = CFG.get_subject_record(raw)
        if rec:
            return _fold(rec.get("subject_en") or rec.get("subject"))
    except Exception:  # noqa: BLE001
        pass
    return token


def extract_requested_numbers(caption: str) -> List[str]:
    """Extract explicitly requested question numbers (Persian/Arabic/Latin digits)."""
    folded = _fold(str(caption or "").translate(_DIGITS))
    if not folded:
        return []
    out: List[str] = []
    for match in _EXPLICIT_NUM_RE.finditer(folded):
        num = match.group(1).lstrip("0") or "0"
        if num not in out:
            out.append(num)
    return out


def parse_photo_reading(raw: Optional[dict]) -> PhotoReading:
    """Normalize new and legacy vision payloads into a ``PhotoReading``.

    Supports:
    - New per-question entries with ``id``, ``number``/``num``, ``text``,
      ``subject``, ``unclear``.
    - Legacy entries with ``num``, ``summary``, ``topic``.
    - Single-question photos with an empty ``questions`` list.
    """
    data = dict(raw or {})
    default_subject = str(data.get("subject") or "").strip()
    unclear_items = [str(u).strip() for u in (data.get("unclear") or []) if str(u).strip()]
    unclear_nums = {_canonical_number(u) for u in unclear_items if _canonical_number(u)}
    unclear_folded = {_fold(u) for u in unclear_items}

    questions: List[PhotoQuestion] = []
    raw_questions = data.get("questions") or []
    for idx, item in enumerate(raw_questions, start=1):
        if not isinstance(item, dict):
            continue
        number = str(item.get("number") or item.get("num") or "").strip()
        text = str(item.get("text") or item.get("summary") or "").strip()
        if not text:
            text = str(item.get("topic") or "").strip()
        if not number and not text:
            continue
        qid = str(item.get("id") or f"q-{idx}").strip() or f"q-{idx}"
        subj = str(item.get("subject") or default_subject or "").strip()
        item_unclear = item.get("unclear")
        if isinstance(item_unclear, bool):
            is_unclear = item_unclear
        else:
            canon_n = _canonical_number(number)
            is_unclear = bool(
                (canon_n and canon_n in unclear_nums)
                or (number and _fold(number) in unclear_folded)
            )
        questions.append(
            PhotoQuestion(
                id=qid,
                number=number or str(idx),
                text=text,
                subject=subj,
                unclear=is_unclear,
            )
        )

    reading_text = str(data.get("reading") or "").strip()
    if not questions and reading_text:
        questions.append(
            PhotoQuestion(
                id="q-1",
                number="۱",
                text=reading_text,
                subject=default_subject,
                unclear=bool(data.get("kind") == "unreadable"),
            )
        )

    return PhotoReading(
        kind=str(data.get("kind") or "other"),
        reading=reading_text,
        subject=default_subject,
        grade_hint=str(data.get("grade_hint") or "").strip(),
        topics=[str(t).strip() for t in (data.get("topics") or []) if str(t).strip()],
        questions=questions,
        verbatim=[str(v) for v in (data.get("verbatim") or []) if str(v).strip()],
        query=str(data.get("query") or "").strip(),
        unclear=unclear_items,
        raw=data,
    )


def read_for_routing(
    user: Optional[User],
    attachment,
    caption: str = "",
    *,
    reading_service=None,
) -> PhotoReading:
    """Read an uploaded photo once before subject selection (V1 or Primary V2)."""
    if reading_service is None:
        from backend.app.services.image_reading_service import ImageReadingService
        reading_service = ImageReadingService()
    raw = reading_service.read_neutral(user, attachment, user_text=caption or "")
    return parse_photo_reading(raw)


def select_questions(
    reading: PhotoReading,
    caption: str,
    subject: str,
) -> List[PhotoQuestion]:
    """Filter extracted photo questions for the target ``subject``.

    1. Explicit question numbers in ``caption`` (Persian, Arabic-Indic, Latin
       digits) are applied FIRST.
    2. Then only questions whose subject matches ``subject`` are kept. If an
       explicitly requested number belongs to a different subject, this returns
       ``[]`` — NEVER substituting another question and NEVER leaking text from
       an out-of-subject question.
    3. Original order and string ``number`` are preserved.
    """
    if reading is None or not reading.questions:
        return []
    target_canon = _canonical_subject(subject)
    if not target_canon:
        return []

    requested = extract_requested_numbers(caption)
    candidates = list(reading.questions)
    if requested:
        req_set = set(requested)
        candidates = [
            q for q in candidates if _canonical_number(q.number) in req_set
        ]
        if not candidates:
            return []

    selected: List[PhotoQuestion] = []
    for q in candidates:
        q_subj = _canonical_subject(q.subject or reading.subject)
        if not q_subj or q_subj != target_canon:
            continue
        selected.append(q)
    return selected
