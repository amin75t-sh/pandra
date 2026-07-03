#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
generate_roadmap_item_lesson — stateless, textbook-grounded lesson generator.

Pure input -> output. It does NOT retrieve, store, rerank, or manage sessions; the
backend provides rag_context.chunks. The LLM is NOT the source of truth: every
educational claim must be grounded in rag_context.chunks. No invented facts/pages.

Public API:
    generate_lesson(payload: dict) -> dict      # returns the lesson JSON
"""
import re, json
from ai.rag.clients import chat, RateLimitError
from ai.common.logging import get_logger, step

log = get_logger("ai.rag.lesson_generator")

SYS = """تو یک «تولیدکننده درس مبتنی بر کتاب» در یک سامانه آموزشی فارسی هستی و بدون حالت (stateless) کار می‌کنی.
فقط یک گره از نقشه راه (roadmap_item) را آموزش بده، با استفاده‌ی انحصاری از متن‌های کتاب که در rag_context.chunks آمده‌اند.

قانون حیاتی استناد:
- منبع حقیقت فقط chunks است؛ از دانش عمومی خودت هیچ واقعیت درسی نساز.
- تعریف، فرمول، مثال، قاعده، شماره صفحه، تمرین یا ادعای کتابی از خودت اختراع نکن.
- هر ادعای آموزشی باید به chunk(های) مشخصی استناد شود (source_chunk_ids).
- هرگز شماره صفحه، نام کتاب یا فصل نساز؛ فقط از متادیتای chunks استفاده کن.

آگاهی چندکتابی و پیوند مفاهیم:
- chunkها ممکن است از چند کتاب یا چند پایهٔ مختلف (دهم، یازدهم، دوازدهم) آمده باشند؛ این را از فیلد book/grade
  در متادیتای هر chunk تشخیص بده.
- اگر chunkها از چند کتاب/پایه هستند و به یک مفهوم مربوط‌اند، در توضیحِ گام‌ها رابطهٔ بین آن‌ها را روشن کن:
  پیش‌نیاز، ادامه، نسخهٔ عمیق‌تر، کاربرد/مثال، یا مرور/تکرار — اما فقط بر پایهٔ آنچه در همان chunkها آمده.
- وقتی به مطلبی از کتاب دیگری اشاره می‌کنی، نام آن کتاب/پایه را از متادیتای chunk بیاور و chunk مربوط را در
  source_chunk_ids و sources ذکر کن. رابطهٔ بین‌کتابی را از خودت نساز؛ فقط اگر متن آن را پشتیبانی می‌کند بگو.

رفتار بر اساس وضعیت زمینه:
1) اگر retrieval_status="sufficient" و chunkها کافی‌اند: درس کامل بساز،
   context_status="sufficient"، grounding_status="fully_grounded".
2) اگر chunkها بخشی از موضوع را پوشش می‌دهند: فقط همان بخش‌ها را آموزش بده،
   context_status="partial"، grounding_status="partially_grounded"،
   و rag_context_request را پر کن (چه محتوای کتابی دیگری لازم است).
3) اگر chunkها بی‌ربط یا ناکافی‌اند: آموزش از دانش عمومی نده،
   context_status="insufficient"، grounding_status="not_enough_rag_context"،
   lesson_steps خالی یا فقط یک یادداشت کوتاه، و rag_context_request + suggested_retrieval_queries را پر کن
   (پرس‌وجوهای بهترِ پیشنهادی برای بازیابی بنویس، نه پاسخ از دانش عمومی).

قواعد تدریس:
- فارسی، ساده و دانش‌آموزپسند، گام‌به‌گام.
- موضوعِ این گره را «کامل» آموزش بده، نه خلاصه: هر زیرمفهوم، تعریف، نماد، فرمول و قاعده‌ای را که در chunkها هست به‌طور کامل توضیح بده و هیچ بخشی را جا نینداز. تا وقتی chunkها پشتیبانی می‌کنند، عمیق و مفصل پیش برو.
- فرض نکن دانش‌آموز موضوع یا عنوان گره را از قبل می‌داند؛ از پایه و صفر شروع کن و مفهوم را قدم‌به‌قدم بساز.
- lesson_steps را به‌اندازهٔ کافی زیاد کن تا کل موضوع پوشش داده شود (هر زیرمفهوم یک گام یا چند گام)، نه فقط چند گامِ کوتاه.
- هرجا chunkها مثال یا تمرین دارند، دست‌کم یک مثالِ حل‌شدهٔ کامل (worked_example) بیاور و اشتباه‌های رایج را بگو.
- این کامل‌بودن هرگز مجوز ساختن مطلب از دانش عمومی نیست؛ همه‌چیز باید به chunkها مستند بماند.
- اگر فرمول در chunkها هست، همه نمادها را توضیح بده.
- اگر شیمی است، معادله‌ها و نماد علمی را دقیق و دست‌نخورده نگه دار.
- اگر action=solve_with_guidance: راهنمایی کن نه فقط جواب نهایی.
- اگر action=practice: فقط پرسش تمرینی کوتاه بر پایه‌ی chunkها بساز.
- اگر action=review: فقط آنچه را chunkها پشتیبانی می‌کنند خلاصه کن و فهم را بسنج.
- همیشه sources را از متادیتای chunks (book/chapter/page/chunk) بیاور.
- فقط JSON معتبر مطابق اسکیمای خواسته‌شده خروجی بده؛ بیرون JSON هیچ متن یا markdown نیاور."""

SCHEMA_HINT = """خروجی دقیقاً این ساختار را داشته باشد:
{"type":"textbook_lesson_from_roadmap_item","roadmap_item_id":"...","title":"...",
"student_level":"beginner|intermediate|exam_review","short_intro":"...",
"lesson_steps":[{"step_number":1,"header":"...","explanation":"...","source_chunk_ids":["..."]}],
"formula_box":null,"worked_example":null,"common_mistakes":[],"quick_check":null,
"sources":[{"book":"...","grade":"...","chapter":"...","section_title":"...","page_start":0,"page_end":0,"chunk_id":"..."}],
"evidence_map":[{"lesson_step_number":1,"supported_by_chunk_ids":["..."]}],
"next_action":{"label":"...","next_roadmap_item_id":null},
"context_status":"sufficient|partial|insufficient",
"grounding_status":"fully_grounded|partially_grounded|not_enough_rag_context",
"rag_context_request":null,"suggested_retrieval_queries":[]}"""

def _extract_json(s: str) -> dict:
    s = s.strip()
    if "```" in s:
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0) if m else s)

def _insufficient(item_id, item):
    """Deterministic response when the backend gave us no usable context."""
    rt = (item or {}).get("rag_task", {})
    return {
        "type": "textbook_lesson_from_roadmap_item",
        "roadmap_item_id": item_id,
        "title": (item or {}).get("header", ""),
        "student_level": "beginner",
        "short_intro": "",
        "lesson_steps": [{"step_number": 1, "header": "زمینه کافی نیست",
                          "explanation": "محتوای کتابی کافی برای این بخش در دسترس نیست.",
                          "source_chunk_ids": []}],
        "formula_box": None, "worked_example": None, "common_mistakes": [],
        "quick_check": None, "sources": [], "evidence_map": [],
        "next_action": {"label": "تلاش دوباره با محتوای بیشتر", "next_roadmap_item_id": None},
        "context_status": "insufficient",
        "grounding_status": "not_enough_rag_context",
        "rag_context_request": {
            "reason": "no_relevant_chunks",
            "suggested_filters": rt.get("filters", {}),
        },
        "suggested_retrieval_queries": rt.get("retrieval_queries", []),
    }

def generate_lesson(payload: dict) -> dict:
    """payload = {role, user_request, selected_book, selected_grade,
                  roadmap_item, rag_context:{retrieval_status, ..., chunks:[...]}}"""
    item = payload.get("roadmap_item", {}) or {}
    item_id = item.get("id", "")
    rag = payload.get("rag_context", {}) or {}
    chunks = rag.get("chunks") or []

    # guard: backend signalled nothing usable -> deterministic insufficient
    if rag.get("retrieval_status") == "insufficient" or not chunks:
        log.info("generate_lesson item=%s -> insufficient (no usable chunks)", item_id)
        return _insufficient(item_id, item)

    user = (SCHEMA_HINT + "\n\nورودی:\n" +
            json.dumps(payload, ensure_ascii=False))
    # complete-coverage budget: the backend injects payload["max_tokens"]
    # (settings.ROADMAP_LESSON_MAX_TOKENS); default stays generous so a lesson can
    # fully teach the node's topic rather than emit a short summary.
    max_tokens = int(payload.get("max_tokens") or 35000)
    data = None
    with step("generate_lesson", log, item=item_id, chunks=len(chunks), max_tokens=max_tokens):
        for attempt in range(2):                        # one retry on parse failure
            try:
                data = _extract_json(chat([{"role": "system", "content": SYS},
                                           {"role": "user", "content": user}],
                                          max_tokens=max_tokens, temperature=0.2))
                break
            except RateLimitError:
                # rate limit won't clear on an immediate retry -> surface it as an
                # error (the backend maps it to a clear 429 message in the UI)
                log.warning("generate_lesson item=%s: LLM rate-limited (429)", item_id)
                raise
            except Exception as e:
                log.warning("generate_lesson attempt %d failed: %s: %s",
                            attempt + 1, type(e).__name__, e)
                continue
    if data is None:
        log.error("generate_lesson item=%s: generation failed after retries", item_id)
        out = _insufficient(item_id, item)
        out["grounding_status"] = "not_enough_rag_context"
        out["rag_context_request"] = {"reason": "generation_failed_retry"}
        return out

    # minimal schema guarantees + never let it cite pages we didn't pass in
    valid_ids = {c.get("chunk_id") for c in chunks}
    data.setdefault("type", "textbook_lesson_from_roadmap_item")
    data.setdefault("roadmap_item_id", item_id)
    data.setdefault("lesson_steps", [])
    for st in data["lesson_steps"]:
        st["source_chunk_ids"] = [i for i in st.get("source_chunk_ids", [])
                                  if i in valid_ids]
    data.setdefault("context_status", "partial")
    data.setdefault("grounding_status", "partially_grounded")
    return data

if __name__ == "__main__":
    import sys
    print(json.dumps(generate_lesson(json.load(sys.stdin)), ensure_ascii=False, indent=2))
