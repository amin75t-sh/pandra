"""Idempotent dev seed: give each new user a starter roadmap + notifications so
the screens aren't empty on first login. Safe to re-run (checks for existence).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Notification, Roadmap, RoadmapStep, User

_SEED_FLAG = "seeded_v1"


def _has_seed(db: Session, user: User) -> bool:
    """Treat the existence of any roadmap as 'already seeded'."""
    return db.execute(select(Roadmap).where(Roadmap.user_id == user.id).limit(1)).scalars().first() is not None


def seed_user(db: Session, user: User) -> None:
    """Create a starter roadmap + notifications for a new user (once)."""
    if _has_seed(db, user):
        return

    rm = Roadmap(
        user_id=user.id,
        title="فیزیک — فصل ۳: دینامیک",
        subtitle="کتاب فیزیک ۲ · ۵ مرحله",
        goal_title="آمادگی فصل ۳ دینامیک",
        source_book="کتاب فیزیک ۲",
        source_kind="seeded",
        state="active",
        kicker="ساخته‌شده در گفتگو · ۳ روز پیش",
    )
    db.add(rm)
    db.flush()
    steps = [
        (1, "قوانین نیوتن", "مفاهیم پایهٔ دینامیک", "done", 40, 60, False),
        (2, "تست‌های پایه", "۶ تست از ۱۰ حل شده", "active", 25, 40, False),
        (3, "آزمون هوشمند", "سنجش تطبیقی نقاط ضعف", "locked", 15, 50, False),
        (4, "مرور نقاط ضعف", "تمرین هدفمند روی خطاها", "locked", 30, 45, False),
        (5, "آزمون نهایی", "جمع‌بندی و آمادگی کامل", "locked", 45, 80, True),
    ]
    for order, title, meta, state, minutes, xp, reward in steps:
        db.add(
            RoadmapStep(
                roadmap_id=rm.id,
                order=order,
                title=title,
                meta=meta,
                state=state,
                progress=60 if state == "active" else (100 if state == "done" else 0),
                minutes=minutes,
                xp=xp,
                reward=reward,
            )
        )

    for text, when in [
        ("الان بهترین زمان برای مرور تابع ترکیبیه. دیروز توی این مبحث ۳ اشتباه داشتی.", "اکنون"),
        ("فقط ۱۵ دقیقه مطالعه امروز باقی مونده تا روند پیوسته حفظ بشه.", "۱۰ دقیقه پیش"),
        ("آزمون هوشمند جدید برای شما آماده است. برو و نقاط ضعفت رو بهتر بشناس.", "۱ ساعت پیش"),
    ]:
        db.add(Notification(user_id=user.id, text=text, when_label=when))

    db.commit()
