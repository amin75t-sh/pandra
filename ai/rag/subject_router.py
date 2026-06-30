#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Subject/Book Retrieval Router for the Persian educational RAG system.

Given a user's query plus any UI selections (subject / book / grade), it decides
which subject COLLECTION and which BOOK SCOPE retrieval should use -- or that the
user must be asked a short clarification question. It never retrieves and never
answers; it only plans the route.

Design:
  * Explicit selections (book, subject, subject+grade) are resolved DETERMINISTICALLY
    -- they are authoritative and need no model call.
  * When the subject must be INFERRED from a free-text query (concept-only,
    grade-only, ambiguous, comparison), the chat LLM decides status/subject/grade/
    scope, and the result is then re-grounded deterministically against the real
    available books (so the model can never invent a book or an unavailable subject).

Public API:
    route(user_query, user_selected_subject=None,
          user_selected_book=None, user_selected_grade=None) -> dict   # the route JSON

Usage:
    python3 -m ai.rag.subject_router "استوکیومتری رو یاد بده"
    python3 -m ai.rag.subject_router --subject شیمی --grade 10 "فصل اول"
"""
import re, json, sys
import ai.config as CFG
from ai.rag.clients import chat
from ai.rag.query_normalizer import normalize_persian_query
from ai.common.logging import get_logger, step

log = get_logger("ai.rag.subject_router")

DEFAULT_Q = "لطفاً مشخص کنید سؤال شما مربوط به کدام درس و کدام کتاب است؟"

_GRADE_MAP = {"دهم": "10", "یازدهم": "11", "دوازدهم": "12",
              "10": "10", "11": "11", "12": "12",
              "grade 10": "10", "grade 11": "11", "grade 12": "12"}


# ---------- helpers ---------------------------------------------------------
def _resolve_grade(token):
    if token in (None, ""):
        return ""
    t = str(token).strip().lower()
    if t in _GRADE_MAP:
        return _GRADE_MAP[t]
    if t in ("10", "11", "12"):
        return t
    for k, v in _GRADE_MAP.items():
        if k in t:
            return v
    return ""


def _books_enriched():
    """Available books with their subject collection attached (config truth)."""
    out = []
    for b in CFG.get_books_meta():
        out.append({
            "book_id": b["book_id"], "book": b["book"], "subject": b["subject"],
            "collection": CFG.get_collection_for_subject(b["subject"]),
            "grade": str(b["grade"]), "grade_label": b.get("grade_label", ""),
        })
    return out


def _find_book(books, token):
    if not token:
        return None
    t = str(token).strip()
    for b in books:
        if b["book_id"] == t or b["book"] == t:
            return b
    for b in books:                          # loose contains-match
        if t in b["book"] or b["book"] in t:
            return b
    return None


def _books_for(books, subject, grade=None):
    res = [b for b in books if b["subject"] == subject]
    if grade:
        res = [b for b in res if b["grade"] == str(grade)]
    return res


def _book_entry(b):
    return {"book_id": b["book_id"], "book": b["book"], "subject": b["subject"],
            "collection": b["collection"], "grade": b["grade"],
            "grade_label": b.get("grade_label", "")}


def _queries(user_query):
    q = (user_query or "").strip()
    if not q:
        return []
    out = []
    for x in (normalize_persian_query(q), q):
        if x and x not in out:
            out.append(x)
    return out


def _skeleton(status, base_q):
    return {"type": "retrieval_route", "status": status, "detected_subject": "",
            "detected_collection": "", "detected_grade": "", "selected_books": [],
            "scope": "ambiguous", "reason": "", "clarification_question": "",
            "retrieval_filters": {"collection": "", "subject": "", "grade": "",
                                  "book_id": "", "book": ""},
            "retrieval_queries": base_q}


def _ready(books_list, scope, base_q, reason):
    r = _skeleton("ready", base_q)
    subj = books_list[0]["subject"]
    coll = books_list[0]["collection"]
    r.update(detected_subject=subj, detected_collection=coll, scope=scope, reason=reason)
    r["selected_books"] = [_book_entry(b) for b in books_list]
    if scope == "single_book":
        b = books_list[0]
        r["detected_grade"] = b["grade"]
        r["retrieval_filters"] = {"collection": coll, "subject": subj,
                                  "grade": b["grade"], "book_id": b["book_id"],
                                  "book": b["book"]}
    elif scope == "single_grade_in_subject":
        g = books_list[0]["grade"]
        r["detected_grade"] = g
        r["retrieval_filters"] = {"collection": coll, "subject": subj, "grade": g,
                                  "book_id": "", "book": ""}
    else:  # whole_subject_collection
        r["retrieval_filters"] = {"collection": coll, "subject": subj, "grade": "",
                                  "book_id": "", "book": ""}
    return r


def _unsupported(base_q, reason):
    r = _skeleton("unsupported", base_q)
    r["reason"] = reason
    return r


def _clarify(base_q, question, reason=""):
    r = _skeleton("needs_clarification", base_q)
    r["clarification_question"] = question or DEFAULT_Q
    r["reason"] = reason
    return r


def _extract_json(s: str) -> dict:
    s = s.strip()
    if "```" in s:
        s = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", s.strip()).strip()
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0) if m else s)


# ---------- LLM prompt ------------------------------------------------------
SYS = """تو «مغز مسیریابی بازیابی» یک سامانهٔ آموزشی فارسی هستی.
وظیفه‌ات تصمیم‌گیری دربارهٔ این است که بازیابی باید روی کدام «درس» (subject/collection)
و کدام «دامنهٔ کتاب» انجام شود، یا اینکه باید از کاربر یک سؤال کوتاه برای شفاف‌سازی پرسید.
هیچ پاسخی به محتوای پرسش نده؛ فقط مسیر را تعیین کن.

قواعد:
1) اگر کاربر کتاب مشخصی انتخاب کرده، دقیقاً همان کتاب.
2) اگر فقط درس انتخاب شده، کل مجموعهٔ آن درس در همهٔ کتاب‌های موجود همان درس.
3) اگر فقط پایه انتخاب شده، تنها وقتی همهٔ کتاب‌های آن پایه در همهٔ درس‌ها را بگیر که خودِ پرسش به‌روشنی درسی را مشخص نکند.
4) اگر هم درس و هم پایه مشخص است، کتابِ همان درس و همان پایه.
5) اگر مفهومی بدون انتخاب کتاب پرسیده شد، درس را فقط وقتی استنباط کن که مفهوم به‌روشنی مختصِ یک درس باشد.
6) اگر چند درس ممکن است، به‌جای حدس، یک سؤال کوتاه برای شفاف‌سازی بپرس.
7) اگر کاربر «همه کتاب‌ها»، «کل پایه» یا «از صفر تا کنکور» خواست، بازیابی می‌تواند چند کتابِ همان درس انتخابی را شامل شود.
8) هرگز مجموعه‌های درسیِ نامرتبط را با هم مخلوط نکن، مگر کاربر صریحاً مقایسه یا توضیح بین‌رشته‌ای بخواهد.
9) اگر درس انتخابی ۳ کتاب دارد، اتصال مفاهیم بین کتاب‌های همان درس مجاز است.
10) کتاب نساز. فقط از کتاب‌های فهرست available_books استفاده کن. اگر درسِ موردنیاز کتابی ندارد، status=unsupported بده.

نکته دربارهٔ دسترس‌پذیری: فقط درس‌هایی واقعاً در دسترس‌اند که در available_subjects آمده‌اند.
اگر مفهوم به درسی اشاره دارد که کتابی ندارد، status=unsupported و دلیل را کوتاه بنویس.
اگر پرسش مبهم است (مثل «فصل ۲ رو بخونیم» یا فقط «پایه یازدهم» بدون درس)، status=needs_clarification
و یک clarification_question کوتاه فارسی بنویس.

فقط JSON معتبر مطابق دقیقاً همین اسکیمای خروجی بده. هیچ متن یا markdown خارج از JSON نیاور."""

SCHEMA_HINT = """خروجی دقیقاً این ساختار را داشته باشد:
{"type":"retrieval_route","status":"ready|needs_clarification|unsupported",
"detected_subject":"","detected_collection":"","detected_grade":"",
"selected_books":[{"book_id":"","book":"","subject":"","collection":"","grade":"","grade_label":""}],
"scope":"single_book|single_grade_in_subject|whole_subject_collection|multi_subject|ambiguous",
"reason":"","clarification_question":"",
"retrieval_filters":{"collection":"","subject":"","grade":"","book_id":"","book":""},
"retrieval_queries":[]}"""


def _llm_route(user_query, base_q, books, avail_subjects, grade):
    avail = [s for s in CFG.SUBJECTS if s["subject"] in avail_subjects]
    payload = {
        "user_query": user_query,
        "user_selected_grade": grade or None,
        "available_subjects": [{"subject": s["subject"], "subject_en": s["subject_en"],
                                "collection": s["collection"]} for s in avail],
        "available_collections": CFG.get_available_collections(),
        "available_books": books,
    }
    user = SCHEMA_HINT + "\n\nورودی:\n" + json.dumps(payload, ensure_ascii=False)
    data = None
    with step("subject_router_llm", log, query=(user_query or "")[:80]):
        for attempt in range(2):
            try:
                data = _extract_json(chat([{"role": "system", "content": SYS},
                                           {"role": "user", "content": user}],
                                          max_tokens=900, temperature=0.1))
                break
            except Exception as e:
                log.warning("router attempt %d failed: %s: %s", attempt + 1,
                            type(e).__name__, e)
    if not isinstance(data, dict):
        return _clarify(base_q, DEFAULT_Q, "router_output_unavailable")
    return _ground_llm(data, base_q, books, avail_subjects, grade)


def _ground_llm(data, base_q, books, avail_subjects, grade):
    """Re-ground the model's decision against real books (no invention)."""
    status = data.get("status")
    if status == "unsupported":
        return _unsupported(base_q, data.get("reason") or "unsupported")
    if status == "needs_clarification":
        return _clarify(base_q, data.get("clarification_question") or DEFAULT_Q,
                        data.get("reason", ""))

    scope = data.get("scope")
    if scope == "multi_subject":                 # rule 8: explicit comparison only
        picked = []
        for sb in data.get("selected_books", []):
            b = _find_book(books, sb.get("book_id") or sb.get("book", ""))
            if b and b not in picked:
                picked.append(b)
        subs = {b["subject"] for b in picked}
        if len(subs) >= 2:
            r = _skeleton("ready", base_q)
            r.update(scope="multi_subject",
                     reason=data.get("reason", "مقایسهٔ بین‌رشته‌ای به‌درخواست کاربر."),
                     detected_subject="، ".join(sorted(subs)),
                     detected_collection="، ".join(sorted({b["collection"] for b in picked})),
                     selected_books=[_book_entry(b) for b in picked])
            return r
        return _unsupported(base_q, "interdisciplinary requested but fewer than two "
                                    "subjects are available")

    # single-subject ready paths
    subj_rec = CFG.get_subject_record(data.get("detected_subject"))
    if subj_rec and subj_rec["subject"] not in avail_subjects:
        return _unsupported(base_q, f"subject '{subj_rec['subject']}' has no books available")
    if not subj_rec:
        return _clarify(base_q, data.get("clarification_question") or DEFAULT_Q,
                        "subject_could_not_be_determined")

    g = _resolve_grade(data.get("detected_grade")) or grade
    if g:
        matches = _books_for(books, subj_rec["subject"], g)
        if not matches:
            return _unsupported(base_q, f"no {subj_rec['subject']} book for grade {g}")
        scope2 = "single_book" if len(matches) == 1 else "single_grade_in_subject"
        return _ready(matches, scope2, base_q, data.get("reason", ""))
    matches = _books_for(books, subj_rec["subject"])
    if not matches:
        return _unsupported(base_q, f"no books for subject '{subj_rec['subject']}'")
    return _ready(matches, "whole_subject_collection", base_q,
                  data.get("reason", "جست‌وجو در کل مجموعهٔ درس."))


# ---------- public entry point ----------------------------------------------
def route(user_query="", user_selected_subject=None, user_selected_book=None,
          user_selected_grade=None) -> dict:
    books = _books_enriched()
    avail_subjects = CFG.get_available_subjects()
    base_q = _queries(user_query)
    grade = _resolve_grade(user_selected_grade)
    # an explicitly provided grade that doesn't resolve to 10/11/12 is unsupported
    grade_invalid = (user_selected_grade not in (None, "")) and grade == ""
    subj_rec = CFG.get_subject_record(user_selected_subject)

    # Rule 1 -- explicit book is authoritative
    if user_selected_book:
        b = _find_book(books, user_selected_book)
        if b:
            return _ready([b], "single_book", base_q,
                          "کاربر کتاب مشخصی را انتخاب کرده است.")
        return _unsupported(base_q, f"selected book not found: {user_selected_book}")

    # Explicit subject selected
    if subj_rec:
        if subj_rec["subject"] not in avail_subjects:
            return _unsupported(base_q,
                                f"subject '{subj_rec['subject']}' has no books available")
        if grade_invalid:
            return _unsupported(base_q, f"unsupported grade: {user_selected_grade}")
        if grade:                                # Rule 4 -- subject + grade
            matches = _books_for(books, subj_rec["subject"], grade)
            if not matches:
                return _unsupported(base_q,
                                    f"no {subj_rec['subject']} book for grade {grade}")
            scope = "single_book" if len(matches) == 1 else "single_grade_in_subject"
            return _ready(matches, scope, base_q, "انتخاب صریح درس و پایه.")
        # Rule 2 / 7 -- subject only -> whole subject collection
        matches = _books_for(books, subj_rec["subject"])
        return _ready(matches, "whole_subject_collection", base_q,
                      "انتخاب درس بدون پایه؛ جست‌وجو در کل مجموعهٔ درس.")

    # No explicit subject -> infer from the query (rules 3,5,6,8) via the LLM,
    # then re-ground against the real books.
    if not base_q and not grade:
        return _clarify(base_q, DEFAULT_Q, "empty_query_no_selection")
    return _llm_route(user_query, base_q, books, avail_subjects, grade)


if __name__ == "__main__":
    args = sys.argv[1:]
    sel = {"user_selected_subject": None, "user_selected_book": None,
           "user_selected_grade": None}
    for flag, key in (("--subject", "user_selected_subject"),
                      ("--book", "user_selected_book"),
                      ("--grade", "user_selected_grade")):
        if flag in args:
            i = args.index(flag); sel[key] = args[i + 1]; del args[i:i + 2]
    q = " ".join(args)
    print(json.dumps(route(q, **sel), ensure_ascii=False, indent=2))
