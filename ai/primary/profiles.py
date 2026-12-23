#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Per-subject segmentation profiles for primary grades 3–6 (9 subjects)."""
from typing import Dict

SUBJECT_IDS = (
    "quran", "gifts", "farsi", "writing", "math", "science",
    "social_studies", "thinking_research", "work_technology",
)

BASE_BUDGETS = {
    "explanation": (300, 800),
    "concept": (300, 800),
    "question": (50, 500),
    "exercise": (50, 500),
    "example": (200, 1000),
    "experiment": (300, 1200),
    "narrative": (500, 1000),
    "poetry": (20, 1000),
    "instruction": (50, 600),
    "activity": (100, 1000),
    "thinking_station": (50, 800),
    "vocabulary": (20, 600),
    "verse": (10, 600),
    "translation": (20, 700),
    "story": (300, 1000),
    "section": (1200, 3000),
}

SUBJECT_PROFILES: Dict[str, Dict] = {
    "quran": {
        "label": "آموزش قرآن", "default_kind": "verse",
        "section_keywords": ["بخوان و حفظ کن", "ترجمه", "پیام", "تمرین", "فعالیت"],
        "exercise_hints": {"تمرین", "فعالیت"},
        "special": ["preserve_arabic_exact", "pair_verse_translation"],
    },
    "gifts": {
        "label": "هدیه‌های آسمان", "default_kind": "story",
        "section_keywords": ["داستان", "پیام", "پرسش", "فعالیت", "با هم بیندیشیم"],
        "exercise_hints": {"پرسش", "فعالیت", "با هم بیندیشیم"},
        "special": ["story_context"],
    },
    "farsi": {
        "label": "فارسی", "default_kind": "narrative",
        "section_keywords": ["داستان", "شعر", "بخوان و حفظ کن", "واژه‌ها",
                             "درک مطلب", "دانش زبانی", "تمرین"],
        "exercise_hints": {"تمرین", "درک مطلب", "فعالیت"},
        "special": ["poetry", "paragraph_continuity"],
    },
    "writing": {
        "label": "نگارش", "default_kind": "instruction",
        "section_keywords": ["فرهنگ نوشتن", "تمرین", "فعالیت", "نگارش"],
        "exercise_hints": {"تمرین", "فرهنگ نوشتن", "فعالیت"},
        "special": ["answer_space"],
    },
    "math": {
        "label": "ریاضی", "default_kind": "explanation",
        "section_keywords": ["تمرین", "کار در کلاس", "فرهنگ نوشتن", "مرور فصل",
                             "مثال", "فعالیت", "حل"],
        "exercise_hints": {"تمرین", "کار در کلاس", "فرهنگ نوشتن", "مرور فصل", "فعالیت"},
        "special": ["fraction_aware", "question_figure_links", "worked_examples"],
    },
    "science": {
        "label": "علوم تجربی", "default_kind": "explanation",
        "section_keywords": ["فعالیت", "آزمایش", "کاوشگری", "ایستگاه فکر", "تمرین"],
        "exercise_hints": {"تمرین", "ایستگاه فکر"},
        "special": ["experiments", "thinking_station", "materials_steps"],
    },
    "social_studies": {
        "label": "مطالعات اجتماعی", "default_kind": "explanation",
        "section_keywords": ["فعالیت", "تمرین", "پرسش", "مفهوم", "نقشه"],
        "exercise_hints": {"تمرین", "فعالیت", "پرسش"},
        "special": ["maps", "image_questions"],
    },
    "thinking_research": {
        "label": "تفکر و پژوهش", "default_kind": "activity",
        "section_keywords": ["فعالیت", "موقعیت", "پیام", "تمرین"],
        "exercise_hints": {"تمرین"},
        "special": ["scenario_open_questions"],
    },
    "work_technology": {
        "label": "کار و فناوری", "default_kind": "instruction",
        "section_keywords": ["پروژه", "فعالیت", "ابزار", "تمرین"],
        "exercise_hints": {"تمرین"},
        "special": ["project_steps", "tools_safety"],
    },
}

BUDGET_BY_SUBJECT_KIND = {
    "farsi": {"narrative": (500, 1000), "poetry": (20, 1000)},
    "science": {"experiment": (300, 1200), "thinking_station": (50, 800)},
    "math": {"example": (200, 1000), "exercise": (50, 500), "question": (50, 500)},
    "writing": {"instruction": (50, 700), "exercise": (50, 600)},
    "thinking_research": {"activity": (100, 1200), "question": (50, 800)},
    "work_technology": {"instruction": (100, 1200)},
    "quran": {"verse": (10, 600), "translation": (20, 700)},
}


def get_profile(subject_id: str) -> Dict:
    if subject_id not in SUBJECT_PROFILES:
        raise ValueError(f"unknown primary subject_id: {subject_id!r}")
    profile = dict(SUBJECT_PROFILES[subject_id])
    profile["subject_id"] = subject_id
    profile.setdefault("special", [])
    profile.setdefault("section_keywords", [])
    profile.setdefault("exercise_hints", set())
    return profile


def budget_for(subject_id: str, kind: str):
    """Return `(min_chars, max_chars)` for a unit kind in a subject."""
    override = BUDGET_BY_SUBJECT_KIND.get(subject_id, {}).get(kind)
    if override:
        return override
    return BASE_BUDGETS.get(kind, (0, 1000))


def max_chars_for(subject_id: str, kind: str) -> int:
    return budget_for(subject_id, kind)[1]
