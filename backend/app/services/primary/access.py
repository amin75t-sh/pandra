#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Primary V2 access control, capabilities and server-side scope resolution."""
from pathlib import Path
from typing import Dict, List, Optional

from backend.app.config import settings as _default_settings
from backend.app.errors import APIError
from ai.primary.paths import PRIMARY_OUTPUT_ROOT
from ai.primary.release import open_release
from ai.primary.scope import Scope

PRIMARY_GRADE_WORDS = {
    "سوم": "3", "سومین": "3", "3": "3", "۳": "3",
    "چهارم": "4", "چهارمین": "4", "4": "4", "۴": "4",
    "پنجم": "5", "پنجمین": "5", "5": "5", "۵": "5",
    "ششم": "6", "ششمین": "6", "6": "6", "۶": "6",
}

GRADE_LABELS = {"3": "سوم", "4": "چهارم", "5": "پنجم", "6": "ششم"}
PRIMARY_GRADES = ("3", "4", "5", "6")

SUBJECT_SUFFIX = {
    "quran": "01", "gifts": "02", "farsi": "03", "writing": "04",
    "math": "05", "science": "06", "social_studies": "07",
    "thinking_research": "12", "work_technology": "17",
}
SUBJECT_LABELS = {
    "quran": "آموزش قرآن", "gifts": "هدیه‌های آسمان", "farsi": "فارسی",
    "writing": "نگارش", "math": "ریاضی", "science": "علوم تجربی",
    "social_studies": "مطالعات اجتماعی", "thinking_research": "تفکر و پژوهش",
    "work_technology": "کار و فناوری",
}
SUBJECT_ALIASES = {
    "آموزش قرآن": "quran", "قرآن": "quran", "quran": "quran",
    "هدیه‌های آسمان": "gifts", "هدیه های آسمان": "gifts", "هدیه‌هاي آسمان": "gifts",
    "هدیه": "gifts", "gifts": "gifts",
    "فارسی": "farsi", "farsi": "farsi",
    "نگارش": "writing", "نگارش فارسی": "writing", "writing": "writing",
    "ریاضی": "math", "math": "math",
    "علوم تجربی": "science", "علوم": "science", "science": "science",
    "مطالعات اجتماعی": "social_studies", "مطالعات": "social_studies",
    "social_studies": "social_studies",
    "تفکر و پژوهش": "thinking_research", "تفکر": "thinking_research",
    "thinking_research": "thinking_research",
    "کار و فناوری": "work_technology", "work_technology": "work_technology",
}

_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه", "‌": " "})


class PrimaryDomainError(APIError):
    """Separate domain error for primary access/source problems.

    Never results in a fallback to V1 and never charges a learner.
    """

    def __init__(self, code: str, status_code: int, message: str):
        super().__init__(status_code, code, message)


def _fold(value) -> str:
    return " ".join(str(value or "").translate(_FOLD).split())


def normalize_primary_grade(raw) -> Optional[str]:
    """«سوم» / «پایه چهارم» / "5" -> ASCII "3".."6"; high-school/other -> None."""
    if raw is None:
        return None
    text = _fold(raw)
    for prefix in ("پایه", "کلاس"):
        if text.startswith(prefix + " "):
            text = text[len(prefix):].strip()
    # a bare phrase like «چهارم دبستان» is accepted; «دهم»/«یازدهم» excluded
    words = text.split()
    if len(words) >= 2 and words[-1] in ("دبستان", "ابتدایی", "ابتدایی‌"):
        text = " ".join(words[:-1])
    if text in ("دهم", "یازدهم", "دوازدهم", "10", "11", "12"):
        return None
    return PRIMARY_GRADE_WORDS.get(text)


def normalize_primary_subject(raw) -> Optional[str]:
    """Resolve a primary subject label/id even inside a phrase like «ریاضی ۳ دبستان».

    Deliberately ignores any digits/grade words in the phrase: the grade always
    comes from the authenticated learner's profile, never from free text.
    """
    if raw is None:
        return None
    text = _fold(raw)
    if not text:
        return None
    # exact id first
    if text in SUBJECT_LABELS:
        return text
    for alias in sorted(SUBJECT_ALIASES, key=len, reverse=True):
        if alias in text:
            return SUBJECT_ALIASES[alias]
    return None


def primary_grade_of(user) -> Optional[str]:
    if user is None:
        return None
    return normalize_primary_grade(getattr(user, "grade", None))


def _csv(value) -> List[str]:
    if value is None:
        return []
    return [part.strip() for part in str(value).split(",") if part.strip()]


def configured_grades(settings_obj) -> List[str]:
    grades: List[str] = []
    for token in _csv(getattr(settings_obj, "PRIMARY_V2_GRADES", "")):
        grade = normalize_primary_grade(token)
        if grade and grade not in grades:
            grades.append(grade)
    return [g for g in PRIMARY_GRADES if g in grades]


def user_allowed(user, settings_obj) -> bool:
    if user is None or not getattr(user, "id", None):
        return False
    ids = _csv(getattr(settings_obj, "PRIMARY_V2_USER_IDS", ""))
    if not ids:
        return False
    if "*" in ids:
        return True
    return str(user.id) in ids


def _release_root(settings_obj) -> Optional[Path]:
    override = getattr(settings_obj, "PRIMARY_V2_OUTPUT_ROOT", "") or ""
    return Path(override) if str(override).strip() else None


def probe_primary_release(settings_obj=None, release_loader=None):
    """Return ``(release, failed)`` distinguishing unconfigured from load failure."""
    s = settings_obj or _default_settings
    if not getattr(s, "PRIMARY_V2_ENABLED", False):
        return None, False
    release_id = str(getattr(s, "PRIMARY_V2_RELEASE", "") or "").strip()
    if not release_id:
        return None, False
    root = _release_root(s)
    if release_loader is not None:
        try:
            release = release_loader(release_id, root)
        except Exception:  # noqa: BLE001
            return None, True
        return (release, False) if release is not None else (None, True)
    try:
        release = open_release(release_id, root=root)
    except Exception:  # noqa: BLE001
        return None, True
    return (release, False) if release is not None else (None, True)


def load_primary_release(settings_obj=None, release_loader=None):
    """Open the configured sealed release, or None when unavailable."""
    release, _ = probe_primary_release(settings_obj=settings_obj, release_loader=release_loader)
    return release


def grade_has_ready_book(release, grade: str) -> bool:
    """True when at least one subject book for `grade` is ready in `release`."""
    if release is None or grade not in PRIMARY_GRADES:
        return False
    try:
        return any(subject_ready(release, grade, subj) for subj in SUBJECT_SUFFIX)
    except Exception:  # noqa: BLE001
        return False


def ready_grades(release) -> List[str]:
    if release is None:
        return []
    grades = set()
    for book_id in release.books() or []:
        code = str(book_id)
        if code.startswith("primary_1405_"):
            code = code.rsplit("_", 1)[-1]
        if len(code) == 3 and code[0] in PRIMARY_GRADES:
            grades.add(code[0])
    return [g for g in PRIMARY_GRADES if g in grades]


def book_id_for(grade: str, subject_id: str) -> str:
    suffix = SUBJECT_SUFFIX[subject_id]
    return f"primary_1405_{grade}{suffix}"


def subject_ready(release, grade: str, subject_id: str) -> bool:
    if release is None or grade not in PRIMARY_GRADES or subject_id not in SUBJECT_SUFFIX:
        return False
    book_id = book_id_for(grade, subject_id)
    if book_id not in (release.books() or []):
        return False
    return subject_id in (release.manifest.get("collections") or {})


def capabilities(user, *, settings_obj=None, release_loader=None) -> Dict:
    """Effective capabilities for an authenticated learner (server is authority)."""
    s = settings_obj or _default_settings
    enabled = bool(getattr(s, "PRIMARY_V2_ENABLED", False))
    allowed = user_allowed(user, s)
    grades: List[str] = []
    release = None
    if enabled and allowed:
        configured = configured_grades(s)
        if configured:
            release = load_primary_release(s, release_loader)
            if release is not None:
                ready = set(ready_grades(release))
                grades = [g for g in configured if g in ready]
    user_grade = primary_grade_of(user)
    active = bool(enabled and allowed and user_grade and user_grade in grades)
    learning = bool(active and getattr(s, "PRIMARY_V2_LEARNING_ENABLED", False))
    return {
        "primary_grades": grades,
        "primary_active": active,
        "primary_learning": learning,
    }


def resolve_scope(user, subject: str, *, settings_obj=None,
                  release_loader=None) -> Optional[Scope]:
    """Resolve a Primary V2 retrieval scope for a primary learner.

    Returns None only for a non-primary (V1) profile. A primary learner with a
    disabled feature or missing source gets a separate PrimaryDomainError.
    """
    s = settings_obj or _default_settings
    user_grade = primary_grade_of(user)
    if user_grade is None:
        return None  # V1 / high-school / unknown profile: leave V1 untouched
    if not getattr(s, "PRIMARY_V2_ENABLED", False):
        raise PrimaryDomainError(
            "PRIMARY_DISABLED", 403,
            "قابلیت پایه‌های دبستان در حال حاضر فعال نیست.")
    if not user_allowed(user, s):
        raise PrimaryDomainError(
            "PRIMARY_NOT_ALLOWED", 403,
            "دسترسی به محتوای دبستان برای این حساب فعال نیست.")
    configured = configured_grades(s)
    if user_grade not in configured:
        raise PrimaryDomainError(
            "PRIMARY_GRADE_DISABLED", 403,
            "پایه تحصیلی شما در حال حاضر پشتیبانی نمی‌شود.")
    release = load_primary_release(s, release_loader)
    if release is None:
        raise PrimaryDomainError(
            "PRIMARY_RELEASE_UNAVAILABLE", 503,
            "نسخه محتوای دبستان در دسترس نیست.")
    subject_id = normalize_primary_subject(subject)
    if subject_id is None:
        raise PrimaryDomainError(
            "PRIMARY_SUBJECT_UNSUPPORTED", 400,
            "این درس در پایه‌های دبستان وجود ندارد.")
    if not subject_ready(release, user_grade, subject_id):
        raise PrimaryDomainError(
            "PRIMARY_SOURCE_UNAVAILABLE", 404,
            "کتاب این درس برای پایه شما هنوز آماده نیست.")
    return Scope(
        grade=user_grade,
        book_id=book_id_for(user_grade, subject_id),
        subject_id=subject_id,
        release_id=release.release_id,
    )
