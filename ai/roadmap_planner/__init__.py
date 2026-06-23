#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Learning Roadmap Planner for the Persian educational RAG system.

Turns a student's request ("فصل ۱ رو از صفر یادم بده", "استوکیومتری رو یاد بگیرم")
into a clickable, step-by-step learning roadmap (JSON only) that the UI renders.
It does NOT teach the lesson -- each node is a click that later triggers RAG.

Inputs are assembled truthfully from the indexed book (chapters + glossary); we
never invent page numbers or section names.

Usage:
  python3 roadmap_planner.py "برای امتحان شیمی فصل ۱ برنامه بده"
  python3 roadmap_planner.py --role student "استوکیومتری رو یاد بگیرم"
"""
import re, json, sys
from ai.rag_clients import chat
from ai.logging_utils import get_logger, step
import ai.textbook_pipeline as TB

log = get_logger("ai.roadmap_planner")

import os as _os
GLOSSARY = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
                         "output", "glossary.json")

def book_index():
    """Truthful index from the book metadata (chapters only; no page invention)."""
    return {
        "book": TB.BOOK_META["book"],
        "grade": TB.BOOK_META["grade"],
        "subject": TB.BOOK_META["subject"],
        "chapters": [{"chapter": str(n), "title": t} for n, t, *_ in TB.CHAPTERS],
        "content_types": ["main_text", "concept", "did_you_know", "self_test",
                          "lets_think", "activity", "exercise", "equation",
                          "table", "figure_caption"],
    }

def glossary_terms():
    try:
        return [g["fa"] for g in json.load(open(GLOSSARY, encoding="utf-8"))]
    except FileNotFoundError:
        return []

SYS = """تو یک «طراح مسیر یادگیری» برای سامانه آموزشی فارسی هستی.
وظیفه‌ات ساختن یک نقشه راه یادگیری قابل کلیک برای دانش‌آموز است.

مهم:
- درس را همین حالا کامل آموزش نده و توضیح بلند نده.
- فقط یک نقشه راه ساختاریافته بساز که رابط کاربری به‌صورت مرحله‌های کلیک‌شدنی نشان دهد.
- از متادیتای کتاب و فهرست داده‌شده استفاده کن.
- شماره صفحه یا نام بخش را از خودت نساز مگر در متادیتا باشد.
- اگر درخواست بر اساس فصل است، همه گره‌ها داخل همان فصل بمانند مگر پیش‌نیاز لازم باشد.
- اگر درخواست بر اساس مفهوم/موضوع است، پیش‌نیازها را قبل از موضوع اصلی بیاور.
- برای آمادگی امتحان: خلاصه، اشتباه‌های رایج، مثال و تمرین را در اولویت بگذار.
- برای «از صفر / هیچی بلد نیستم»: level=beginner و از پایه شروع کن.
- تعداد گره‌ها بین ۴ تا ۸ باشد. همه فیلدهای قابل‌نمایش فارسی باشند.
- هر گره باید مستقلاً از کتاب قابل بازیابی باشد و retrieval_query و retrieval_queries داشته باشد.
- مسیر منطقی: پیش‌نیاز → مفهوم اصلی → مثال → تمرین → مرور/ایست بازرسی.
- لحن: دوستانه، ساده، روشن، انگیزه‌بخش، نه بچگانه.

فقط JSON معتبر مطابق دقیقاً همین اسکیمای خروجی بده. هیچ متن یا markdown خارج از JSON نیاور."""

SCHEMA_HINT = """خروجی دقیقاً این ساختار را داشته باشد:
{"type":"learning_roadmap","user_request":"...","detected_subject":"...",
"detected_book":"...","detected_grade":"...",
"detected_scope":{"chapter":"...","lesson":"...","topic":"..."},
"roadmap_title":"...","roadmap_summary":"...","level":"beginner|intermediate|exam_review",
"nodes":[{"id":"...","order":1,"header":"...","description":"...","learning_goal":"...",
"prerequisites":[],"estimated_difficulty":"easy|medium|hard",
"content_types_to_retrieve":["main_text","concept","example","exercise"],
"rag_task":{"action":"explain_step_by_step|solve_with_guidance|practice|review",
"retrieval_query":"...","retrieval_queries":["...","..."],
"filters":{"subject":"...","book":"...","grade":"...","chapter":"...","lesson":"...","topic":"..."},
"instruction_for_click":"..."},"completion_check":"..."}],
"next_action_label":"..."}"""

def _extract_json(s: str) -> dict:
    s = s.strip()
    if "```" in s:
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0) if m else s)

def plan_roadmap(user_request: str, role="student",
                 selected_book=None, selected_grade=None) -> dict:
    idx = book_index()
    payload = {
        "user_request": user_request,
        "role": role,
        "selected_book": selected_book or idx["book"],
        "selected_grade": selected_grade or idx["grade"],
        "available_subjects": [idx["subject"]],
        "book_index": idx,
        "glossary_terms": glossary_terms(),
    }
    user = (SCHEMA_HINT + "\n\nورودی:\n" +
            json.dumps(payload, ensure_ascii=False))
    msgs = [{"role": "system", "content": SYS}, {"role": "user", "content": user}]

    data = None
    with step("plan_roadmap", log, role=role, request=user_request[:80]):
        for attempt in range(2):                   # one retry on parse failure
            try:
                data = _extract_json(chat(msgs, max_tokens=4000, temperature=0.3))
                break
            except Exception as e:
                log.warning("plan_roadmap attempt %d failed: %s: %s",
                            attempt + 1, type(e).__name__, e)
                continue
    if data is None:                               # never crash / never emit empty
        log.error("plan_roadmap: both attempts failed -> could_not_generate_roadmap")
        return {"type": "learning_roadmap", "user_request": user_request,
                "error": "could_not_generate_roadmap", "nodes": [],
                "next_action_label": "دوباره تلاش کنید"}

    # minimal guarantees
    data.setdefault("type", "learning_roadmap")
    data.setdefault("user_request", user_request)
    data.setdefault("nodes", [])
    for i, n in enumerate(data["nodes"], 1):
        n.setdefault("order", i)
        n.setdefault("id", f"node_{i}")
    return data

if __name__ == "__main__":
    args = sys.argv[1:]
    role = "student"
    if "--role" in args:
        j = args.index("--role"); role = args[j + 1]; del args[j:j + 2]
    req = " ".join(args) or "برای امتحان شیمی فصل ۱ برنامه بده"
    print(json.dumps(plan_roadmap(req, role), ensure_ascii=False, indent=2))
