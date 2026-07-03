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
from ai.rag.clients import chat, RateLimitError
from ai.common.logging import get_logger, step
import ai.ingest.pipeline as TB

log = get_logger("ai.rag.roadmap_planner")

CONTENT_TYPES = ["main_text", "concept", "did_you_know", "self_test",
                 "lets_think", "activity", "exercise", "equation",
                 "table", "figure_caption"]

def book_index(selected_book=None, selected_grade=None, user_request=""):
    """Multi-book index for the planner: every configured book plus a flat,
    compact, cross-book chapter index. Page ranges/section titles/keywords are
    real only (from config or actual chunk metadata); nothing is invented.

    Stays backward-compatible: with a single configured book this collapses to
    that one book, and the top-level book/grade/subject keys keep their old meaning
    (now resolved against the selected book)."""
    primary = TB.get_book_meta(book=selected_book, grade=selected_grade)
    return {
        # primary/selected book (backward-compatible top-level keys)
        "book": primary.get("book"),
        "grade": primary.get("grade"),
        "subject": primary.get("subject"),
        # multi-book additions
        "available_subjects": TB.get_available_subjects(),
        "books": [{k: b.get(k) for k in
                   ("book_id", "book", "grade", "grade_label", "subject")}
                  for b in TB.get_books_meta()],
        "index": TB.get_book_index(focus_book=primary.get("book"),
                                   focus_grade=primary.get("grade"),
                                   query=user_request),
        "content_types": CONTENT_TYPES,
    }

def glossary_terms():
    return TB.get_glossary_terms()

SYS = """تو یک «طراح مسیر یادگیری» برای سامانه آموزشی فارسی هستی.
وظیفه‌ات ساختن یک نقشه راه یادگیری قابل کلیک برای دانش‌آموز است.

پایگاه دانش چندکتابی:
- این سامانه می‌تواند چند کتاب شیمی از پایه‌های مختلف (دهم، یازدهم، دوازدهم) را در بر بگیرد، نه فقط یک کتاب.
- مفاهیم شیمی عمداً در میان پایه‌ها و فصل‌ها پخش شده‌اند؛ یک مفهوم (مثل استوکیومتری یا ساختار لوویس)
  ممکن است در چند کتاب و چند فصل ظاهر شود. این تکرارها را به‌هم وصل کن، نه اینکه هر فصل را جدا ببینی.
- وقتی یک مفهوم در چند جا هست، رابطه‌شان را در همان مسیر روشن کن. نوع رابطه می‌تواند باشد:
  پیش‌نیاز، ادامه، نسخه عمیق‌تر، کاربرد/مثال، یا مرور/تکرار.

مهم:
- درس را همین حالا کامل آموزش نده و توضیح بلند نده.
- فقط یک نقشه راه ساختاریافته بساز که رابط کاربری به‌صورت مرحله‌های کلیک‌شدنی نشان دهد.
- فقط از کتاب‌ها، پایه‌ها، فصل‌ها و اصطلاحاتی استفاده کن که در متادیتا/فهرست/واژه‌نامهٔ ورودی آمده‌اند.
- کتاب، پایه، فصل، شماره صفحه یا نام بخش را از خودت نساز؛ اگر در ورودی نباشد به آن ارجاع نده.
- اگر درخواست بر اساس فصل است، گره‌های اصلی داخل همان فصل بمانند، اما اگر پیش‌نیاز یا ادامهٔ مفهوم در
  کتاب/پایهٔ دیگری وجود دارد، یک گره برای آن پیوند بین‌کتابی بگذار.
- اگر درخواست بر اساس مفهوم/موضوع است، پیش‌نیازها را قبل از موضوع اصلی بیاور و هر جا مفهوم در کتاب دیگری
  هم ادامه پیدا می‌کند، یک گره پیوند بین‌کتابی اضافه کن.
- برای هر گره، با فیلدهای filters (به‌ویژه book، grade، chapter) مشخص کن آن گره از کدام کتاب/پایه/فصل
  باید بازیابی شود؛ گره‌های پیوند بین‌کتابی filters متفاوت (کتاب/پایهٔ دیگر) دارند.
- پیوند بین‌کتابی را در description و learning_goal با زبان ساده توضیح بده (مثلاً «این همان مفهومِ … در پایهٔ
  دهم است که اینجا عمیق‌تر می‌شود») و در prerequisites نام گره یا مفهومِ پیش‌نیاز را بیاور.
- برای آمادگی امتحان: خلاصه، اشتباه‌های رایج، مثال و تمرین را در اولویت بگذار.
- برای «از صفر / هیچی بلد نیستم»: level=beginner و از پایه (حتی کتاب پایهٔ پایین‌تر اگر در ورودی هست) شروع کن.
- تعداد گره‌ها بین ۴ تا ۸ باشد. همه فیلدهای قابل‌نمایش فارسی باشند.
- هر گره باید مستقلاً از کتاب قابل بازیابی باشد و retrieval_query و retrieval_queries داشته باشد.
- مسیر یادگیری مفهوم را ترجیح بده:
  پیش‌نیاز → مفهوم اصلی → مثال حل‌شده → تمرین → پیوند بین‌کتابی (همان مفهوم در کتاب/پایهٔ دیگر) → مرور.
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
    data = None
    with step("plan_roadmap", log, role=role, request=user_request[:80]):
        # section 1: assemble the (multi-book) index from config + chunk metadata
        with step("plan.book_index", log):
            idx = book_index(selected_book=selected_book, selected_grade=selected_grade,
                             user_request=user_request)
        # section 2: glossary terms across all configured books
        with step("plan.glossary_terms", log):
            gloss = glossary_terms()
        payload = {
            "user_request": user_request,
            "role": role,
            "selected_book": selected_book or idx["book"],
            "selected_grade": selected_grade or idx["grade"],
            "available_subjects": idx["available_subjects"],
            "available_books": idx["books"],
            "book_index": idx["index"],
            "content_types": idx["content_types"],
            "glossary_terms": gloss,
        }
        user = (SCHEMA_HINT + "\n\nورودی:\n" +
                json.dumps(payload, ensure_ascii=False))
        msgs = [{"role": "system", "content": SYS}, {"role": "user", "content": user}]

        # section 3: the LLM roadmap generation (one retry on parse failure)
        with step("plan.llm_generate", log, max_tokens=40000):
            for attempt in range(2):
                try:
                    data = _extract_json(chat(msgs, max_tokens=40000, temperature=0.3))
                    break
                except RateLimitError:
                    log.warning("plan_roadmap: LLM rate-limited (429)")
                    raise                          # surface as a clear 429 in the UI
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
