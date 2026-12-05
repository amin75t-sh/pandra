#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The four win-back flows and their Persian copy.

Copy is hand-written and stored by `seed_marketing_flows`; staff edit it in the
panel afterwards. Push copy stays short (tray-sized); inbox copy is longer.
"""
GRANT_QUESTION_COUNT = 5

FLOW_SEEDS: list[dict] = [
    {
        "key": "profile_incomplete",
        "title_fa": "پروفایل ناقص",
        "priority": 10,
        "steps": [
            {
                "step_index": 1, "delay_days": 1,
                "push_title": "پروفایلت یه قدم مونده",
                "push_body": "اسم و پایه‌ات رو کامل کن تا پاندرابات دقیق‌تر کمکت کنه.",
                "inbox_title": "پروفایلت یه قدم مونده",
                "inbox_body": "برای اینکه پاسخ‌ها با سطح و رشتهٔ خودت هماهنگ باشه، پروفایلت رو کامل کن.",
                "path": "/complete-profile",
            },
            {
                "step_index": 2, "delay_days": 3,
                "push_title": "پاندرابات منتظرته",
                "push_body": "۲۰ ثانیه وقت بذار و پروفایلت رو کامل کن.",
                "inbox_title": "پاندرابات منتظرته",
                "inbox_body": "یک قدم کوچیک مونده تا پاندرابات دقیقاً برای تو جواب بده.",
                "path": "/complete-profile",
            },
        ],
    },
    {
        "key": "expired_paid",
        "title_fa": "اشتراک تمام‌شده",
        "priority": 20,
        "steps": [
            {
                "step_index": 1, "delay_days": 2,
                "push_title": "بامبوی پلنت تموم شد",
                "push_body": "هر وقت خواستی، از همون جایی که بودی ادامه بده.",
                "inbox_title": "بامبوی پلنت تموم شد",
                "inbox_body": "پلنت به پایان رسید. مسیر و درس‌هات سر جاشونن؛ برای ادامه، پلنت رو تمدید کن.",
                "path": "/app/plans",
            },
            {
                "step_index": 2, "delay_days": 10,
                "push_title": "برنامهٔ درسیت منتظرته",
                "push_body": "پلنت رو تمدید کن و مسیرت رو ادامه بده.",
                "inbox_title": "برنامهٔ درسیت منتظرته",
                "inbox_body": "درس‌های این چند وقتت منتظرن. با تمدید پلن، از همون جایی که رها کردی ادامه بده.",
                "path": "/app/plans",
            },
        ],
    },
    {
        "key": "never_chatted",
        "title_fa": "هرگز-چت‌نکرده",
        "priority": 30,
        "steps": [
            {
                "step_index": 1, "delay_days": 2,
                "push_title": "اولین سؤالت رو بپرس",
                "push_body": "هر چی گیجت می‌کنه، همون‌جا بپرس؛ جواب با کتاب درسیته.",
                "inbox_title": "اولین سؤالت رو بپرس",
                "inbox_body": "یک سؤال از درس امروزت بپرس و جوابِ مبتنی بر کتابت رو ببین.",
                "path": "/app/tutor",
            },
            {
                "step_index": 2, "delay_days": 6,
                "push_title": "۲۰ ثانیه‌ای جواب بگیر",
                "push_body": "یک سؤال ساده از پاندرابات بپرس و تفاوت رو ببین.",
                "inbox_title": "۲۰ ثانیه‌ای جواب بگیر",
                "inbox_body": "پاندرابات همون‌جاست؛ کافیه یک سؤال بپرسی.",
                "path": "/app/tutor",
            },
        ],
    },
    {
        "key": "lapsed",
        "title_fa": "ساکت‌شده",
        "priority": 40,
        "steps": [
            {
                "step_index": 1, "delay_days": 7,
                "push_title": "درس‌هات منتظرتن",
                "push_body": "از همون جایی که رها کردی ادامه بده؛ فقط ۱۰ دقیقه.",
                "inbox_title": "درس‌هات منتظرتن",
                "inbox_body": "یک هفته‌ست خبری ازت نیست. با یک درس کوتاه، دوباره راه بیفت.",
                "path": "/app/home",
            },
            {
                "step_index": 2, "delay_days": 14,
                "push_title": "یه استراحت کافی بود",
                "push_body": "برگرد و با یک آزمون کوتاه دوباره راه بیفت.",
                "inbox_title": "یه استراحت کافی بود",
                "inbox_body": "دو هفته گذشت. یک آزمون کوتاه بده و ببین چقدر یادت مونده.",
                "path": "/app/home",
            },
            {
                "step_index": 3, "delay_days": 30,
                "push_title": "۵ سؤال بامبو هدیه",
                "push_body": "برگرد و با بامبوی هدیه، اولین سؤالت رو بپرس.",
                "inbox_title": "۵ سؤال بامبو هدیه",
                "inbox_body": "یک ماهه منتظرتیم. این ۵ سؤال بامبو هدیهٔ ماست؛ برگرد و شروع کن.",
                "path": "/app/home",
                "grant_questions": GRANT_QUESTION_COUNT,
            },
        ],
    },
]
