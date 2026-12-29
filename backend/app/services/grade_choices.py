#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Server-authoritative grade choices (1..12) and idempotent interest registration."""
from typing import List

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.config import settings as _default_settings
from backend.app.errors import APIError
from backend.app.models.auth import User
from backend.app.models.grade_interest import GradeInterest
from backend.app.schemas.auth import GradeChoice
from backend.app.services.primary.access import (
    configured_grades,
    grade_has_ready_book,
    probe_primary_release,
    user_allowed,
)

ALL_GRADE_LABELS = {
    1: "اول",
    2: "دوم",
    3: "سوم",
    4: "چهارم",
    5: "پنجم",
    6: "ششم",
    7: "هفتم",
    8: "هشتم",
    9: "نهم",
    10: "دهم",
    11: "یازدهم",
    12: "دوازدهم",
}


def grade_choices(
    user: User,
    *,
    settings_obj=None,
    release_loader=None,
) -> List[GradeChoice]:
    """Return the 1..12 grade catalog with effective availability for `user`.

    High-school grades (10..12) are always available and require a field.
    Primary grades (3..6) require flag + user allowlist + configured grade +
    loaded sealed release + at least one ready book; a broken/missing release
    for an otherwise permitted/configured primary grade yields ``retry`` so the
    UI never conflates an outage with lack of access.
    """
    s = settings_obj or _default_settings
    enabled = bool(getattr(s, "PRIMARY_V2_ENABLED", False))
    allowed = user_allowed(user, s) if enabled else False
    configured = set(configured_grades(s)) if (enabled and allowed) else set()

    release = None
    release_failed = False
    if enabled and allowed and configured:
        release, release_failed = probe_primary_release(s, release_loader)

    choices: List[GradeChoice] = []
    for grade in range(1, 13):
        if grade in (10, 11, 12):
            state = "available"
            requires_field = True
        elif grade in (3, 4, 5, 6):
            requires_field = False
            g_str = str(grade)
            if not (enabled and allowed and g_str in configured):
                state = "interest"
            elif release_failed:
                state = "retry"
            elif release is not None and grade_has_ready_book(release, g_str):
                state = "available"
            else:
                state = "interest"
        else:
            state = "interest"
            requires_field = False
        choices.append(
            GradeChoice(
                grade=grade,
                label=ALL_GRADE_LABELS[grade],
                state=state,
                requires_field=requires_field,
            )
        )
    return choices


def register_interest(
    db: Session,
    user: User,
    grade: int,
    *,
    settings_obj=None,
    release_loader=None,
) -> bool:
    """Idempotently record interest in an unavailable grade without altering profile,
    credits, SMS consent, or allowlists."""
    if not isinstance(grade, int) or isinstance(grade, bool) or not (1 <= grade <= 12):
        raise APIError(422, "INVALID_GRADE", "پایه تحصیلی نامعتبر است.")

    choices = grade_choices(
        user, settings_obj=settings_obj, release_loader=release_loader
    )
    choice = next(c for c in choices if c.grade == grade)
    if choice.state == "available":
        raise APIError(400, "GRADE_ALREADY_AVAILABLE", "این پایه همین الان فعال است.")
    if choice.state == "retry":
        raise APIError(
            409,
            "GRADE_TEMPORARILY_UNAVAILABLE",
            "وضعیت این پایه موقتاً در دسترس نیست. کمی بعد دوباره تلاش کنید.",
        )

    try:
        with db.begin_nested():
            db.add(GradeInterest(user_id=user.id, grade=grade))
            db.flush()
    except IntegrityError:
        pass
    db.commit()
    return True
