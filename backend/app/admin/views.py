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

A third rule joined them: *every view declares the sensitivity of what it shows.*
`BaseView.tier` drives both halves of PRD §8.2 — `is_accessible` refuses the
route to a role whose tiers do not include it (hiding it from the sidebar is not
a control; the URL still resolves), and a read of an `AUDITED_READ_TIERS` view
leaves a row in `admin_audit_log`. A new view without an explicit tier inherits
`LEARNER_CONTENT`, so forgetting to classify one fails closed.
"""
import json
import os
import re
import shutil
from datetime import datetime, timezone

from starlette.requests import Request
from starlette.responses import HTMLResponse
from starlette_admin.actions import action, row_action
from starlette_admin import BooleanField, DropDown, EnumField, StringField, TextAreaField
from starlette_admin.contrib.sqla import ModelView
from starlette_admin.exceptions import ActionFailed, FormValidationError

from backend.app.admin import audit
from backend.app.admin.roles import (AUDITED_READ_TIERS, Role, Tier,
                                     can_read, can_write)
from backend.app.models import account, adaptive_learning, auth, billing, daily_challenge
from backend.app.models import admin_audit, notification, progress, push, roadmaps, tutor
from backend.app.models import app_release, tutor_attachment, tutor_voice
from backend.app.models import final_exam
from backend.app.models import marketing
from backend.app.admin.winback_dashboard import WinbackDashboardView
from backend.app.admin.campaigns_panel import CampaignsView
from backend.app.admin.activation_panel import ActivationView
from backend.app.admin.final_exam_preview import render_exam_preview
from backend.app.services.final_exam_publish import (PublishError, archive_exam,
                                                     draw_review_sample, ensure_deletable,
                                                     exam_field_errors, resolve_question_reports,
                                                     publish_exam, published_exam_edit_errors,
                                                     published_question_edit_errors,
                                                     question_field_errors, restore_exam)
from backend.app.services.final_exam_service import figures_dir
from backend.app.services.billing import gateways
from backend.app.services.billing.credit_service import CreditService
from backend.app.services.billing.discounts import CODE_PATTERN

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
    "mode": "وضعیت",
    "priority": "اولویت",
    "holdout_percent": "درصد کنترل",
    "rollout_percent": "درصد انتشار",
    "live_since": "فعال از",
    "paused_reason": "دلیل توقف",
    "step_index": "گام",
    "delay_days": "تأخیر (روز)",
    "scheduled_for": "زمان ارسال",
    "sent_at": "ارسال‌شده",
    "event_name": "رویداد",
    "grant_credits": "بامبوی هدیه",
    "hidden_at": "پنهان از",
    "reason": "نوع گزارش",
    "note": "توضیح",
    "question_id": "سؤال",
    "review_sample": "نمونهٔ بازبینی",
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
    "credits": "بامبو",
    "balance": "موجودی بامبو",
    "period_credits": "بامبوی هر دوره",
    "welcome_credits": "بامبوی خوش‌آمد (فقط رایگان)",
    "is_featured": "پلن پیشنهادی",
    "remaining": "باقی‌مانده",
    "source": "منبع",
    "delta": "تغییر",
    "ref": "شناسهٔ کار",
    "note": "دلیل",
    "credit_pack_id": "بستهٔ بامبو",
    "ends_at": "پایان اشتراک",
    "starts_at": "شروع اشتراک",
    "limits": "سقف‌ها",
    "count": "تعداد",
    "day": "روز",
    # push notifications
    "body": "متن",
    "path": "صفحهٔ مقصد",
    "target": "گیرنده",
    "target_phone": "شمارهٔ گیرنده",
    "sent_count": "ارسال‌شده",
    "failed_count": "ناموفق",
    "error": "خطا",
    "sent_by": "فرستنده",
    "install_id": "شناسهٔ نصب",
    "fcm_token": "توکن FCM",
    "platform": "سکو",
    # frontend releases
    "is_force": "آپدیت اجباری",
    "notes": "تغییرات این نسخه",
    "deployed_at": "زمان انتشار",
    "app_version": "نسخهٔ اپ",
    "linked_at": "زمان اتصال",
    "last_seen_at": "آخرین حضور",
    "title_fa": "عنوان",
    "tracks": "رشته‌ها",
    "session_label": "نوبت امتحان",
    "year": "سال",
    "duration_minutes": "مدت (دقیقه)",
    "total_score": "نمرهٔ کل",
    "ingest_warnings": "هشدارهای استخراج",
    "source_questions_pdf": "PDF سؤال",
    "source_key_pdf": "PDF راهنما",
    "exam_id": "امتحان",
    "position": "ترتیب",
    "label": "شماره",
    "body_md": "متن سؤال",
    "max_score": "بارم",
    "official_answer_md": "پاسخ رسمی",
    "explanation_md": "توضیح",
    "textbook_refs": "ارجاع کتاب",
    "chapter": "فصل",
    "review_status": "وضعیت بازبینی",
    "figures": "شکل‌ها",
}


class BaseView(ModelView):
    """Persian labels, plus the tier check every view inherits.

    The converter names each field after its column, so relabelling happens in
    one pass here instead of a Persian `fields = [...]` list per model. A column
    the dict does not cover keeps the converter's own label.

    `tier` defaults to the most sensitive value rather than the least. A view
    added without a tier is then invisible to everyone but `owner` and `quality`
    and audited on every read — noisy and over-restricted, which someone notices
    and fixes. The opposite default leaks quietly.
    """

    tier: Tier = Tier.LEARNER_CONTENT

    def __init__(self, *args, tier: Tier | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        if tier is not None:
            self.tier = tier
        for field in self.fields:
            if field.name in COLUMN_LABELS:
                field.label = COLUMN_LABELS[field.name]

    # ---- permissions -------------------------------------------------------
    # `_role` reads what `AdminAuthProvider.authenticate` published on this
    # request. It is absent only when the provider did not run (an unauthenticated
    # request, which the panel redirects before it reaches a view), and `None`
    # resolves to no tiers in `can_read`/`can_write`.
    @staticmethod
    def _role(request: Request):
        # Tolerates a request without `state` (and `None`) so a permission probe
        # outside a live request resolves to "no role" instead of AttributeError.
        # No role means no tiers, so the defensive path is also the closed one.
        return getattr(getattr(request, "state", None), "admin_role", None)

    def is_accessible(self, request: Request) -> bool:
        """Route-level gate, not a sidebar filter.

        starlette_admin calls this on the list, detail, create, edit, delete,
        export and API routes (see `starlette_admin/base.py`), so a role that
        fails here cannot reach the data by typing the URL either.
        """
        return can_read(self._role(request), self.tier)

    def can_view_detail(self, request: Request) -> bool:
        return can_read(self._role(request), self.tier)

    def can_export(self, request: Request) -> bool:
        """Export is its own leak channel — a CSV of every transcript walks out
        in one click — so it is gated on WRITE authority over the tier, not read.
        Reading a row on screen and dumping the table are not the same act."""
        return can_write(self._role(request), self.tier)

    def can_create(self, request: Request) -> bool:
        return can_write(self._role(request), self.tier)

    def can_edit(self, request: Request) -> bool:
        return can_write(self._role(request), self.tier)

    def can_delete(self, request: Request) -> bool:
        return can_write(self._role(request), self.tier)

    # ---- audit -------------------------------------------------------------
    async def find_by_pk(self, request: Request, pk):
        """Detail-view read. Audited for the sensitive tiers only: logging every
        list page would bury the rows that matter under pagination noise."""
        row = await super().find_by_pk(request, pk)
        if row is not None and self.tier in AUDITED_READ_TIERS:
            audit.record(request, "read", view_identity=self.key,
                         tier=self.tier, row_pk=pk)
        return row

    async def find_by_pks(self, request: Request, pks):
        """Batch read: row selections for actions (export included) and the
        relation-lookup widget materialize rows here, not through `find_by_pk`.
        Without this override, selecting 50 transcripts would read 50 rows and
        leave no trace. One row per call, carrying the count and the leading pks.
        """
        rows = await super().find_by_pks(request, pks)
        if rows and self.tier in AUDITED_READ_TIERS:
            audit.record(request, "read", view_identity=self.key, tier=self.tier,
                         row_pk=",".join(str(p) for p in pks)[:64],
                         detail=f"batch:{len(rows)}")
        return rows

    async def create(self, request: Request, data):
        row = await super().create(request, data)
        audit.record(request, "create", view_identity=self.key,
                     tier=self.tier, row_pk=getattr(row, "id", None))
        return row

    async def edit(self, request: Request, pk, data):
        row = await super().edit(request, pk, data)
        audit.record(request, "edit", view_identity=self.key, tier=self.tier,
                     row_pk=pk, detail=",".join(sorted(data.keys()))[:500])
        return row

    async def delete(self, request: Request, pks):
        count = await super().delete(request, pks)
        audit.record(request, "delete", view_identity=self.key,
                     tier=self.tier, row_pk=",".join(str(p) for p in pks)[:64])
        return count

    async def handle_action(self, request: Request, selection, name: str):
        """Every batch action, export included, passes through here.

        Exports are audited on EVERY tier, not just the sensitive ones: a CSV of
        all phone numbers leaks as much as a transcript, and exports are rare
        enough that logging each one adds no noise. Recorded after `super()`
        returns so a refused or failed export is not logged as one that happened.
        """
        response = await super().handle_action(request, selection, name)
        if name == "export":
            audit.record(request, "export", view_identity=self.key, tier=self.tier)
        return response


class ReadOnlyView(BaseView):
    """Browsable and exportable; never writable. See this module's docstring.

    Independent of the tier matrix on purpose: these views are read-only because
    of the derived invariants described above, not because of who is looking. An
    `owner` holding write authority over the tier still cannot edit them.
    """

    def can_create(self, request: Request) -> bool:
        return False

    def can_edit(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False

    def can_export(self, request: Request) -> bool:
        """`BaseView` gates export on write authority, which no one has here.
        Export is a read of data already on screen, so it follows the read tier —
        except for the sensitive tiers, where a bulk dump stays owner-only: a
        `quality` reviewer reads transcripts one at a time, audited, and never
        walks out with the whole table."""
        role = self._role(request)
        if self.tier in AUDITED_READ_TIERS:
            return role is Role.OWNER
        return can_read(role, self.tier)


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
              "period_credits", "welcome_credits", "is_featured",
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

    @staticmethod
    def sku_errors(skus) -> dict:
        """`gateway_skus`: only known stores, each a valid plan SKU for it."""
        if isinstance(skus, str):
            import json
            try:
                skus = json.loads(skus or "{}")
            except ValueError:
                return {"gateway_skus": "SKUها JSON معتبر نیستند."}
        if skus is None:
            return {}
        if not isinstance(skus, dict):
            return {"gateway_skus": "SKUها باید یک شیء JSON باشند."}
        for store, sku in skus.items():
            if store not in _PACK_STORES:
                return {"gateway_skus": f"فروشگاه ناشناخته: {store}. "
                                        f"مجاز: {'، '.join(_PACK_STORES)}"}
            if not gateways.is_store_plan_sku(store, sku):
                return {"gateway_skus": (
                    f"SKU «{sku}» برای پلن معتبر نیست: فقط حروف و ارقام انگلیسی و "
                    f". _ : - (حداکثر ۱۲۸ نویسه)، بدون پیشوند "
                    f"{gateways.BAMBOO_SKU_PREFIX} و غیر از trial_subscription.")}
        return {}

    @staticmethod
    def _bamboo_amount(value, field: str, errors: dict):
        """A nullable non-negative integer column; the form may send it as a
        string, and an empty one means NULL."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        try:
            amount = int(value) if not isinstance(value, bool) else None
        except (TypeError, ValueError):
            amount = None
        if amount is None or amount < 0:
            errors[field] = "مقدار باید عدد صحیح نامنفی یا خالی باشد."
            return None
        return amount

    @staticmethod
    def unpriced_gate_error(session, limits: dict) -> str | None:
        """A plan with `period_credits` charges every open feature in bamboo,
        so each gated key must have a price (bar the free-when-unpriced ones)
        or the learner would be refused at the first use."""
        from backend.app.services.billing.features import (
            CREDIT_CHARGEABLE_KEYS, FEATURE_LABELS_FA, FREE_WHEN_UNPRICED)
        gated = (set(limits) & CREDIT_CHARGEABLE_KEYS) - FREE_WHEN_UNPRICED
        if not gated:
            return None
        priced = {row.feature_key for row in session.query(billing.FeatureCreditPrice)
                  .filter(billing.FeatureCreditPrice.feature_key.in_(gated))}
        for key in sorted(gated - priced):
            label = FEATURE_LABELS_FA.get(key, key)
            return (f"«{label}» در این پلن باز است ولی قیمت بامبویی ندارد؛ "
                    "اول قیمتش را تعیین کنید.")
        return None

    async def validate(self, request: Request, data: dict) -> None:
        errors = self.sku_errors(data.get("gateway_skus"))
        period = self._bamboo_amount(data.get("period_credits"), "period_credits", errors)
        welcome = self._bamboo_amount(data.get("welcome_credits"), "welcome_credits", errors)
        if welcome is not None and welcome > 0 and not data.get("is_free"):
            errors["welcome_credits"] = "اعتبار خوش‌آمد فقط برای پلن رایگان است."
        raw = data.get("limits")
        if isinstance(raw, str):
            import json
            try:
                raw = json.loads(raw or "{}")
            except ValueError:
                raw, errors["limits"] = {}, "سقف‌ها JSON معتبر نیست."
        try:
            self.validate_limits(raw or {})
        except ValueError as exc:
            errors["limits"] = str(exc)
        if period is not None and "limits" not in errors:
            message = self.unpriced_gate_error(request.state.session, raw or {})
            if message:
                errors["limits"] = message
        if errors:
            raise FormValidationError(errors)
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


class FinalExamView(BaseView):
    """Exams arrive as drafts from backend/scripts/ingest_final_exam.py; staff
    review them here and publish. Never created by hand (the extraction is the
    point), never deleted once learners could have taken them — see
    services/final_exam_publish.py for every rule this view enforces."""
    fields = ["id", "title_fa", "subject", "grade", "tracks", "session_label", "year",
              "duration_minutes", "total_score", "status", "is_free", "ingest_warnings",
              "source_questions_pdf", "source_key_pdf", "created_at"]
    exclude_fields_from_list = ["ingest_warnings", "source_questions_pdf", "source_key_pdf"]
    exclude_fields_from_edit = ["id", "status", "ingest_warnings", "source_questions_pdf",
                                "source_key_pdf", "created_at"]
    sortable_fields = ["year", "subject", "status", "created_at"]
    actions = ["sample", "publish", "archive", "restore", "delete"]
    row_actions = ["view", "edit", "preview", "delete"]

    def can_create(self, request: Request) -> bool:
        return False

    async def validate(self, request: Request, data: dict) -> None:
        errors = exam_field_errors(data)
        if errors:
            raise FormValidationError(errors)
        await super().validate(request, data)

    def _guard(self, request: Request) -> None:
        if not can_write(self._role(request), self.tier):
            raise ActionFailed("اجازهٔ این کار را ندارید.")

    async def edit(self, request: Request, pk, data: dict):
        exam = await self.find_by_pk(request, pk)
        errors = published_exam_edit_errors(exam, data) if exam is not None else {}
        if errors:
            raise FormValidationError(errors)
        return await super().edit(request, pk, data)

    async def delete(self, request: Request, pks):
        session = request.state.session
        exams = [e for e in (session.get(final_exam.FinalExam, pk) for pk in pks) if e]
        try:
            ensure_deletable(exams)
        except PublishError as exc:
            raise ActionFailed(str(exc)) from exc
        count = await super().delete(request, pks)
        for e in exams:
            shutil.rmtree(os.path.join(figures_dir(), e.id), ignore_errors=True)
        return count

    async def _apply(self, request: Request, pks, fn, verb: str) -> str:
        self._guard(request)
        session = request.state.session
        for pk in pks:
            exam = session.get(final_exam.FinalExam, pk)
            if exam is None:
                continue
            try:
                fn(session, exam)
            except PublishError as exc:
                raise ActionFailed(f"{exam.title_fa} {exam.session_label}: {exc}") from exc
            audit.record(request, verb, view_identity=self.key, tier=self.tier, row_pk=pk)
        return f"{len(pks)} امتحان انجام شد."

    @action(name="sample", text="انتخاب نمونهٔ بازبینی",
            confirmation="برای امتحان‌های انتخاب‌شده نمونهٔ تصادفی بازبینی انتخاب شود؟",
            submit_btn_text="انتخاب")
    async def sample_action(self, request: Request, pks) -> str:
        self._guard(request)
        session = request.state.session
        lines = []
        for pk in pks:
            exam = session.get(final_exam.FinalExam, pk)
            if exam is None or exam.status != "draft":
                continue
            exam.review_sample = draw_review_sample(exam)
            labels = [q.label for q in exam.questions if q.id in exam.review_sample]
            lines.append(f"{exam.title_fa} {exam.session_label}: سؤال‌های {'، '.join(labels)}")
            audit.record(request, "sample", view_identity=self.key, tier=self.tier, row_pk=pk)
        session.commit()
        return " | ".join(lines) or "هیچ پیش‌نویسی انتخاب نشد."

    @action(name="publish", text="انتشار", confirmation="امتحان‌های انتخاب‌شده منتشر شوند؟",
            submit_btn_text="انتشار")
    async def publish_action(self, request: Request, pks) -> str:
        return await self._apply(request, pks, publish_exam, "publish")

    @action(name="archive", text="بایگانی", confirmation="امتحان‌های انتخاب‌شده از دسترس خارج شوند؟",
            submit_btn_text="بایگانی")
    async def archive_action(self, request: Request, pks) -> str:
        return await self._apply(request, pks, archive_exam, "archive")

    @action(name="restore", text="بازگردانی",
            confirmation="امتحان‌های بایگانی‌شدهٔ انتخاب‌شده دوباره منتشر شوند؟",
            submit_btn_text="بازگردانی")
    async def restore_action(self, request: Request, pks) -> str:
        return await self._apply(request, pks, restore_exam, "restore")

    @row_action(name="preview", text="پیش‌نمایش", icon_class="fa fa-eye", custom_response=True)
    async def preview_row_action(self, request: Request, pk):
        exam = request.state.session.get(final_exam.FinalExam, pk)
        if exam is None:
            raise ActionFailed("امتحان پیدا نشد.")
        return HTMLResponse(render_exam_preview(exam, list(exam.questions)))


class FinalExamQuestionView(BaseView):
    """Per-question review: fix the extracted text, answer and explanation, then
    approve. Creating or deleting single questions is not offered — a question
    list comes from one paper, so a fix to its shape is a re-ingest."""
    fields = ["id", "exam_id", "position", "label",
              EnumField("review_status", choices=(("draft", "پیش‌نویس"), ("approved", "تأییدشده"))),
              "hidden_at", "max_score", "chapter", TextAreaField("body_md"),
              TextAreaField("official_answer_md"), TextAreaField("explanation_md"),
              "textbook_refs", "figures"]
    exclude_fields_from_list = ["body_md", "official_answer_md", "explanation_md",
                                "textbook_refs", "figures"]
    exclude_fields_from_edit = ["id", "exam_id", "figures", "hidden_at"]
    searchable_fields = ["exam_id", "label"]
    sortable_fields = ["exam_id", "position"]
    actions = ["approve", "resolve_reports"]

    def can_create(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False

    async def edit(self, request: Request, pk, data: dict):
        question = await self.find_by_pk(request, pk)
        if question is not None:
            errors = published_question_edit_errors(question, question.exam, data)
            if errors:
                raise FormValidationError(errors)
        return await super().edit(request, pk, data)

    async def validate(self, request: Request, data: dict) -> None:
        errors = question_field_errors(data)
        if errors:
            raise FormValidationError(errors)
        await super().validate(request, data)

    @action(name="approve", text="تأیید سؤال‌ها", confirmation="سؤال‌های انتخاب‌شده تأیید شوند؟",
            submit_btn_text="تأیید")
    async def approve_action(self, request: Request, pks) -> str:
        if not can_write(self._role(request), self.tier):
            raise ActionFailed("اجازهٔ این کار را ندارید.")
        session = request.state.session
        for pk in pks:
            q = session.get(final_exam.FinalExamQuestion, pk)
            if q is not None:
                q.review_status = "approved"
        session.commit()
        audit.record(request, "approve", view_identity=self.key, tier=self.tier,
                     row_pk=",".join(str(p) for p in pks)[:64])
        return f"{len(pks)} سؤال تأیید شد."

    @action(name="resolve_reports", text="رفع گزارش‌ها و نمایش دوباره",
            confirmation="گزارش‌های این سؤال‌ها بسته و سؤال‌ها دوباره نمایش داده شوند؟",
            submit_btn_text="انجام")
    async def resolve_reports_action(self, request: Request, pks) -> str:
        if not can_write(self._role(request), self.tier):
            raise ActionFailed("اجازهٔ این کار را ندارید.")
        session = request.state.session
        total = 0
        for pk in pks:
            q = session.get(final_exam.FinalExamQuestion, pk)
            if q is not None:
                total += resolve_question_reports(session, q)
        audit.record(request, "resolve_reports", view_identity=self.key, tier=self.tier,
                     row_pk=",".join(str(p) for p in pks)[:64])
        return f"{total} گزارش بسته شد."


class FinalExamReportView(BaseView):
    """Learners' «گزارش اشتباه» reports. Read-only: staff fix the question in
    «سؤال‌ها» and close its reports there with «رفع گزارش‌ها»."""
    fields = ["id", "question_id", EnumField("reason", choices=(
                  ("text", "متن سؤال"), ("answer", "پاسخ"), ("score", "بارم"),
                  ("figure", "شکل"), ("other", "سایر"))),
              "note", "created_at", "resolved_at"]
    sortable_fields = ["created_at", "resolved_at"]
    searchable_fields = ["question_id"]

    def can_create(self, request: Request) -> bool:
        return False

    def can_edit(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False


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
              "limits_snapshot", "period_credits_snapshot", "created_at"]
    exclude_fields_from_create = ["id", "created_at", "plan_key_snapshot",
                                  "price_rials_snapshot", "limits_snapshot",
                                  "period_credits_snapshot"]
    exclude_fields_from_edit = ["id", "created_at", "plan_key_snapshot",
                                "price_rials_snapshot", "limits_snapshot",
                                "period_credits_snapshot"]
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
        obj.period_credits_snapshot = plan.period_credits

    async def after_create(self, request: Request, obj) -> None:
        self._grant_periods(request, obj)

    async def after_edit(self, request: Request, obj) -> None:
        """Staff stretching `ends_at` by over half a period adds that
        period's lot (one per edit, as one store renewal would)."""
        self._grant_periods(request, obj)

    @staticmethod
    def _grant_periods(request: Request, sub) -> None:
        """The plan-period bamboo a real purchase would have granted. Needs
        the row's `sub.id`, which is assigned at flush, hence an after-hook
        (and its own commit)."""
        session = request.state.session
        plan = session.get(billing.Plan, sub.plan_id)
        CreditService(session).ensure_plan_periods(
            sub, plan.duration_days if plan is not None else 30)
        session.commit()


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


class DiscountCodeView(BaseView):
    """Coupon authoring: pricing configuration, so the owner writes it.

    Never deleted — a Payment and its redemptions still point at the code — the
    reversible way to stop one is `is_active`. The checks here mirror what the
    redeem API enforces, so an authoring mistake surfaces in the form instead
    of at a learner's checkout.
    """
    fields = ["id", "code", "title_fa", "kind", "value", "valid_from", "valid_to",
              "scope_plan_ids", "scope_credit_pack_ids", "user_id", "max_uses",
              "max_uses_per_user", "paid_uses", "is_active", "notes",
              "created_at", "updated_at"]
    exclude_fields_from_edit = ["id", "paid_uses", "created_at", "updated_at"]
    searchable_fields = ["code", "title_fa"]
    sortable_fields = ["created_at", "valid_to", "paid_uses"]
    fields_default_sort = [("created_at", True)]

    async def validate(self, request: Request, data: dict) -> None:
        errors: dict[str, str] = {}
        code = str(data.get("code") or "").strip().upper()
        # Persist what we validated: the redeem path uppercases learner input
        # and matches exactly, so a lowercase code saved verbatim would never
        # be redeemable.
        data["code"] = code
        if not CODE_PATTERN.fullmatch(code):
            errors["code"] = "کد باید ۶ تا ۳۲ نویسه از حروف/ارقام انگلیسی و _ - باشد."
        else:
            # The column is unique, so a duplicate would otherwise fail as a
            # database error after the form was accepted. Editing the same row
            # finds itself and is fine.
            session = getattr(request.state, "session", None)
            if session is not None:
                duplicate = (session.query(billing.DiscountCode)
                             .filter(billing.DiscountCode.code == code).first())
                if duplicate is not None and str(duplicate.id) != str(data.get("id")):
                    errors["code"] = "این کد قبلاً ساخته شده است."
        kind = data.get("kind")
        if kind not in ("percent", "fixed"):
            errors["kind"] = "نوع باید percent یا fixed باشد."
        raw_value = data.get("value")
        if isinstance(raw_value, bool):
            value = None
        else:
            try:
                value = int(raw_value)
            except (TypeError, ValueError):
                value = None
        if value is None:
            errors["value"] = "مقدار باید عدد صحیح باشد."
        elif kind == "percent" and not 1 <= value <= 99:
            errors["value"] = "درصد باید بین ۱ تا ۹۹ باشد."
        elif kind == "fixed" and value < 1:
            errors["value"] = "مبلغ ثابت باید بزرگ‌تر از صفر باشد."

        # Blank means unlimited; anything given must be a positive integer.
        raw_max = data.get("max_uses")
        if raw_max not in (None, ""):
            try:
                max_uses = int(raw_max)
            except (TypeError, ValueError):
                max_uses = 0
            if isinstance(raw_max, bool) or max_uses < 1:
                errors["max_uses"] = "سقف کل مصرف باید حداقل ۱ باشد یا خالی بماند."

        try:
            max_user = int(data.get("max_uses_per_user", 1))
        except (TypeError, ValueError):
            max_user = 0
        if isinstance(data.get("max_uses_per_user"), bool) or max_user < 1:
            errors["max_uses_per_user"] = "سقف هر کاربر باید حداقل ۱ باشد."

        def _as_dt(value):
            """The panel converts Tehran input through `TimezoneConfig`, so the
            form may hand us either a datetime or an ISO string."""
            if isinstance(value, datetime):
                return value
            try:
                return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
            except (TypeError, ValueError):
                return None

        start, end = _as_dt(data.get("valid_from")), _as_dt(data.get("valid_to"))
        if start is not None and end is not None:
            try:
                reversed_interval = end <= start
            except TypeError:
                # A mix of aware and naive datetimes: compare the wall clock.
                reversed_interval = end.replace(tzinfo=None) <= start.replace(tzinfo=None)
            if reversed_interval:
                errors["valid_to"] = "پایان باید بعد از شروع باشد."

        # Both scope lists empty means "every plan / every pack"; a non-empty
        # list must name rows that exist, or the code would never apply.
        for field, model in (("scope_plan_ids", billing.Plan),
                             ("scope_credit_pack_ids", billing.CreditPack)):
            ids = data.get(field)
            if ids is None:
                # `JSONField.parse_form_data` yields None for a cleared field;
                # the column is NOT NULL, and clearing means "no scope
                # restriction", so write `[]` rather than NULL.
                ids = []
            elif isinstance(ids, str):
                try:
                    ids = json.loads(ids or "[]")
                except ValueError:
                    errors[field] = "فهرست باید JSON معتبر باشد."
                    continue
                if ids is None:
                    ids = []
            if not isinstance(ids, list):
                errors[field] = "فهرست باید آرایه باشد."
                continue
            data[field] = ids
            if not ids:
                continue
            session = getattr(request.state, "session", None)
            if session is None:
                errors[field] = "جلسهٔ پایگاه‌داده در دسترس نیست."
                continue
            existing = {row.id for row in session.query(model).filter(model.id.in_(ids))}
            missing = [i for i in ids if i not in existing]
            if missing:
                errors[field] = f"شناسه‌های ناشناخته: {', '.join(str(i) for i in missing)}"

        # A personal code names one learner; NULL means everyone. Check the row
        # exists so a typo cannot create a code nobody can redeem.
        raw_user = data.get("user_id")
        if raw_user not in (None, ""):
            raw_user = str(raw_user).strip()
            session = getattr(request.state, "session", None)
            if session is None:
                errors["user_id"] = "جلسهٔ پایگاه‌داده در دسترس نیست."
            elif session.get(auth.User, raw_user) is None:
                errors["user_id"] = "کاربری با این شناسه پیدا نشد."
            else:
                data["user_id"] = raw_user
        else:
            data["user_id"] = None

        if errors:
            raise FormValidationError(errors)
        await super().validate(request, data)

    def can_delete(self, request: Request) -> bool:
        return False


class DiscountRedemptionView(ReadOnlyView):
    """A code's claim on a checkout is a financial record of what was actually
    discounted; editing it would be forging that history."""
    fields = ["id", "code_id", "user_id", "payment_id", "amount_rials",
              "status", "created_at", "settled_at"]
    searchable_fields = ["code_id", "user_id"]
    fields_default_sort = [("created_at", True)]


def _positive_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


_PACK_STORES = ("myket", "bazaar")
# A SKU outside the app's identifier shape would show a buy button whose link
# the app drops; the pattern lives in gateways, its single source.
_STORE_SKU_SHAPE = gateways.STORE_SKU_SHAPE


class CreditPackView(BaseView):
    """Bamboo packs: product configuration, like plans. Never deleted — a
    Payment keeps pointing at the pack it bought — only archived.

    A store SKU must be a bamboo SKU (`gateways.is_bamboo_sku`: the prefix
    `bamboo` and at least one character after it, e.g. Bazaar's `bamboo20`):
    plan SKUs are any identifier outside that prefix (`is_store_plan_sku`), so
    a pack named like a plan (or Bazaar's `trial_subscription`) cannot slip
    through.
    """
    fields = ["id", "key", "title_fa", "credits", "price_rials", "gateway_skus",
              "is_archived", "sort_order", "created_at", "updated_at"]
    exclude_fields_from_create = ["id", "created_at", "updated_at"]
    exclude_fields_from_edit = ["id", "created_at", "updated_at"]
    searchable_fields = ["key", "title_fa"]
    sortable_fields = ["sort_order", "price_rials", "created_at"]
    fields_default_sort = [("sort_order", False)]

    @staticmethod
    def pack_errors(data: dict) -> dict:
        errors = {}
        if not _positive_int(data.get("credits")):
            errors["credits"] = "تعداد بامبو باید عدد صحیح مثبت باشد."
        if not _positive_int(data.get("price_rials")):
            errors["price_rials"] = "قیمت باید عدد صحیح مثبت باشد."
        skus = data.get("gateway_skus") or {}
        if isinstance(skus, str):
            import json
            try:
                skus = json.loads(skus or "{}")
            except ValueError:
                errors["gateway_skus"] = "SKUها JSON معتبر نیستند."
                return errors
        if not isinstance(skus, dict):
            errors["gateway_skus"] = "SKUها باید یک شیء JSON باشند."
            return errors
        for store, sku in skus.items():
            if store not in _PACK_STORES:
                errors["gateway_skus"] = (f"فروشگاه ناشناخته: {store}. "
                                          f"مجاز: {'، '.join(_PACK_STORES)}")
                break
            if (not isinstance(sku, str) or not _STORE_SKU_SHAPE.fullmatch(sku)
                    or not gateways.is_bamboo_sku(sku)):
                errors["gateway_skus"] = (
                    f"SKU «{sku}» باید با {gateways.BAMBOO_SKU_PREFIX} شروع شود و فقط "
                    "حروف و ارقام انگلیسی و . _ : - داشته باشد.")
                break
        return errors

    async def validate(self, request: Request, data: dict) -> None:
        errors = self.pack_errors(data)
        if errors:
            raise FormValidationError(errors)
        await super().validate(request, data)

    def can_delete(self, request: Request) -> bool:
        return False


class FeatureCreditPriceView(BaseView):
    """What one use costs in bamboo. Deleting a row is the reversible way to
    stop selling a feature for bamboo. The key is checked against the closed
    registry, for the same reason `PlanView.validate_limits` checks it."""
    fields = ["feature_key", "credits"]
    exclude_fields_from_edit = ["feature_key"]

    @staticmethod
    def price_errors(data: dict) -> dict:
        from backend.app.services.billing.features import (
            CREDIT_CHARGEABLE_KEYS, FEATURE_KEYS, FEATURE_LABELS_FA)
        errors = {}
        if "feature_key" in data and data["feature_key"] not in FEATURE_KEYS:
            errors["feature_key"] = (f"کلید ناشناخته: {data['feature_key']}. "
                                     f"کلیدهای مجاز: {', '.join(sorted(FEATURE_KEYS))}")
        elif ("feature_key" in data
              and data["feature_key"] not in CREDIT_CHARGEABLE_KEYS):
            label = FEATURE_LABELS_FA[data["feature_key"]]
            errors["feature_key"] = f"«{label}» هنوز با بامبو فروخته نمی‌شود."
        if not _positive_int(data.get("credits")):
            errors["credits"] = "قیمت بامبویی باید عدد صحیح مثبت باشد."
        return errors

    async def validate(self, request: Request, data: dict) -> None:
        errors = self.price_errors(data)
        if errors:
            raise FormValidationError(errors)
        await super().validate(request, data)


class CreditBalanceView(ReadOnlyView):
    """The pre-lots legacy snapshot: bamboo now lives in `credit_lots`, this
    table was migrated into `legacy` lots and nothing writes it any more. Do
    not use it to answer "my bamboo is wrong" — see `CreditLotView`."""
    searchable_fields = ["user_id"]
    sortable_fields = ["balance", "updated_at"]
    fields_default_sort = [("updated_at", True)]


class CreditLotView(ReadOnlyView):
    """The source of truth for a learner's bamboo: one row per batch, with its
    own expiry and what is left of it. For answering "my bamboo is wrong".
    Changed only through the ledger (`CreditService`)."""
    searchable_fields = ["user_id", "ref"]
    sortable_fields = ["created_at", "expires_at", "remaining"]
    fields_default_sort = [("created_at", True)]


class CreditLedgerEntryView(BaseView):
    """The bamboo ledger: read-only history, plus one way in — a staff grant
    (positive) or correction (negative) with a reason. The create form never
    writes a row directly; it goes through `CreditService.grant`, so the
    lots move in the same transaction and cannot be overdrawn: a positive delta
    becomes a `grant` lot, a negative one is taken in spend order."""
    fields = ["id", "user_id", "delta", "kind", "feature_key", "ref",
              "payment_id", "note", "created_at"]
    exclude_fields_from_create = ["id", "kind", "feature_key", "ref",
                                  "payment_id", "created_at"]
    searchable_fields = ["user_id", "ref", "payment_id"]
    sortable_fields = ["created_at"]
    fields_default_sort = [("created_at", True)]

    def can_edit(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False

    async def create(self, request: Request, data: dict):
        from backend.app.services.billing.credit_service import CreditService
        session = request.state.session
        user_id = (data.get("user_id") or "").strip()
        delta = data.get("delta")
        try:
            delta = int(delta) if isinstance(delta, str) else delta
        except (TypeError, ValueError):
            pass  # left as-is; the check below reports it
        note = (data.get("note") or "").strip()
        errors = {}
        if not user_id or session.get(auth.User, user_id) is None:
            errors["user_id"] = "کاربری با این شناسه پیدا نشد."
        if not isinstance(delta, int) or isinstance(delta, bool) or delta == 0:
            errors["delta"] = "مقدار باید عدد صحیح غیرصفر باشد."
        if not note:
            errors["note"] = "دلیل اعطا یا کسر را بنویسید."
        if errors:
            raise FormValidationError(errors)
        try:
            entry = CreditService(session).grant(user_id, delta, note)
        except ValueError as exc:
            raise FormValidationError({"delta": str(exc)}) from exc
        audit.record(request, "create", view_identity=self.key, tier=self.tier,
                     row_pk=entry.id, detail=f"bamboo:{delta}")
        return entry


class AuditLogView(ReadOnlyView):
    """The audit trail itself (PRD §8.2), owner-only.

    Not tiered like the rest: this table names which staff member read which
    learner's transcript, so `support` reading it would learn about `quality`'s
    work and vice versa. Least privilege means the audit is visible to the person
    accountable for granting the roles, and to no one else.

    Immutable by construction — `ReadOnlyView` blocks create/edit/delete, and an
    audit someone can edit is not an audit.
    """

    fields = ["created_at", "actor_phone", "actor_role", "action",
              "view_identity", "tier", "row_pk", "client_ip", "detail",
              "actor_user_id", "id"]
    searchable_fields = ["actor_phone", "actor_user_id", "view_identity", "row_pk"]
    sortable_fields = ["created_at", "action", "view_identity"]
    fields_default_sort = [("created_at", True)]
    page_size = 50

    def is_accessible(self, request: Request) -> bool:
        return self._role(request) is Role.OWNER

    def can_view_detail(self, request: Request) -> bool:
        return self._role(request) is Role.OWNER

    def can_export(self, request: Request) -> bool:
        return self._role(request) is Role.OWNER



class DeviceView(ReadOnlyView):
    """Which installs exist and whose phone each one is — the thing to look at
    when a targeted push says "no phone is linked to this number".

    `secret` signs the install's claims (services/push/claims.py): a
    credential, so excluded from every surface like `otp_codes.code_hash`.
    The FCM token is a delivery address rather than a credential, and support
    needs to see whether one is present at all."""

    exclude_fields_from_list = ["secret", "fcm_token"]
    exclude_fields_from_detail = ["secret"]
    exclude_fields_from_export = ["secret", "fcm_token"]
    searchable_fields = ["user_id", "install_id", "app_version"]
    sortable_fields = ["last_seen_at", "linked_at", "created_at"]
    fields_default_sort = [("last_seen_at", True)]


class PushMessageView(BaseView):
    """Sending a push. Saving the form sends it; the saved row is the record
    of what went out and how it went.

    That makes it create-only: an edit would rewrite history about a message
    already on people's phones, and a delete would erase it. The outcome
    columns are filled by `before_create`, never typed.

    IDENTITY, because a targeted push is addressed by phone number — the same
    tier as the users list — and writing it is limited to the roles that may
    write IDENTITY, which is `owner` and `support`.
    """

    fields = [
        "id",
        StringField("title", required=True, maxlength=120),
        TextAreaField("body", required=True),
        EnumField("target", choices=[("all", "همهٔ کاربران"), ("phone", "یک شماره")]),
        StringField("target_phone", placeholder="مثلاً 09121234567 — فقط برای «یک شماره»"),
        StringField("path", placeholder="مثلاً /app/roadmap — خالی یعنی صفحهٔ اول"),
        "status", "sent_count", "failed_count", "error", "sent_by", "created_at",
    ]
    exclude_fields_from_create = ["id", "status", "sent_count", "failed_count",
                                  "error", "sent_by", "created_at"]
    searchable_fields = ["title", "target_phone"]
    sortable_fields = ["created_at"]
    fields_default_sort = [("created_at", True)]

    # A seam for the tests: the real one needs a Firebase service account.
    sender_factory = None

    # Read by templates/_form_footer.html: saving this form sends a push, so
    # the button says that rather than "ذخیره".
    submit_label = "ارسال اعلان"

    def can_edit(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False

    async def validate(self, request: Request, data: dict) -> None:
        errors: dict[str, str] = {}
        target = data.get("target") or "all"
        if target not in ("all", "phone"):
            errors["target"] = "گیرنده باید «همه» یا «یک شماره» باشد."
        if target == "phone":
            from backend.app.utils.phone import normalize_phone
            try:
                normalize_phone(data.get("target_phone") or "")
            except ValueError:
                errors["target_phone"] = "شمارهٔ موبایل معتبر نیست."
        path = (data.get("path") or "").strip()
        # The app opens only same-site paths (TwaUrls.webPathUrl) and quietly
        # falls back to the start page for anything else — so say it here,
        # where the person typing it can still fix it.
        if path and (not path.startswith("/") or path.startswith("//")):
            errors["path"] = "مسیر باید با «/» شروع شود، مثل /app/roadmap."
        if errors:
            raise FormValidationError(errors)
        await super().validate(request, data)

    async def before_create(self, request: Request, data: dict, obj) -> None:
        """Send, then let the row be written with the outcome. Runs before the
        INSERT (see `SubscriptionView.before_create`), so the result lands in
        the same write — and a send that raised would leave no row claiming a
        push went out."""
        from backend.app.services.push.push_service import PushService, default_sender
        from backend.app.utils.phone import normalize_phone

        obj.target = obj.target or "all"
        obj.path = (obj.path or "").strip() or None
        obj.target_phone = (normalize_phone(obj.target_phone)
                            if obj.target == "phone" else None)
        obj.sent_by = getattr(request.state, "admin_user_id", None)
        PushService(request.state.session).deliver(
            obj, self.sender_factory or default_sender)


class AppReleaseView(BaseView):
    """Frontend builds, one row per deploy. The frontend container writes the
    rows itself on startup (see routes/app_release.py), so there is nothing to
    create here and nothing to delete — a deleted release would only reappear
    on the next restart. Staff decide two things: whether learners on older
    builds must update, and what the update sheet tells them is new.

    Both are undone by setting them back, which is this file's bar for
    writable. A wrong `version` would not be: it is the key clients compare
    against, so it stays read-only."""

    fields = [
        "id",
        "version",
        BooleanField("is_force", help_text="کاربرانی که نسخهٔ قدیمی‌تر از این دارند "
                     "تا آپدیت نکنند نمی‌توانند از اپ استفاده کنند."),
        TextAreaField("notes", help_text="در پنجرهٔ آپدیت به کاربر نشان داده می‌شود؛ "
                      "خالی یعنی متن پیش‌فرض."),
        "deployed_at",
        "created_at",
    ]
    exclude_fields_from_edit = ["id", "version", "deployed_at", "created_at"]
    exclude_fields_from_list = ["id"]
    searchable_fields = ["version"]
    sortable_fields = ["deployed_at", "version", "created_at"]
    fields_default_sort = [("deployed_at", True)]

    def can_create(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False


class MarketingFlowView(BaseView):
    """The kill switch and rollout controls. Flows are seeded, never created
    (their `key` is what the segment queries match), so only edit/delete-off."""

    fields = [
        "id", "key", "title_fa",
        EnumField("mode", choices=[("off", "خاموش"),
                                   ("dry_run", "حالت خشک"),
                                   ("live", "فعال")]),
        "priority", "holdout_percent", "rollout_percent",
        "live_since", "paused_reason", "created_at", "updated_at",
    ]
    exclude_fields_from_create = ["id", "live_since", "paused_reason",
                                  "created_at", "updated_at"]
    exclude_fields_from_edit = ["id", "key", "live_since", "created_at",
                                "updated_at"]
    searchable_fields = ["key", "title_fa"]
    sortable_fields = ["priority", "mode", "created_at"]
    fields_default_sort = [("priority", False)]

    def can_create(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False

    async def before_edit(self, request: Request, data: dict, obj) -> None:
        """Track when a flow went live — the auto-pause guard needs its age.

        Runs AFTER `_populate_obj` in starlette-admin, so `obj.mode` is already
        the submitted value; mutate the object, not `data`. A flow that is
        already live keeps its original stamp (other edits must not reset it).
        """
        if obj.mode == "live":
            if obj.live_since is None:
                obj.live_since = datetime.now(timezone.utc)
            obj.paused_reason = None
        else:
            obj.live_since = None


class MarketingStepView(BaseView):
    """Copy, timing and grant size. Flow and step index are structural (the
    planner's uniqueness and sequence depend on them), so they are fixed."""

    fields = ["id", "flow_id", "step_index", "delay_days", "push_title",
              "push_body", "inbox_title", "inbox_body", "path",
              "grant_credits", "created_at"]
    exclude_fields_from_edit = ["id", "flow_id", "step_index", "created_at"]
    sortable_fields = ["step_index", "delay_days"]

    def can_create(self, request: Request) -> bool:
        return False

    def can_delete(self, request: Request) -> bool:
        return False


class MarketingSendView(ReadOnlyView):
    """The send log: what was planned, what went out, and what failed."""
    searchable_fields = ["user_id", "status"]
    sortable_fields = ["created_at", "sent_at", "scheduled_for"]
    fields_default_sort = [("created_at", True)]


class MarketingEventView(ReadOnlyView):
    """Clicks recorded from push and inbox cards."""
    sortable_fields = ["occurred_at"]
    fields_default_sort = [("occurred_at", True)]


def build_views() -> list:
    """Every view the panel registers, grouped for the sidebar.

    The `tier=` on each view is the access-control declaration, not documentation:
    `BaseView.is_accessible` resolves it against the viewer's role on every
    request. The rule applied below is "what would a wrong grant leak" — anything
    carrying words a learner wrote, or generated for one specific learner from
    their own input, is LEARNER_CONTENT even when the row itself is just scores.
    """
    return [
        DropDown("کاربران", icon="fa fa-users", views=[
            UserView(auth.User, menu_label="کاربران", display_name="کاربر",
                     tier=Tier.IDENTITY),
            ReadOnlyView(progress.UserProgress, menu_label="پیشرفت و امتیاز",
                         display_name="پیشرفت کاربر", tier=Tier.OPERATIONAL),
            ReadOnlyView(account.UserSettings, menu_label="تنظیمات کاربر",
                         display_name="تنظیمات", tier=Tier.IDENTITY),
            OtpCodeView(auth.OtpCode, menu_label="کدهای ورود",
                        display_name="کد ورود", tier=Tier.IDENTITY),
            AuthTokenView(auth.AuthToken, menu_label="نشست‌های ورود",
                          display_name="نشست ورود", tier=Tier.IDENTITY),
        ]),
        DropDown("پاندرابات", icon="fa fa-comments", views=[
            # The session title is derived from the learner's first question, so
            # the list page alone leaks what they asked about.
            TutorSessionView(tutor.TutorSession, menu_label="گفتگوها",
                             display_name="گفتگو", tier=Tier.LEARNER_CONTENT),
            TutorMessageView(tutor.TutorMessage, menu_label="پیام‌ها",
                             display_name="پیام", tier=Tier.LEARNER_CONTENT),
            # Files the learner uploaded — the tier I-17's private documents land
            # on, tagged now so that plane arrives already gated.
            ReadOnlyView(tutor_attachment.TutorAttachment, menu_label="تصاویر ارسالی",
                         display_name="تصویر", tier=Tier.PRIVATE_DOCS),
            ReadOnlyView(tutor_voice.TutorVoice, menu_label="ویس‌های ارسالی",
                         display_name="ویس", tier=Tier.PRIVATE_DOCS),
        ]),
        DropDown("مسیر یادگیری", icon="fa fa-route", views=[
            ReadOnlyView(roadmaps.Roadmap, menu_label="مسیرها",
                         display_name="مسیر", tier=Tier.LEARNER_CONTENT),
            ReadOnlyView(roadmaps.RoadmapNode, menu_label="گره‌های مسیر",
                         display_name="گره", tier=Tier.LEARNER_CONTENT),
            ReadOnlyView(roadmaps.RoadmapItemLesson, menu_label="درس‌های مسیر",
                         display_name="درس", tier=Tier.LEARNER_CONTENT),
            ReadOnlyView(roadmaps.RoadmapItemQuiz, menu_label="آزمون‌های مسیر",
                         display_name="آزمون", tier=Tier.LEARNER_CONTENT),
        ]),
        DropDown("امتحان نهایی", icon="fa fa-file-alt", views=[
            # Official curriculum material — no learner data; written by OWNER and CONTENT.
            FinalExamView(final_exam.FinalExam, menu_label="امتحان‌ها",
                          display_name="امتحان", tier=Tier.CURRICULUM),
            FinalExamQuestionView(final_exam.FinalExamQuestion, menu_label="سؤال‌ها",
                                  display_name="سؤال", tier=Tier.CURRICULUM),
            FinalExamReportView(final_exam.FinalExamQuestionReport, menu_label="گزارش‌های اشتباه",
                                display_name="گزارش", tier=Tier.CURRICULUM),
        ]),
        DropDown("یادگیری تطبیقی", icon="fa fa-diagram-project", views=[
            ReadOnlyView(adaptive_learning.LearningSession, menu_label="نشست‌های یادگیری",
                         display_name="نشست یادگیری", tier=Tier.LEARNER_CONTENT),
            # Book-derived lesson text, not learner-derived: the one row in this
            # group a content reviewer legitimately needs.
            ReadOnlyView(adaptive_learning.LessonVersion, menu_label="نسخه‌های درس",
                         display_name="نسخهٔ درس", tier=Tier.OPERATIONAL),
            ReadOnlyView(adaptive_learning.SkillMastery, menu_label="تسلط مهارت",
                         display_name="تسلط", tier=Tier.LEARNER_CONTENT),
            ReadOnlyView(adaptive_learning.AdaptationProposal, menu_label="پیشنهادهای تطبیق",
                         display_name="پیشنهاد", tier=Tier.LEARNER_CONTENT),
            ReadOnlyView(adaptive_learning.GenerationJob, menu_label="کارهای تولید",
                         display_name="کار تولید", tier=Tier.OPERATIONAL),
        ]),
        DropDown("امتیاز و انگیزش", icon="fa fa-trophy", views=[
            ReadOnlyView(progress.XpEvent, menu_label="رویدادهای امتیاز",
                         display_name="رویداد امتیاز", tier=Tier.OPERATIONAL),
            ReadOnlyView(progress.UserBadge, menu_label="نشان‌ها",
                         display_name="نشان", tier=Tier.OPERATIONAL),
            ReadOnlyView(daily_challenge.DailyChallenge, menu_label="چالش روزانه",
                         display_name="چالش", tier=Tier.OPERATIONAL),
            ReadOnlyView(notification.Notification, menu_label="اعلان‌ها",
                         display_name="اعلان", tier=Tier.LEARNER_CONTENT),
            ReadOnlyView(account.FocusSession, menu_label="نشست‌های تمرکز",
                         display_name="نشست تمرکز", tier=Tier.OPERATIONAL),
            ReadOnlyView(account.QuizResult, menu_label="نتایج آزمون",
                         display_name="نتیجه", tier=Tier.LEARNER_CONTENT),
        ]),
        DropDown("اشتراک و پرداخت", icon="fa fa-credit-card", views=[
            # Coupons are pricing configuration: the owner writes them and
            # support only reads them, like plans. Redemptions are money.
            DiscountCodeView(billing.DiscountCode, menu_label="کدهای تخفیف",
                             display_name="کد تخفیف", tier=Tier.OPERATIONAL),
            DiscountRedemptionView(billing.DiscountRedemption, menu_label="مصرف کدهای تخفیف",
                                   display_name="مصرف کد تخفیف", tier=Tier.BILLING),
            # Pricing configuration, not a learner's money: OPERATIONAL keeps it
            # owner-writable while `support` still edits the subscriptions below.
            PlanView(billing.Plan, menu_label="پلن‌ها", display_name="پلن",
                     tier=Tier.OPERATIONAL),
            SubscriptionView(billing.Subscription, menu_label="اشتراک‌ها",
                             display_name="اشتراک", tier=Tier.BILLING),
            PaymentView(billing.Payment, menu_label="پرداخت‌ها",
                        display_name="پرداخت", tier=Tier.BILLING),
            UsageCounterView(billing.UsageCounter, menu_label="مصرف",
                             display_name="مصرف", tier=Tier.BILLING),
            # Bamboo pricing is the owner's call, like plans; balances and the
            # ledger are a learner's money, where support answers tickets.
            CreditPackView(billing.CreditPack, menu_label="بسته‌های بامبو",
                           display_name="بستهٔ بامبو", tier=Tier.OPERATIONAL),
            FeatureCreditPriceView(billing.FeatureCreditPrice, menu_label="قیمت بامبویی",
                                   display_name="قیمت بامبویی", tier=Tier.OPERATIONAL),
            CreditLotView(billing.CreditLot, menu_label="موجودی بامبو (به تفکیک بسته)",
                          display_name="بستهٔ موجودی بامبو", tier=Tier.BILLING),
            CreditBalanceView(billing.CreditBalance,
                              menu_label="موجودی بامبو (قدیمی، قبل از مهاجرت)",
                              display_name="موجودی بامبو (قدیمی)", tier=Tier.BILLING),
            CreditLedgerEntryView(billing.CreditLedgerEntry, menu_label="دفتر بامبو",
                                  display_name="ردیف دفتر بامبو", tier=Tier.BILLING),
        ]),
        DropDown("اعلان‌ها", icon="fa fa-bell", views=[
            PushMessageView(push.PushMessage, menu_label="ارسال اعلان",
                            display_name="اعلان", tier=Tier.IDENTITY),
            DeviceView(push.Device, menu_label="دستگاه‌ها",
                       display_name="دستگاه", tier=Tier.IDENTITY),
        ]),
        DropDown("بازگشت کاربر", icon="fa fa-rotate-left", views=[
            MarketingFlowView(marketing.MarketingFlow, menu_label="فلوها",
                              display_name="فلو", tier=Tier.OPERATIONAL),
            MarketingStepView(marketing.MarketingStep, menu_label="گام‌ها و متن‌ها",
                              display_name="گام", tier=Tier.OPERATIONAL),
            MarketingSendView(marketing.MarketingSend, menu_label="ارسال‌ها",
                              display_name="ارسال", tier=Tier.IDENTITY),
            MarketingEventView(marketing.MarketingEvent, menu_label="کلیک‌ها",
                               display_name="رویداد", tier=Tier.IDENTITY),
        ]),
        WinbackDashboardView(),
        CampaignsView(),
        ActivationView(),
        DropDown("اپلیکیشن", icon="fa fa-mobile-screen", views=[
            # Build metadata, no learner data: OPERATIONAL, so every staff role
            # can see what is live and only `owner` can force an update.
            AppReleaseView(app_release.AppRelease, menu_label="نسخه‌های اپ",
                           display_name="نسخهٔ اپ", tier=Tier.OPERATIONAL),
        ]),
        DropDown("حسابرسی", icon="fa fa-clipboard-list", views=[
            AuditLogView(admin_audit.AdminAuditLog, menu_label="گزارش دسترسی",
                         display_name="رویداد حسابرسی"),
        ]),
    ]
