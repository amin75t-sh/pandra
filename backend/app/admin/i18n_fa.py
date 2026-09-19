#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Persian (fa) locale for the staff admin panel.

starlette-admin ships catalogs for de/en/fr/pt/ru/tr/zh only, and `fa` is not in
its ``SUPPORTED_LOCALES``. Rather than carry a .po/.mo toolchain for one locale,
this module registers a catalog built from a plain Python dict straight into the
library's translation registry, which is what both the Jinja ``_()`` global and
the Python-side ``lazy_gettext`` resolve through at render time.

Anything absent from ``CATALOG`` falls through to the original English string, so
a missing entry is a cosmetic gap, never an error.
"""
import gettext as _gettext_mod
import logging

log = logging.getLogger("admin.i18n")

LOCALE = "fa"

# starlette-admin message ids -> Persian. Placeholders (%(name)s, {count}) are
# part of the message id's contract and must survive translation verbatim.
CATALOG: dict[str, str] = {
    # --- chrome / navigation ---
    "Admin": "پنل مدیریت",
    "Administrator": "مدیر",
    "Welcome to": "خوش آمدید به",
    "Login to your account": "ورود به حساب کاربری",
    "Sign in": "ورود",
    "Logout": "خروج",
    "Username": "شماره موبایل",
    "Password": "گذرواژه",
    "Remember me": "مرا به خاطر بسپار",
    "Show password": "نمایش گذرواژه",
    "Take me home": "بازگشت به خانه",
    "Oops… You just found an error page": "خطایی رخ داد — این صفحه در دسترس نیست",
    "Something went wrong!": "مشکلی پیش آمد!",
    "Forbidden": "دسترسی مجاز نیست",
    "No data views are available.": "هیچ نمایی برای نمایش وجود ندارد.",
    # --- list page ---
    "Search": "جستجو",
    "Search in list": "جستجو در فهرست",
    "New %(name)s": "%(name)s جدید",
    "Add %(name)s": "افزودن %(name)s",
    "Edit %(name)s": "ویرایش %(name)s",
    "Create": "ایجاد",
    "Columns": "ستون‌ها",
    "Apply": "اعمال",
    "Reset": "بازنشانی",
    "Export": "خروجی",
    "Import": "ورودی",
    "Filter": "فیلتر",
    "Filters": "فیلترها",
    "Filters:": "فیلترها:",
    "Add filter": "افزودن فیلتر",
    "Remove filter": "حذف فیلتر",
    "Remove this filter": "حذف این فیلتر",
    "Apply filters": "اعمال فیلترها",
    "Add group": "افزودن گروه",
    "Remove group": "حذف گروه",
    "Group": "گروه",
    "Group logic": "منطق گروه",
    "Filter logic": "منطق فیلتر",
    "Clear all": "پاک کردن همه",
    "Clear selection": "لغو انتخاب",
    "Actions": "عملیات",
    "With selected": "با موارد انتخاب‌شده",
    "Please select at least one item": "حداقل یک مورد را انتخاب کنید",
    "Select all rows": "انتخاب همهٔ سطرها",
    "Select row": "انتخاب سطر",
    "Selected rows": "سطرهای انتخاب‌شده",
    "No data": "داده‌ای نیست",
    "No items": "موردی نیست",
    "Loading": "در حال بارگذاری",
    "Page size": "تعداد در هر صفحه",
    "Go to page": "رفتن به صفحه",
    "Current page": "صفحهٔ فعلی",
    "First": "نخست",
    "Last": "آخر",
    "Showing %(start)s to %(end)s of %(total)s entries": "نمایش %(start)s تا %(end)s از %(total)s مورد",
    "entries": "مورد",
    "total records": "کل رکوردها",
    "all records": "همهٔ رکوردها",
    "All": "همه",
    "all": "همه",
    "any": "هر کدام",
    "Show": "نمایش",
    # --- detail / form ---
    "Detail": "جزئیات",
    "View": "مشاهده",
    "Edit": "ویرایش",
    "Delete": "حذف",
    "Save": "ذخیره",
    "Save and add another": "ذخیره و افزودن مورد دیگر",
    "Save and continue editing": "ذخیره و ادامهٔ ویرایش",
    "Cancel": "انصراف",
    "Back": "بازگشت",
    "Close": "بستن",
    "Done": "انجام شد",
    "Field": "فیلد",
    "Fields": "فیلدها",
    "Value": "مقدار",
    "Values": "مقادیر",
    "Attribute": "ویژگی",
    "Result": "نتیجه",
    "Status": "وضعیت",
    "Row": "سطر",
    "Copy to clipboard": "کپی در حافظه",
    "Add item": "افزودن مورد",
    "Select a %(label)s": "یک %(label)s انتخاب کنید",
    "Browse": "انتخاب فایل",
    "Upload": "بارگذاری",
    "File": "فایل",
    "Filename": "نام فایل",
    "Preview": "پیش‌نمایش",
    "Format": "قالب",
    # --- confirmations / flash ---
    "Are you sure you want to delete this item?": "از حذف این مورد مطمئن هستید؟",
    "Are you sure you want to delete selected items?": "از حذف موارد انتخاب‌شده مطمئن هستید؟",
    "Yes, delete": "بله، حذف شود",
    "Yes, delete all": "بله، همه حذف شوند",
    "Yes, Proceed": "بله، ادامه بده",
    'The item "%(repr)s" was added successfully.': "مورد «%(repr)s» با موفقیت افزوده شد.",
    'The item "%(repr)s" was changed successfully.': "مورد «%(repr)s» با موفقیت ویرایش شد.",
    'The item "%(repr)s" was successfully deleted.': "مورد «%(repr)s» با موفقیت حذف شد.",
    'The field "%(label)s" of "%(repr)s" was updated successfully.': "فیلد «%(label)s» از «%(repr)s» با موفقیت به‌روز شد.",
    "Error": "خطا",
    "Errors": "خطاها",
    "error": "خطا",
    # --- validation ---
    "This field is required.": "تکمیل این فیلد الزامی است.",
    "At least one value is required": "حداقل یک مقدار لازم است",
    "Invalid input": "ورودی نامعتبر",
    "Invalid email address": "نشانی ایمیل نامعتبر است",
    "Invalid URL": "نشانی اینترنتی نامعتبر است",
    "Invalid UUID": "شناسهٔ UUID نامعتبر است",
    "Invalid color": "رنگ نامعتبر است",
    "Invalid action": "عملیات نامعتبر است",
    "%(raw)s is not a valid number": "%(raw)s عدد معتبری نیست",
    "Ensure this value is at least %(min)s": "این مقدار باید دست‌کم %(min)s باشد",
    "Ensure this value is at most %(max)s": "این مقدار باید حداکثر %(max)s باشد",
    "Ensure this value has at least %(min)d characters": "این مقدار باید دست‌کم %(min)d نویسه داشته باشد",
    "Ensure this value has at most %(max)d characters": "این مقدار باید حداکثر %(max)d نویسه داشته باشد",
    # --- filter operators ---
    "Equal": "برابر",
    "Equals": "برابر است با",
    "Not equal": "نابرابر",
    "Contains": "شامل",
    "Does not contain": "شامل نیست",
    "Starts with": "شروع می‌شود با",
    "Ends with": "پایان می‌یابد با",
    "Greater than": "بزرگ‌تر از",
    "Greater than or equal": "بزرگ‌تر یا مساوی",
    "Less than": "کوچک‌تر از",
    "Less than or equal": "کوچک‌تر یا مساوی",
    "Between": "بین",
    "Is true": "درست است",
    "Is false": "نادرست است",
    "Is null": "خالی است",
    "Is not null": "خالی نیست",
    "Is one of": "یکی از",
    "Is not one of": "هیچ‌کدام از",
    "Is in the past": "در گذشته",
    "Is in the future": "در آینده",
    "Is on": "در تاریخ",
    "Is at": "در ساعت",
    "Match": "تطبیق",
    "Scope": "دامنه",
    "Second value": "مقدار دوم",
    " AND ": " و ",
    " OR ": " یا ",
    "of:": "از:",
    "of the following:": "از موارد زیر:",
}


def _build_catalog():
    """A `babel.support.Translations` whose catalog is `CATALOG`.

    Built by hand rather than parsed from an .mo file, so the whole locale is one
    reviewable dict. `gettext.GNUTranslations` normally sets `_catalog` AND
    `plural` inside `_parse()`; constructing without a file pointer skips both,
    and `ngettext()` reads `self.plural` OUTSIDE its `except KeyError`, so a
    missing `plural` is an AttributeError on the first pluralized string. Set it.
    """
    from babel.support import Translations

    t = Translations(fp=None, domain="admin")
    t._catalog = dict(CATALOG)
    t.plural = lambda n: int(n != 1)          # Persian: same rule as English
    return t


def install() -> bool:
    """Register `fa` with starlette-admin. Returns True when it took effect.

    Without Babel the library's own `gettext` is the identity function and there
    is no registry to add to; the panel then renders its chrome in English, which
    is a degraded look and never a failure.
    """
    from starlette_admin import i18n

    if not hasattr(i18n, "translations"):
        log.warning("admin i18n: Babel is not installed — panel chrome stays English")
        return False
    i18n.translations[LOCALE] = _build_catalog()
    if LOCALE not in i18n.SUPPORTED_LOCALES:
        # Lets the locale survive a cookie/Accept-Language round trip, not just
        # the default: LocaleMiddleware validates those two sources against this
        # list before calling set_locale().
        i18n.SUPPORTED_LOCALES.append(LOCALE)
    return True


__all__ = ["CATALOG", "LOCALE", "install"]
