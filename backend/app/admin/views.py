#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The panel's data views.

Two rules shape this file.

*Read-only by default.* "Automatic CRUD" means every table is editable the
moment it is registered, and this schema has no Alembic and several derived
invariants nothing re-validates on write — XP totals against the `xp_events`
ledger, a learning session's scope against the corpus, roadmap JSON against the
node tree. A wrong value typed here would not raise; it would surface days later
as a learner seeing "محتوا در دسترس نیست". So a view is writable only where a
wrong value is recoverable by typing the right one back, which today means the
`users` flags and nothing else.

*Secrets never reach a template.* `otp_codes.code_hash` and
`auth_tokens.token_hash` are excluded from list, detail AND export rather than
merely left out of the list columns.
"""
from starlette.requests import Request
from starlette_admin import DropDown
from starlette_admin.contrib.sqla import ModelView

from backend.app.models import account, adaptive_learning, auth, daily_challenge
from backend.app.models import notification, progress, roadmaps, tutor, tutor_attachment

# Column name -> Persian label, applied to every view by `BaseView`. Column names
# repeat across the schema (`id`, `user_id`, `created_at`, `status`, ...), so one
# dict Persianizes most of every model's columns without a per-model table.
COLUMN_LABELS: dict[str, str] = {
    "id": "شناسه",
    "user_id": "کاربر",
    "owner_id": "مالک",
    "session_id": "نشست",
    "message_id": "پیام",
    "roadmap_id": "مسیر",
    "roadmap_node_id": "گره مسیر",
    "node_id": "گره",
    "node_key": "کلید گره",
    "lesson_id": "درس",
    "skill_id": "مهارت",
    "topic_id": "موضوع",
    "book_id": "کتاب",
    "chapter_id": "فصل",
    "attempt_id": "تلاش",
    "created_at": "تاریخ ایجاد",
    "updated_at": "آخرین تغییر",
    "started_at": "شروع",
    "ended_at": "پایان",
    "completed_at": "تکمیل",
    "resolved_at": "رسیدگی",
    "submitted_at": "ارسال",
    "expires_at": "انقضا",
    "consumed_at": "مصرف‌شده در",
    "earned_at": "کسب‌شده در",
    "last_login_at": "آخرین ورود",
    "phone": "شماره موبایل",
    "display_name": "نام نمایشی",
    "is_active": "فعال",
    "is_admin": "مدیر",
    "grade": "پایه",
    "field": "رشته",
    "level": "سطح",
    "status": "وضعیت",
    "type": "نوع",
    "kind": "گونه",
    "title": "عنوان",
    "subject": "درس",
    "subject_en": "درس (انگلیسی)",
    "text": "متن",
    "content": "محتوا",
    "author": "فرستنده",
    "role": "نقش",
    "answer": "پاسخ",
    "answers": "پاسخ‌ها",
    "questions": "پرسش‌ها",
    "score": "امتیاز",
    "scores": "امتیازها",
    "is_correct": "درست",
    "attempts": "تلاش‌ها",
    "attempt_number": "شمارهٔ تلاش",
    "version": "نسخه",
    "goal": "هدف",
    "topic": "موضوع",
    "description": "توضیح",
    "payload": "داده",
    "read": "خوانده‌شده",
    "error_code": "کد خطا",
    "model_name": "مدل",
    "mime": "نوع فایل",
    "bytes": "حجم (بایت)",
    "width": "عرض",
    "height": "ارتفاع",
    "sha256": "اثر انگشت فایل",
    "grounding_status": "استناد",
    "evidence": "شواهد",
    "answer_meta": "فراداده پاسخ",
    "next_actions": "اقدام‌های بعدی",
    "quiz": "آزمونک",
    "quiz_status": "وضعیت آزمونک",
    "image_reading": "خوانش تصویر",
    "image_reading_status": "وضعیت خوانش تصویر",
    "roadmap_suggestion": "پیشنهاد مسیر",
    "roadmap_suggestion_status": "وضعیت پیشنهاد مسیر",
    "linked_roadmap_id": "مسیر متصل",
    "total_xp": "مجموع امتیاز",
    "current_level": "سطح فعلی",
    "current_streak_days": "روزهای پیاپی",
    "longest_streak_days": "بیشترین روزهای پیاپی",
    "event_type": "نوع رویداد",
    "requested_xp": "امتیاز درخواستی",
    "awarded_xp": "امتیاز اعطاشده",
    "cap_applied": "سقف اعمال شد",
    "idempotency_key": "کلید یکتا",
    "event_metadata": "فراداده",
    "badge_code": "کد نشان",
    "challenge_date": "تاریخ چالش",
    "target_date": "تاریخ هدف",
    "duration_seconds": "مدت (ثانیه)",
    "elapsed_seconds": "زمان سپری‌شده (ثانیه)",
    "planned_seconds": "زمان برنامه‌ریزی‌شده (ثانیه)",
    "total_minutes": "مجموع دقیقه",
    "daily_goal_minutes": "هدف روزانه (دقیقه)",
    "estimated_minutes": "زمان تخمینی (دقیقه)",
    "progress_percent": "درصد پیشرفت",
    "result_percent": "درصد نتیجه",
    "correct_count": "تعداد درست",
    "total_questions": "تعداد پرسش",
}


class BaseView(ModelView):
    """Applies `COLUMN_LABELS` to whatever the SQLAlchemy converter produced.

    The converter names each field after its column, so relabelling happens in
    one pass here instead of a Persian `fields = [...]` list per model. A column
    the dict does not cover keeps the converter's own label.
    """

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        for field in self.fields:
            if field.name in COLUMN_LABELS:
                field.label = COLUMN_LABELS[field.name]


class ReadOnlyView(BaseView):
    """Browsable and exportable; never writable. See this module's docstring."""

    def can_create(self, request: Request) -> bool:
        return False

    def can_edit(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False


class UserView(BaseView):
    """The one writable view: `is_admin` / `is_active` are flags whose wrong
    value is undone by setting the right one. Creating a user is still forbidden
    — identity here is a verified phone number, not a row someone typed."""

    fields = ["id", "phone", "display_name", "is_active", "is_admin",
              "grade", "field", "created_at", "last_login_at"]
    exclude_fields_from_edit = ["id", "phone", "created_at", "last_login_at"]
    searchable_fields = ["phone", "display_name", "id"]
    sortable_fields = ["created_at", "last_login_at", "phone"]
    fields_default_sort = [("created_at", True)]

    def can_create(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False


class OtpCodeView(ReadOnlyView):
    """Rate-limit and delivery forensics. `code_hash` is a credential — excluded
    from every surface, export included."""

    exclude_fields_from_list = ["code_hash"]
    exclude_fields_from_detail = ["code_hash"]
    exclude_fields_from_export = ["code_hash"]
    searchable_fields = ["phone"]
    fields_default_sort = [("created_at", True)]


class AuthTokenView(ReadOnlyView):
    """Live sessions per user. `token_hash` is a bearer credential."""

    exclude_fields_from_list = ["token_hash"]
    exclude_fields_from_detail = ["token_hash"]
    exclude_fields_from_export = ["token_hash"]
    fields_default_sort = [("created_at", True)]


class TutorSessionView(ReadOnlyView):
    searchable_fields = ["title", "subject", "user_id", "id"]
    fields_default_sort = [("updated_at", True)]


class TutorMessageView(ReadOnlyView):
    """The session inspector: which messages a conversation holds, and whether
    each AI reply was grounded in the corpus."""

    exclude_fields_from_list = ["evidence", "answer_meta", "next_actions",
                                "quiz", "image_reading", "roadmap_suggestion"]
    searchable_fields = ["text", "session_id", "id"]
    fields_default_sort = [("created_at", True)]
    page_size = 25


def build_views() -> list:
    """Every view the panel registers, grouped for the sidebar."""
    return [
        DropDown("کاربران", icon="fa fa-users", views=[
            UserView(auth.User, menu_label="کاربران", display_name="کاربر"),
            ReadOnlyView(progress.UserProgress, menu_label="پیشرفت و امتیاز",
                         display_name="پیشرفت کاربر"),
            ReadOnlyView(account.UserSettings, menu_label="تنظیمات کاربر",
                         display_name="تنظیمات"),
            OtpCodeView(auth.OtpCode, menu_label="کدهای ورود",
                        display_name="کد ورود"),
            AuthTokenView(auth.AuthToken, menu_label="نشست‌های ورود",
                          display_name="نشست ورود"),
        ]),
        DropDown("همدرس", icon="fa fa-comments", views=[
            TutorSessionView(tutor.TutorSession, menu_label="گفتگوها",
                             display_name="گفتگو"),
            TutorMessageView(tutor.TutorMessage, menu_label="پیام‌ها",
                             display_name="پیام"),
            ReadOnlyView(tutor_attachment.TutorAttachment, menu_label="تصاویر ارسالی",
                         display_name="تصویر"),
        ]),
        DropDown("مسیر یادگیری", icon="fa fa-route", views=[
            ReadOnlyView(roadmaps.Roadmap, menu_label="مسیرها",
                         display_name="مسیر"),
            ReadOnlyView(roadmaps.RoadmapNode, menu_label="گره‌های مسیر",
                         display_name="گره"),
            ReadOnlyView(roadmaps.RoadmapItemLesson, menu_label="درس‌های مسیر",
                         display_name="درس"),
            ReadOnlyView(roadmaps.RoadmapItemQuiz, menu_label="آزمون‌های مسیر",
                         display_name="آزمون"),
        ]),
        DropDown("یادگیری تطبیقی", icon="fa fa-diagram-project", views=[
            ReadOnlyView(adaptive_learning.LearningSession, menu_label="نشست‌های یادگیری",
                         display_name="نشست یادگیری"),
            ReadOnlyView(adaptive_learning.LessonVersion, menu_label="نسخه‌های درس",
                         display_name="نسخهٔ درس"),
            ReadOnlyView(adaptive_learning.SkillMastery, menu_label="تسلط مهارت",
                         display_name="تسلط"),
            ReadOnlyView(adaptive_learning.AdaptationProposal, menu_label="پیشنهادهای تطبیق",
                         display_name="پیشنهاد"),
            ReadOnlyView(adaptive_learning.GenerationJob, menu_label="کارهای تولید",
                         display_name="کار تولید"),
        ]),
        DropDown("امتیاز و انگیزش", icon="fa fa-trophy", views=[
            ReadOnlyView(progress.XpEvent, menu_label="رویدادهای امتیاز",
                         display_name="رویداد امتیاز"),
            ReadOnlyView(progress.UserBadge, menu_label="نشان‌ها",
                         display_name="نشان"),
            ReadOnlyView(daily_challenge.DailyChallenge, menu_label="چالش روزانه",
                         display_name="چالش"),
            ReadOnlyView(notification.Notification, menu_label="اعلان‌ها",
                         display_name="اعلان"),
            ReadOnlyView(account.FocusSession, menu_label="نشست‌های تمرکز",
                         display_name="نشست تمرکز"),
            ReadOnlyView(account.QuizResult, menu_label="نتایج آزمون",
                         display_name="نتیجه"),
        ]),
    ]
