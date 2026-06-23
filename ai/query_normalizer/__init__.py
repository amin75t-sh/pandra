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
from ai.rag_clients import chat
from ai.logging_utils import get_logger

log = get_logger("ai.query_normalizer")

GLOSSARY = "output/glossary.json"

# ---------- layer 1: deterministic normalization ---------------------------
def normalize_persian_query(t: str) -> str:
    t = t.replace("ي", "ی").replace("ك", "ک").replace("ـ", "")
    t = re.sub(r"\s+", " ", t).strip()
    # glue plural/suffix spacing: "اسید های" -> "اسیدهای", "یون ها" -> "یون‌ها"
    t = re.sub(r"(\S) (ها|های|هایی|هایم|هایت|تر|ترین)\b", r"\1\2", t)
    return t

def load_glossary():
    try:
        return json.load(open(GLOSSARY, encoding="utf-8"))
    except FileNotFoundError:
        return []

# ---------- layer 2: LLM correction + expansion ----------------------------
SYS = """تو یک نرمال‌ساز پرسش برای سامانه جست‌وجوی کتاب شیمی دبیرستان هستی.
وظیفه‌ات بازنویسی پرسش دانش‌آموز به یک پرس‌وجوی تمیزِ مناسب جست‌وجو است.
به پرسش پاسخ نده؛ فقط نرمال‌سازی، اصلاح و گسترش کن.

قواعد:
1) نرمال‌سازی فارسی: ي→ی، ك→ک، حذف کشیده، اصلاح فاصله‌ها، چسباندن جمع مانند «اسید های»→«اسیدهای».
2) تشخیص غلط‌های احتمالی اصطلاحات شیمی با کمک واژه‌نامه. مثال:
   «اسیدهای عالی»→«اسیدهای آلی»، «ترکیبات عالی»→«ترکیبات آلی».
   اما «عالی» را در بافت غیرشیمیایی کورکورانه به «آلی» تبدیل نکن.
3) اگر اصلاح بسیار محتمل است correction_applied=true بگذار.
4) اگر اصلاح نامطمئن است هر دو شکل اصلی و اصلاح‌شده را در retrieval_queries نگه دار.
5) چند پرس‌وجوی بازیابی بساز: اصل، نرمال‌شده، اصلاح‌شده، هم‌معنی‌های واژه‌نامه، و اصطلاحات مرتبط کتاب.

answer_prefix فقط یک یادداشت کوتاه (حداکثر یک جمله) است که اصلاح را به کاربر اطلاع
می‌دهد، مثل «با فرض اینکه منظور شما «اسیدهای آلی» است:». هرگز به پرسش پاسخ نده.

فقط JSON معتبر خروجی بده، دقیقاً با این کلیدها:
original_query, normalized_query, corrected_query, correction_applied (bool),
confidence (0..1), detected_issue, retrieval_queries (list), answer_prefix."""

def _extract_json(s: str) -> dict:
    s = s.strip()
    if "```" in s:                                  # strip code fences
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)               # first {...} block
    return json.loads(m.group(0) if m else s)

def normalize_query(question: str) -> dict:
    norm = normalize_persian_query(question)
    terms = [g["fa"] for g in load_glossary()]
    user = (f"پرسش دانش‌آموز: «{question}»\n"
            f"نسخه نرمال‌شده (مرجع): «{norm}»\n\n"
            f"اصطلاحات واژه‌نامه:\n{'، '.join(terms)}")
    log.info("normalize_query: %r", question[:80])
    try:
        data = _extract_json(chat([{"role": "system", "content": SYS},
                                   {"role": "user", "content": user}],
                                  max_tokens=500, temperature=0.0))
    except Exception as e:
        log.warning("normalize_query failed, using deterministic fallback: %s: %s",
                    type(e).__name__, e)
        data = {}                                    # graceful fallback below

    # enforce schema + merge with deterministic results
    data.setdefault("original_query", question)
    data["normalized_query"] = norm                  # trust the deterministic one
    data.setdefault("corrected_query", norm)
    data.setdefault("correction_applied", data["corrected_query"] != norm)
    data.setdefault("confidence", 0.5)
    data.setdefault("detected_issue", "")
    data.setdefault("answer_prefix", "")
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
