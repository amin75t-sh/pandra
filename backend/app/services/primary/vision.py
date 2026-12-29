#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Primary V2 vision: independent prompt, strict scope conflict detection.

The learner's photo is input data, not corpus content. Readings stay inside the
same primary scope; a conflicting grade/subject becomes a clarification instead
of silently searching another grade or falling back to V1.
"""
import base64
import json
import re
from pathlib import Path
from string import Template
from typing import Dict, List, Optional

from ai.primary.scope import Scope
from backend.app.services.primary.access import (
    GRADE_LABELS, SUBJECT_LABELS, normalize_primary_grade, normalize_primary_subject,
)

PROMPT_PATH = Path(__file__).resolve().parents[4] / "ai" / "primary" / "prompts" / "vision.yaml"
_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$")
_HIGH_SCHOOL_GRADE = re.compile(r"(دهم|یازدهم|دوازدهم|10|11|12)")
_HIGH_SCHOOL_SUBJECT = ("شیمی", "فیزیک", "زیست", "عربی", "دین و زندگی", "حسابان",
                        "هندسه", "آمار و احتمال", "فلسفه", "منطق", "اقتصاد",
                        "جامعه", "روان", "زبان انگلیسی", "تاریخ معاصر")
_DEFAULT_PROMPT = {
    "version": "primary_vision_v1",
    "grade_bands": {
        "3-4": {"guidance": "زبان خواندن را ساده و کوتاه بنویس."},
        "5-6": {"guidance": "خواندن را دقیق و روشن بنویس."},
    },
    "system_template": (
        "تو تصویر دانش‌آموز دبستان را می‌خوانی. پایه: $grade_label درس: $subject_label\n"
        "فقط JSON با کلیدهای kind, reading, subject, grade_hint, topics, questions, data, "
        "verbatim, query, unclear برگردان. اگر خوانا نیست kind=unreadable.\n$guidance\n"
    ),
}


def _load_config(path: Optional[Path] = None) -> Dict:
    prompt_path = Path(path or PROMPT_PATH)
    if prompt_path.exists():
        try:
            import yaml
            data = yaml.safe_load(prompt_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("system_template"):
                return data
        except Exception:  # noqa: BLE001
            pass
    return _DEFAULT_PROMPT


def _default_vision_provider(messages: List[Dict]) -> str:
    from ai.rag.vision import VISION_MAX_TOKENS, VISION_MODEL, _post_chat
    payload = {
        "model": VISION_MODEL,
        "messages": messages,
        "max_tokens": VISION_MAX_TOKENS,
        "temperature": 0.0,
        "reasoning_effort": "none",
    }
    response = _post_chat(payload)
    choice = (response.get("choices") or [{}])[0]
    if choice.get("finish_reason") != "stop":
        from ai.rag.vision import VisionError
        raise VisionError("primary vision reply incomplete")
    return (choice.get("message") or {}).get("content") or ""


def get_primary_vision_provider():
    """Injected in tests; production posts to the shared vision gateway."""
    return _default_vision_provider


def _parse_json(content) -> Dict:
    if isinstance(content, dict):
        return dict(content)
    body = _FENCE.sub("", str(content or "").strip())
    try:
        data = json.loads(body)
    except (ValueError, TypeError) as exc:
        from ai.rag.vision import VisionError
        raise VisionError(f"primary vision reply is not JSON: {exc}") from exc
    if not isinstance(data, dict):
        from ai.rag.vision import VisionError
        raise VisionError("primary vision reply is not an object")
    return data


def _normalize_reading(raw: Dict) -> Dict:
    data = dict(raw or {})
    kind = str(data.get("kind") or "other")
    if kind not in ("problem", "textbook_page", "chart", "other", "unreadable"):
        kind = "other"
    if kind == "unreadable":
        return {"kind": "unreadable"}
    reading = str(data.get("reading") or "").strip()
    if not reading:
        from ai.rag.vision import VisionError
        raise VisionError("readable vision reply has no reading text")
    return {
        "kind": kind,
        "reading": reading,
        "subject": str(data.get("subject") or "").strip(),
        "grade_hint": str(data.get("grade_hint") or "").strip(),
        "topics": [str(t).strip() for t in (data.get("topics") or []) if str(t).strip()],
        "questions": list(data.get("questions") or []),
        "data": dict(data.get("data") or {}) if isinstance(data.get("data"), dict) else {},
        "verbatim": [str(v) for v in (data.get("verbatim") or [])],
        "query": str(data.get("query") or "").strip(),
        "unclear": [str(u) for u in (data.get("unclear") or [])],
    }


def _conflict(reading: Dict, scope: Scope) -> Optional[str]:
    hint = reading.get("grade_hint") or ""
    if hint:
        normalized = normalize_primary_grade(hint)
        if normalized is not None:
            if normalized != scope.grade:
                return f"grade_mismatch:{normalized}"
        elif _HIGH_SCHOOL_GRADE.search(hint):
            return "grade_mismatch:high_school"
    subject_raw = reading.get("subject") or ""
    if subject_raw:
        normalized_subject = normalize_primary_subject(subject_raw)
        if normalized_subject is not None:
            if normalized_subject != scope.subject_id:
                return f"subject_mismatch:{normalized_subject}"
        elif any(token in subject_raw for token in _HIGH_SCHOOL_SUBJECT):
            return "subject_mismatch:high_school"
    return None


def _messages(cfg: Dict, scope: Scope, user_text: str) -> List[Dict]:
    band = "3-4" if str(scope.grade) in ("3", "4") else "5-6"
    band_cfg = (cfg.get("grade_bands") or {}).get(band, {})
    template = Template(cfg.get("system_template") or _DEFAULT_PROMPT["system_template"])
    system = template.safe_substitute(
        grade_label=GRADE_LABELS.get(str(scope.grade), str(scope.grade)),
        subject_label=SUBJECT_LABELS.get(scope.subject_id, scope.subject_id),
        guidance=band_cfg.get("guidance", ""),
    )
    return [{"role": "system", "content": system},
            {"role": "user", "content": user_text or "این تصویر را بخوان."}]


class PrimaryVisionService:
    def __init__(self, provider=None, prompt_path=None):
        self.provider = provider
        self.prompt_cfg = _load_config(prompt_path)

    def _call(self, messages: List[Dict]) -> str:
        provider = self.provider or get_primary_vision_provider()
        if provider is None:
            return ""
        if hasattr(provider, "read"):
            return provider.read(messages)
        return provider(messages)

    def read_primary(self, attachment, scope: Scope, user_text: str) -> Dict:
        """Read an owned attachment inside a fixed primary scope.

        Returns a reading dict with `source` and `action` (pending|clarify).
        Raises ImageUnreadable for an unreadable photo.
        """
        from backend.app.services import attachment_store
        from backend.app.services.image_reading_service import ImageUnreadable

        raw = attachment_store.read_bytes(attachment.id)
        b64 = base64.b64encode(raw).decode()
        messages = _messages(self.prompt_cfg, scope, user_text)
        messages.append({
            "role": "user",
            "content": [
                {"type": "image_url",
                 "image_url": {"url": f"data:{getattr(attachment, 'mime', 'image/jpeg') or 'image/jpeg'};base64,{b64}"}},
            ],
        })
        content = self._call(messages)
        reading = _normalize_reading(_parse_json(content))
        if reading["kind"] == "unreadable":
            raise ImageUnreadable()
        source = {
            "kind": "user_attachment",
            "attachment_id": getattr(attachment, "id", None),
            "book_id": scope.book_id,
            "release_id": scope.release_id,
            "grade": scope.grade,
            "subject_id": scope.subject_id,
            "sha256": getattr(attachment, "sha256", None),
        }
        conflict = _conflict(reading, scope)
        reading["source"] = source
        reading["scope"] = scope.to_dict()
        reading["action"] = "clarify" if conflict else "pending"
        reading["conflict"] = conflict
        reading["status"] = "pending"
        return reading

    def revise_primary(self, previous: Dict, correction: str, scope: Scope) -> Dict:
        """Re-derive a reading from the student's correction in the same scope."""
        from backend.app.services.image_reading_service import ImageUnreadable
        prompt = (
            "خواندن قبلی تصویر:\n" + json.dumps(
                {k: previous.get(k) for k in ("reading", "verbatim", "subject",
                                              "grade_hint", "topics", "data", "query")},
                ensure_ascii=False)
            + f"\nتصحیح دانش‌آموز: {correction}\n"
            "فقط JSON کامل خواندن اصلاح‌شده را با همان کلیدها برگردان."
        )
        messages = _messages(self.prompt_cfg, scope, prompt)
        content = self._call(messages)
        reading = _normalize_reading(_parse_json(content))
        if reading["kind"] == "unreadable":
            raise ImageUnreadable()
        conflict = _conflict(reading, scope)
        reading["source"] = dict(previous.get("source") or {}) or {
            "kind": "user_attachment", "book_id": scope.book_id,
            "release_id": scope.release_id, "grade": scope.grade,
            "subject_id": scope.subject_id,
        }
        reading["scope"] = scope.to_dict()
        reading["action"] = "clarify" if conflict else "pending"
        reading["conflict"] = conflict
        reading["status"] = "corrected"
        return reading

    def read_primary_neutral(self, attachment, *, user, user_text: str = "",
                             settings_obj=None, release_loader=None) -> Dict:
        """Grade-aware, subject-neutral read for initial routing before a subject
        is picked. Never falls back to V1 and enforces flag/allowlist/release."""
        from backend.app.config import settings as _default_settings
        from backend.app.services import attachment_store
        from backend.app.services.image_reading_service import ImageUnreadable
        from backend.app.services.primary.access import (
            PrimaryDomainError,
            configured_grades,
            load_primary_release,
            primary_grade_of,
            user_allowed,
        )

        s = settings_obj or _default_settings
        user_grade = primary_grade_of(user)
        if user_grade is None:
            raise PrimaryDomainError(
                "PRIMARY_GRADE_REQUIRED", 400, "پایه دبستان برای این حساب تنظیم نشده است."
            )
        if not getattr(s, "PRIMARY_V2_ENABLED", False):
            raise PrimaryDomainError(
                "PRIMARY_DISABLED", 403, "قابلیت پایه‌های دبستان در حال حاضر فعال نیست."
            )
        if not user_allowed(user, s):
            raise PrimaryDomainError(
                "PRIMARY_NOT_ALLOWED", 403, "دسترسی به محتوای دبستان برای این حساب فعال نیست."
            )
        if user_grade not in configured_grades(s):
            raise PrimaryDomainError(
                "PRIMARY_GRADE_DISABLED", 403, "پایه تحصیلی شما در حال حاضر پشتیبانی نمی‌شود."
            )
        release = load_primary_release(s, release_loader)
        if release is None:
            raise PrimaryDomainError(
                "PRIMARY_RELEASE_UNAVAILABLE", 503, "نسخه محتوای دبستان در دسترس نیست."
            )

        raw = attachment_store.read_bytes(attachment.id)
        b64 = base64.b64encode(raw).decode()
        band = "3-4" if str(user_grade) in ("3", "4") else "5-6"
        band_cfg = (self.prompt_cfg.get("grade_bands") or {}).get(band, {})
        tmpl_text = (
            self.prompt_cfg.get("neutral_template")
            or _DEFAULT_PROMPT["system_template"]
        )
        system = Template(tmpl_text).safe_substitute(
            grade_label=GRADE_LABELS.get(str(user_grade), str(user_grade)),
            subject_label="نامشخص",
            guidance=band_cfg.get("guidance", ""),
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_text or "این تصویر را بخوان."},
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{getattr(attachment, 'mime', 'image/jpeg') or 'image/jpeg'};base64,{b64}"
                        },
                    }
                ],
            },
        ]
        content = self._call(messages)
        reading = _normalize_reading(_parse_json(content))
        if reading["kind"] == "unreadable":
            raise ImageUnreadable()
        reading["source"] = {
            "kind": "user_attachment",
            "attachment_id": getattr(attachment, "id", None),
            "release_id": release.release_id,
            "grade": user_grade,
            "sha256": getattr(attachment, "sha256", None),
        }
        reading["action"] = "pending"
        reading["conflict"] = None
        reading["status"] = "pending"
        return reading
