"""Subject registry for the tutor chat scope selector.

The canonical subject list lives in ``ai/config/subjects.py`` (the RAG stack's
source of truth). We deliberately do NOT import ``ai/`` here — ``server/`` keeps
its self-contained rule (see ``corpus.py`` for the same pattern) — so this is a
small static copy, intersected at request time with what the local corpus
actually has indexed.

A subject is only offered as ``available=True`` when at least one book/chunk in
the corpus belongs to it, so the selector never lets a student pick a subject
with no content behind it.
"""
from __future__ import annotations

from .corpus import get_corpus

# Persian label, English id. Order = display order in the selector.
SUBJECTS: list[tuple[str, str]] = [
    ("شیمی", "chemistry"),
    ("فیزیک", "physics"),
    ("ریاضی", "math"),
    ("عربی", "arabic"),
    ("زیست‌شناسی", "biology"),
]

_BY_LABEL = {fa: en for fa, en in SUBJECTS}


def available_subjects() -> list[dict]:
    """Subjects with an ``available`` flag reflecting corpus content.

    Returns ``[{subject, subject_en, available}]`` in display order. A subject
    is available iff the corpus has at least one book of that subject. When the
    corpus is absent (fresh checkout), everything is marked unavailable — the
    UI then greys out all chips rather than offering empty chats.
    """
    corpus = get_corpus()
    present: set[str] = set()
    for meta in corpus.books.values():
        subj = meta.get("subject")
        if subj:
            present.add(subj)
    return [
        {"subject": fa, "subject_en": en, "available": fa in present}
        for fa, en in SUBJECTS
    ]


def is_known_subject(token: str | None) -> bool:
    """True if ``token`` is a known subject label or english id. Does NOT check
    availability — use ``available_subjects`` for that. Used to 400 on bogus
    POST bodies before touching the DB."""
    if not token:
        return False
    t = str(token).strip()
    if t in _BY_LABEL:
        return True
    tL = t.lower()
    return any(tL == en for _, en in SUBJECTS)


def normalize_subject(token: str) -> str:
    """Resolve any subject token (english id or Persian label) to its Persian
    label. Raises ``ValueError`` for an unknown subject so the route can map it
    to a 400. The Persian label is what we store on ChatSession.subject."""
    t = (token or "").strip()
    if t in _BY_LABEL:
        return t
    tL = t.lower()
    for fa, en in SUBJECTS:
        if tL == en:
            return fa
    raise ValueError(f"unknown subject: {token!r}")
