"""Prepare personal Bazaar offers for 6–8 Dey 1405. No sending or scheduling.

Run as python -m backend.scripts.dey_exam_offers for an aggregate preview.
--issue-count N requires a matching, reviewed count. Replays keep the cohort.
The notes marker identifies the batch without exporting numbers or codes.
"""
import argparse
import re
import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, text

from backend.app.config import settings
from backend.app.database import SessionLocal
from backend.app.models.billing import DiscountCode

TEHRAN = ZoneInfo("Asia/Tehran")
START = datetime(2026, 12, 27, 18, tzinfo=TEHRAN).astimezone(timezone.utc).replace(tzinfo=None)
END = START + timedelta(hours=48)
BATCH = "dey-1405-high-06"
GRADES = "اول دوم سوم چهارم پنجم ششم هفتم هشتم نهم دهم یازدهم دوازدهم".split()
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def grade_number(grade):
    label = (grade or "").strip().removeprefix("پایه ").removesuffix(" دبستان")
    if label in GRADES:
        return GRADES.index(label) + 1
    return int(label) if label.isdecimal() else 0


def segment(grade):
    number = grade_number(grade)
    if 1 <= number <= 6:
        return "primary"
    if 7 <= number <= 9:
        return "middle"
    if 10 <= number <= 12:
        return "high"
    return "unknown"


DRAFTS = {
    "primary": (
        "هوش مصنوعی پاندرا از امروز برای دانش‌آموزان دبستانی هم فعاله!\n\n"
        "از یادگیری درس‌ها و حل تمرین گرفته تا آزمون و برنامه‌ریزی، "
        "پاندرا توی تمام مسیر درس خوندن همراهته.\n\n"
        "به مناسبت اضافه‌شدن مقطع دبستان، یه هدیه ویژه برات داریم!\n\n"
        "{percent}٪ تخفیف برای شروع!"
    ),
    "middle": (
        "پاندرا حالا برای دانش‌آموزان متوسطه اول هم فعاله!\n\n"
        "آموزش دقیقاً مطابق کتاب‌های درسی، نه کمتر، نه بیشتر! "
        "از یادگیری مفاهیم و رفع اشکال تا تمرین و آمادگی برای امتحان، پاندرا قدم‌به‌قدم همراهته.\n\n"
        "به مناسبت اضافه‌شدن این مقطع، {percent}٪ تخفیف هدیه بگیر!"
    ),
    "high": (
        "می‌دونیم روزهای امتحان چقدر می‌تونه پراسترس باشه!\n\n"
        "پاندرا کنارته تا با آموزش دقیق و مطابق کتاب‌های درسی، مفاهیم رو بهتر یاد بگیری "
        "و با آمادگی بیشتری سر جلسه امتحان حاضر بشی.\n\n"
        "برای اینکه این روزها با خیال راحت‌تری درس بخونی، یه هدیه برات داریم!\n\n"
        "{percent}٪ تخفیف ویژه امتحانات دی‌ماه"
    ),
}


def draft(value, code, *, school="high"):
    percent = {25: "۲۵", 35: "۳۵"}[value]
    return (
        f"{DRAFTS[school].format(percent=percent)}\nبا کد {code}\n\n"
        "فقط ۲ روز فرصت داری! از کدت استفاده کنی"
    )


def audience(db, now):
    # Rank by a recent unfinished Bazaar checkout, then by distinct study
    # days and usage. Never read lesson contents, messages or phone numbers.
    rows = db.execute(text("""
        WITH activity AS (
            SELECT user_id, count(distinct day) AS days, sum(count) AS uses
            FROM usage_counters WHERE day BETWEEN :first_day AND :today AND count > 0
            GROUP BY user_id
        ), pending AS (
            SELECT DISTINCT user_id FROM payments
            WHERE gateway='bazaar' AND status='pending' AND created_at >= :since
        )
        SELECT u.id, u.grade, p.user_id IS NOT NULL AS pending, coalesce(a.days,0) AS days,
            (u.is_active AND NOT coalesce(u.is_admin,false) AND u.admin_role IS NULL
             AND coalesce(s.smart_reminders,true)
             AND lower(coalesce(u.display_name,'')) NOT LIKE '%test%'
             AND coalesce(u.display_name,'') NOT LIKE '%تست%'
             AND NOT EXISTS (SELECT 1 FROM payments b WHERE b.user_id=u.id AND
                 b.status='paid' AND coalesce(b.verified_at,b.created_at) >= :since)
             AND NOT EXISTS (SELECT 1 FROM subscriptions sub WHERE sub.user_id=u.id
                 AND sub.status='active' AND sub.ends_at > :now)) AS eligible
        FROM users u LEFT JOIN activity a ON a.user_id=u.id
        LEFT JOIN pending p ON p.user_id=u.id LEFT JOIN user_settings s ON s.user_id=u.id
        ORDER BY pending DESC, coalesce(a.days,0) DESC, coalesce(a.uses,0) DESC, u.id
    """), params(now, db.get_bind().dialect.name)).all()
    groups = Counter(segment(row.grade) for row in rows)
    return groups, [r for r in rows if r.eligible and segment(r.grade) == "high"]


def params(now, dialect):
    today = now.replace(tzinfo=timezone.utc).astimezone(TEHRAN).date()
    bounds = dict(first_day=today - timedelta(days=29), today=today,
                  since=now - timedelta(days=30), now=now)
    if dialect == "sqlite":
        return {key: str(value) for key, value in bounds.items()}
    return bounds


def verify(codes, count):
    if (count < 10 or Counter(c.value for c in codes) != {25: count-10, 35: 10}
            or len({c.user_id for c in codes}) != count
            or len({c.code for c in codes}) != count):
        raise ValueError("Unexpected cohort or discount split")
    for c in codes:
        if not (c.user_id and c.notes == BATCH and c.kind == "percent" and c.is_active
                and c.valid_from == START and c.valid_to == END
                and c.max_uses == c.max_uses_per_user == 1
                and re.fullmatch(r"[A-Z2-9]{8}", c.code)):
            raise ValueError("Invalid personal offer")


def batch(db):
    return db.scalars(select(DiscountCode).where(DiscountCode.notes == BATCH)).all()


def special_candidates(rows):
    return [r for r in rows if grade_number(r.grade) == 12 and (r.pending or r.days)][:10]


def issue(db, rows, expected, now):
    existing = batch(db)
    if existing:
        verify(existing, expected)
        return existing
    if len(rows) != expected or expected < 10 or now >= START:
        raise ValueError("Review audience size or start time")
    special = {r.id for r in special_candidates(rows)}
    if len(special) != 10:
        raise ValueError("Insufficient eligible grade 12 users")
    for row in rows:
        value = 35 if row.id in special else 25
        db.add(DiscountCode(
            code="".join(secrets.choice(ALPHABET) for _ in range(8)),
            title_fa=f"امتحانات دی ۱۴۰۵ دبیرستان | {value}٪", notes=BATCH,
            user_id=row.id, kind="percent", value=value, max_uses=1,
            max_uses_per_user=1, valid_from=START, valid_to=END, is_active=True,
        ))
    db.flush()
    codes = batch(db)
    verify(codes, expected)
    return codes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue-count", type=int)
    args = parser.parse_args()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with SessionLocal() as db:
        if args.issue_count is not None:
            if not settings.DISCOUNT_CODES_ENABLED or not settings.BAZAAR_DISCOUNT_KEY:
                raise ValueError("Bazaar discounts unavailable")
            if db.get_bind().dialect.name == "sqlite":
                db.execute(text("BEGIN IMMEDIATE"))
            else:
                db.execute(text("LOCK TABLE discount_codes IN SHARE ROW EXCLUSIVE MODE"))
        groups, rows = audience(db, now)
        print("Profiles", dict(groups), "eligible high", len(rows),
              "by grade", dict(Counter(r.grade for r in rows)))
        candidates = special_candidates(rows)
        print("Grade 12 candidates", sum(r.pending for r in candidates), "unfinished checkouts",
              sum(not r.pending for r in candidates), "usage only")
        for school in DRAFTS:
            for value in ((25, 35) if school == "high" else (25,)):
                message = draft(value, "XXXXXXXX", school=school)
                print(school, len(message), "characters", message)
        if args.issue_count is not None:
            codes = issue(db, rows, args.issue_count, now)
        else:
            codes = batch(db)
        if codes:
            verify(codes, len(codes))
        totals = Counter(c.value for c in codes)
        if args.issue_count is not None:
            db.commit()
        print("Stored", dict(totals))


if __name__ == "__main__":
    main()
