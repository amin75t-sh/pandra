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
`users` flags and `plans` — see `PlanView` for why a plan's caps fit that rule
while deletion, an unregistered feature key, and archiving the free plan do not.

*Secrets never reach a template.* `otp_codes.code_hash` and
`auth_tokens.token_hash` are excluded from list, detail AND export rather than
merely left out of the list columns.
"""
from starlette.requests import Request
from starlette_admin import DropDown
from starlette_admin.contrib.sqla import ModelView
from starlette_admin.exceptions import FormValidationError

from backend.app.models import account, adaptive_learning, auth, billing, daily_challenge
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
    "plan_id": "پلن",
    "feature_key": "قابلیت",
    "ends_at": "پایان اشتراک",
    "starts_at": "شروع اشتراک",
    "limits": "سقف‌ها",
    "count": "تعداد",
    "day": "روز",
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


class PlanView(BaseView):
    """The panel's one fully writable table, and the reason the paywall is
    "modular": staff author plans here instead of a developer editing code.

    It fits this file's rule — a wrong cap is undone by typing the right one —
    with three exceptions that a wrong value would *not* undo, so all three are
    blocked rather than trusted: deleting a plan (its subscribers' `plan_id` is
    left dangling — archiving is the reversible form of the same intent, and it
    is safe because entitlement reads `limits_snapshot`, never the live row), a
    typo'd feature key (a key the registry does not know reads as "absent",
    which is exactly what a hard lock is, so the feature would vanish silently),
    and archiving the free plan (a learner with no subscription reads the live
    `is_free` row, not a snapshot, so archiving it would lock the whole app out
    from under them).
    """
    fields = ["id", "key", "title_fa", "is_free", "is_archived", "price_rials",
              "duration_days", "sort_order", "limits", "gateway_skus",
              "created_at", "updated_at"]
    exclude_fields_from_edit = ["id", "created_at", "updated_at"]
    searchable_fields = ["key", "title_fa"]
    sortable_fields = ["sort_order", "price_rials", "created_at"]
    fields_default_sort = [("sort_order", False)]

    @staticmethod
    def validate_limits(limits) -> None:
        from backend.app.services.billing.features import FEATURE_KEYS
        if not isinstance(limits, dict):
            raise ValueError("سقف‌ها باید یک شیء JSON باشند.")
        for key, caps in limits.items():
            if key not in FEATURE_KEYS:
                raise ValueError(
                    f"کلید ناشناخته: {key}. کلیدهای مجاز: {', '.join(sorted(FEATURE_KEYS))}")
            if not isinstance(caps, dict):
                raise ValueError(f"سقف «{key}» باید شیء باشد.")
            for scope, value in caps.items():
                if scope not in ("daily", "monthly"):
                    raise ValueError(f"بازهٔ ناشناخته در «{key}»: {scope}")
                if value is None:
                    continue          # null means unlimited
                if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                    raise ValueError(f"سقف «{key}».{scope} باید عدد نامنفی یا خالی باشد.")

    async def validate(self, request: Request, data: dict) -> None:
        raw = data.get("limits")
        if isinstance(raw, str):
            import json
            try:
                raw = json.loads(raw or "{}")
            except ValueError as exc:
                raise FormValidationError({"limits": "سقف‌ها JSON معتبر نیست."}) from exc
        try:
            self.validate_limits(raw or {})
        except ValueError as exc:
            raise FormValidationError({"limits": str(exc)}) from exc
        # A learner with no subscription reads the live `is_free` row directly
        # (there is no snapshot to fall back to), so archiving it would lock
        # every free user out of the app with no way to undo it by re-editing.
        if data.get("is_free") and data.get("is_archived"):
            raise FormValidationError({
                "is_archived": "پلن رایگان را نمی‌توان بایگانی کرد: کاربرِ بدون "
                               "اشتراک همیشه همین ردیف زنده را می‌خواند.",
            })
        await super().validate(request, data)

    def can_delete(self, request: Request) -> bool:
        return False

    async def edit(self, request: Request, pk, data: dict):
        """Closes what `validate()` structurally cannot: `validate()` runs
        before `edit()` loads the row (see `ModelView.edit` in
        starlette_admin's sqla backend), so it can only compare the
        *submitted* `is_free` against the submitted `is_archived` — a staff
        member who unchecks "free" and checks "archived" in the same submit
        slips straight past it, because the submitted `is_free` reads False
        and the guard in `validate` never fires.

        By the time this method runs the row is still unmodified (the write
        happens inside `super().edit`), so `current.is_free` is the row's
        real, persisted value regardless of what was submitted alongside it.

        This still does not — cannot, from a single row's own edit — enforce
        "exactly one live free plan exists"; that invariant, if it matters,
        has to live somewhere that sees every plan at once, not here.
        """
        current = await self.find_by_pk(request, pk)
        if current is not None and current.is_free and data.get("is_archived"):
            raise FormValidationError({
                "is_archived": "پلن رایگان را نمی‌توان بایگانی کرد: کاربرِ بدون "
                               "اشتراک همیشه همین ردیف زنده را می‌خواند.",
            })
        return await super().edit(request, pk, data)


class SubscriptionView(BaseView):
    """Manual grants and extensions. Snapshots are filled at purchase and are
    not editable — a hand-typed snapshot would quietly become the learner's
    entitlement. Cancelling sets `status` to `expired` rather than deleting, so
    the history survives.

    `exclude_fields_from_edit` alone is not enough: starlette_admin tracks
    create-form and edit-form exclusions separately
    (`exclude_fields_from_create`), so without it the three snapshot columns
    are hand-typed, unvalidated fields on the CREATE form — `PlanView.
    validate_limits` never runs there — and if left blank they fall to the
    model's `default=dict`, which hard-locks every feature for a learner an
    admin just tried to reward. `before_create` below fills them from the
    selected plan instead, the same as a real purchase would."""
    fields = ["id", "user_id", "plan_id", "status", "starts_at", "ends_at",
              "source", "plan_key_snapshot", "price_rials_snapshot",
              "limits_snapshot", "created_at"]
    exclude_fields_from_create = ["id", "created_at", "plan_key_snapshot",
                                  "price_rials_snapshot", "limits_snapshot"]
    exclude_fields_from_edit = ["id", "created_at", "plan_key_snapshot",
                                "price_rials_snapshot", "limits_snapshot"]
    searchable_fields = ["user_id", "plan_key_snapshot"]
    sortable_fields = ["ends_at", "created_at"]
    fields_default_sort = [("created_at", True)]

    def can_delete(self, request: Request) -> bool:
        return False

    async def before_create(self, request: Request, data: dict, obj) -> None:
        """Fills the three snapshot columns from the plan the form's
        `plan_id` points at — the same values `BillingService.activate`
        would have written for a real purchase (see the corrected comment
        there: this view is the OTHER place a Subscription row is
        constructed, not `activate()` alone).

        Verified against starlette_admin's SQLA `ModelView.create()`
        (contrib/sqla/view.py): `obj` is already populated from the
        submitted, non-excluded fields but not yet added to the session, and
        this hook runs before `session.add(obj)` / `flush()` — so mutating
        `obj`'s excluded fields here still lands in the INSERT. `plan_id`
        itself is not excluded, so it is present in `data` untouched.
        """
        plan = None
        plan_id = data.get("plan_id")
        if plan_id:
            plan = request.state.session.get(billing.Plan, plan_id)
        if plan is None:
            raise FormValidationError({
                "plan_id": "پلنی با این شناسه پیدا نشد؛ اشتراک بدون سقف‌های "
                           "پلن ساخته نمی‌شود.",
            })
        obj.plan_key_snapshot = plan.key
        obj.price_rials_snapshot = plan.price_rials
        obj.limits_snapshot = dict(plan.limits or {})


class PaymentView(ReadOnlyView):
    """A financial record; editing it would be forging history. `raw` holds the
    gateway's own response and is excluded from every surface, export included —
    the same posture this file already takes with code_hash and token_hash."""
    exclude_fields_from_list = ["raw"]
    exclude_fields_from_detail = ["raw"]
    exclude_fields_from_export = ["raw"]
    searchable_fields = ["user_id", "gateway_ref", "id"]
    sortable_fields = ["created_at", "verified_at"]
    fields_default_sort = [("created_at", True)]


class UsageCounterView(ReadOnlyView):
    """For answering "my quota is wrong"."""
    searchable_fields = ["user_id", "feature_key"]
    sortable_fields = ["day"]
    fields_default_sort = [("day", True)]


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
        DropDown("اشتراک و پرداخت", icon="fa fa-credit-card", views=[
            PlanView(billing.Plan, menu_label="پلن‌ها", display_name="پلن"),
            SubscriptionView(billing.Subscription, menu_label="اشتراک‌ها",
                             display_name="اشتراک"),
            PaymentView(billing.Payment, menu_label="پرداخت‌ها",
                        display_name="پرداخت"),
            UsageCounterView(billing.UsageCounter, menu_label="مصرف",
                             display_name="مصرف"),
        ]),
    ]
