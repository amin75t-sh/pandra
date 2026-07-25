#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Query normalizer for the Persian chemistry RAG system.

Rewrites a student's (often messy) question into clean textbook-search queries
BEFORE retrieval. It does NOT answer the question.

Two layers:
  1) deterministic Persian normalization (ي/ك, tatweel, spacing, plural gluing)
  2) the chat LLM (Qwen) for typo/term correction + query expansion, grounded in
     the textbook glossary, returning the strict JSON schema.

Usage:
  python3 query_normalizer.py "اسید های عالی چیا هستن"
"""
import re, json, sys
from ai.rag.clients import chat
from ai.common.logging import get_logger, step
from ai.config import get_glossary_terms

log = get_logger("ai.rag.query_normalizer")

# ---------- layer 1: deterministic normalization ---------------------------
def normalize_persian_query(t: str) -> str:
    t = t.replace("ي", "ی").replace("ك", "ک").replace("ـ", "")
    t = re.sub(r"\s+", " ", t).strip()
    # glue plural/suffix spacing: "اسید های" -> "اسیدهای", "یون ها" -> "یون‌ها"
    t = re.sub(r"(\S) (ها|های|هایی|هایم|هایت|تر|ترین)\b", r"\1\2", t)
    return t

# ---------- layer 2: LLM correction + expansion ----------------------------
# Subject-specific hints keep the corrector honest per domain. شیمی keeps its
# original typo example; other subjects get their own so we never nudge a math
# query toward chemistry terms (which made "تابع" get tagged as "تابع شیمیایی").
_SUBJECT_HINTS = {
    "شیمی": ("مثال: «اسیدهای عالی»→«اسیدهای آلی»، «ترکیبات عالی»→«ترکیبات آلی». "
             "اما «عالی» را در بافت غیرشیمیایی کورکورانه به «آلی» تبدیل نکن.",
             "استوکیومتری", "«مول و جرم مولی»", "«با فرض اینکه منظور شما «اسیدهای آلی» است:»"),
    "ریاضی": ("مثال: «مشطق»→«مشتق»، «انتگرال گیری»→«انتگرال‌گیری». اصطلاح ریاضی را به "
              "اصطلاح غیرریاضی تبدیل نکن.",
              "مشتق", "«حد و پیوستگی»", "«با فرض اینکه منظور شما «مشتق تابع» است:»"),
    "فارسی": ("مثال: «قلمرو ادبیی»→«قلمرو ادبی»، «آرایه های ادبی»→«آرایه‌های ادبی». "
              "اصطلاح ادبی (آرایه، قلمرو، بیت، مصراع) را به اصطلاح غیرادبی تبدیل نکن.",
              "آرایه‌های ادبی", "«قلمرو زبانی/ادبی/فکری»", "«با فرض اینکه منظور شما «آرایهٔ ادبی» است:»"),
}

def _build_sys(subject: str | None) -> str:
    domain = f"کتاب‌های {subject} دبیرستان" if subject else "کتاب‌های درسی دبیرستان"
    hint, concept, prereq, prefix_ex = _SUBJECT_HINTS.get(
        subject or "", ("اصطلاحات تخصصی را با کمک واژه‌نامه اصلاح کن و اصطلاح یک درس را "
                        "به درس دیگری تبدیل نکن.", "یک مفهوم", "«پیش‌نیاز آن مفهوم»",
                        "«با فرض اینکه منظور شما X است:»"))
    return f"""تو یک نرمال‌ساز پرسش برای سامانه جست‌وجوی {domain} هستی.
این سامانه می‌تواند چند کتاب از پایه‌های مختلف (دهم، یازدهم، دوازدهم) را در بر بگیرد،
نه فقط یک کتاب یا یک پایه. یک مفهوم ممکن است در چند کتاب و چند فصل تکرار شده باشد؛
پرس‌وجوها باید طوری ساخته شوند که این مفهوم را در هر کتابی که آمده پیدا کنند.
وظیفه‌ات بازنویسی پرسش دانش‌آموز به پرس‌وجوهای تمیزِ مناسب جست‌وجو است.
به پرسش پاسخ نده؛ فقط نرمال‌سازی، اصلاح و گسترش کن.

قواعد:
1) نرمال‌سازی فارسی: ي→ی، ك→ک، حذف کشیده، اصلاح فاصله‌ها، چسباندن جمع مانند «اسید های»→«اسیدهای».
2) تشخیص غلط‌های احتمالی اصطلاحات این درس با کمک واژه‌نامه. {hint}
3) اگر اصلاح بسیار محتمل است correction_applied=true بگذار.
4) اگر اصلاح نامطمئن است هر دو شکل اصلی و اصلاح‌شده را در retrieval_queries نگه دار.
5) چند پرس‌وجوی بازیابی بساز: اصل، نرمال‌شده، اصلاح‌شده، هم‌معنی‌های واژه‌نامه، و اصطلاحات مرتبط کتاب.
6) پرس‌وجوها را به یک کتاب یا یک پایه قفل نکن؛ چون ممکن است مفهوم در چند کتاب باشد،
   پرس‌وجوهایی بساز که فرمول کلی و نام استانداردِ مفهوم را هم پوشش دهند تا در همه کتاب‌ها بازیابی شود.
7) اگر مفهوم پیش‌نیاز یا نسخه ساده‌تری در پایه پایین‌تر دارد، یک پرس‌وجوی مرتبط برای آن پیش‌نیاز هم اضافه کن
   (مثلاً برای «{concept}» پرس‌وجوی {prereq} را هم بیاور)، اما اصطلاح یا کتابی که وجود ندارد از خودت نساز.

answer_prefix فقط یک یادداشت کوتاه (حداکثر یک جمله) است که اصلاح را به کاربر اطلاع
می‌دهد، مثل {prefix_ex}. هرگز به پرسش پاسخ نده. اگر هیچ اصلاحی لازم نبود، answer_prefix را خالی بگذار.

قاعدهٔ roadmap: اگر پرسش یک «درخواستِ یادگیریِ یک موضوعِ گسترده» باشد (مثل «... را
کامل توضیح بده»، «از صفر یاد بگیرم»، «بهم درس بده»)، roadmap_worthy=true،
roadmap_title یک عنوانِ کوتاه و تمیز برای آن موضوع باشد (مثل «موازنهٔ معادله‌های
شیمیایی»)، و roadmap_closing_line یک جملهٔ مودبانهٔ فارسی باشد که در پایانِ پاسخ از
دانش‌آموز می‌پرسد آیا می‌خواهد نقشهٔ راهِ کاملِ این موضوع ساخته شود (مثلاً: «این
موضوع گسترده‌تر از یک پاسخ است؛ می‌خواهی نقشهٔ راه کاملش را برات بسازم؟»). برای
پرسش‌های کوتاه و نقطه‌ای (یک تعریف/یک عدد) roadmap_worthy=false و roadmap_title و
roadmap_closing_line را خالی بگذار.

فقط JSON معتبر خروجی بده، دقیقاً با این کلیدها:
original_query, normalized_query, corrected_query, correction_applied (bool),
confidence (0..1), detected_issue, retrieval_queries (list), answer_prefix,
roadmap_worthy (bool), roadmap_title, roadmap_closing_line."""

def _extract_json(s: str) -> dict:
    s = s.strip()
    if "```" in s:                                  # strip code fences
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)               # first {...} block
    return json.loads(m.group(0) if m else s)

def normalize_query(question: str, subject: str | None = None) -> dict:
    with step("normalize_query", log, question=question[:80]):
        # section 1: deterministic Persian normalization + glossary lookup
        with step("normalize.deterministic", log):
            norm = normalize_persian_query(question)
            terms = get_glossary_terms()    # across all configured books (no invention)
        user = (f"پرسش دانش‌آموز: «{question}»\n"
                f"نسخه نرمال‌شده (مرجع): «{norm}»\n\n"
                f"اصطلاحات واژه‌نامه:\n{'، '.join(terms)}")
        # section 2: LLM typo-correction + query expansion (graceful fallback)
        with step("normalize.llm", log):
            try:
                data = _extract_json(chat([{"role": "system", "content": _build_sys(subject)},
                                           {"role": "user", "content": user}],
                                          max_tokens=500, temperature=0.0))
            except Exception as e:
                log.warning("normalize_query failed, using deterministic fallback: %s: %s",
                            type(e).__name__, e)
                data = {}                            # graceful fallback below

    # enforce schema + merge with deterministic results
    data.setdefault("original_query", question)
    data["normalized_query"] = norm                  # trust the deterministic one
    data.setdefault("corrected_query", norm)
    data.setdefault("correction_applied", data["corrected_query"] != norm)
    data.setdefault("confidence", 0.5)
    data.setdefault("detected_issue", "")
    data.setdefault("answer_prefix", "")
    data["roadmap_worthy"] = bool(data.get("roadmap_worthy"))
    data["roadmap_title"] = str(data.get("roadmap_title") or "").strip()
    data["roadmap_closing_line"] = str(data.get("roadmap_closing_line") or "").strip()
    rq = data.get("retrieval_queries") or []
    for q in (data["corrected_query"], norm, question):  # always include the basics
        if q and q not in rq:
            rq.insert(0, q)
    # dedup preserving order
    seen, out = set(), []
    for q in rq:
        if q and q not in seen:
            seen.add(q); out.append(q)
    data["retrieval_queries"] = out
    return data

if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "اسید های عالی چیا هستن"
    print(json.dumps(normalize_query(q), ensure_ascii=False, indent=2))
