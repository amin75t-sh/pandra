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
from ai.config import get_glossary_terms, get_prompt, render_prompt

log = get_logger("ai.rag.query_normalizer")

# ---------- layer 1: deterministic normalization ---------------------------
def normalize_persian_query(t: str) -> str:
    t = t.replace("ي", "ی").replace("ك", "ک").replace("ـ", "")
    t = re.sub(r"\s+", " ", t).strip()
    # glue plural/suffix spacing: "اسید های" -> "اسیدهای", "یون ها" -> "یون‌ها"
    t = re.sub(r"(\S) (ها|های|هایی|هایم|هایت|تر|ترین)\b", r"\1\2", t)
    return t

# ---------- layer 2: LLM correction + expansion ----------------------------
# Subject-specific hints keep the corrector honest per domain (ai/config/prompts.yaml
# query_normalizer.subject_hints). شیمی keeps its original typo example; other
# subjects get their own so we never nudge a math query toward chemistry terms
# (which made "تابع" get tagged as "تابع شیمیایی").

def _build_sys(subject: str | None) -> str:
    domain = f"کتاب‌های {subject} دبیرستان" if subject else "کتاب‌های درسی دبیرستان"
    hints = get_prompt("query_normalizer.subject_hints")
    h = hints.get(subject or "", get_prompt("query_normalizer.default_hint"))
    return render_prompt("query_normalizer.system", domain=domain, hint=h["hint"],
                          concept=h["concept"], prereq=h["prereq"], prefix_ex=h["prefix_ex"])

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
        # A photographed exam sheet can be 1500+ characters. Up to 400 chars
        # is enough for typo correction/expansion, and a longer prompt makes
        # the model's JSON reply run past max_tokens (answer INCOMPLETE).
        q_llm = (question or "")[:400]
        norm_llm = norm[:400]
        user = (f"پرسش دانش‌آموز: «{q_llm}»\n"
                f"نسخه نرمال‌شده (مرجع): «{norm_llm}»\n\n"
                f"اصطلاحات واژه‌نامه:\n{'، '.join(terms)}")
        # section 2: LLM typo-correction + query expansion (graceful fallback)
        with step("normalize.llm", log):
            try:
                data = _extract_json(chat([{"role": "system", "content": _build_sys(subject)},
                                           {"role": "user", "content": user}],
                                          max_tokens=700, temperature=0.0))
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
    # Compatibility fields stay present for legacy callers, but educational
    # planning now belongs exclusively to Turn Planner.
    data["roadmap_worthy"] = False
    data["roadmap_title"] = ""
    data["roadmap_closing_line"] = ""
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
