#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RAG query over the textbook chunks.

Pipeline:  embed query (BGE-M3) -> cosine top-N -> rerank (bge-reranker) -> top-K
           -> answer with Qwen, grounded in the chunks, WITH page citations.

Usage:
  python3 rag_query.py "ضداسیدها چه موادی هستند؟"
  python3 rag_query.py --role teacher "نقش شیمی در سلامت چیست؟"
  python3 rag_query.py --raw "..."     # skip query normalization
"""
import os, sys
from ai.rag.clients import embed_texts, rerank, chat, chat_stream
from ai.index.vector_store import get_store
from ai.rag.query_normalizer import normalize_query
from ai.common.logging import get_logger, step

log = get_logger("ai.rag.retrieve")

def retrieve_multi(queries, store, rerank_query, n_dense=15, k=5, where=None):
    """Embed several (normalized/expanded) queries, union the candidates, then
    rerank the union once against the user's corrected question."""
    with step("retrieve", log, queries=len(queries), n_dense=n_dense, k=k):
        # section 1: embed the (normalized/expanded) queries
        with step("retrieve.embed", log, queries=len(queries)):
            query_vectors = embed_texts(queries)
        # section 2: dense top-N search per query, unioned + deduped
        with step("retrieve.dense_search", log, n_dense=n_dense):
            pool = {}                               # id -> candidate (dedup)
            for qv in query_vectors:
                for c in store.query(qv, k=n_dense, where=where):
                    pool[c["payload"].get("id") or c["payload"]["normalized_text"][:40]] = c
            candidates = list(pool.values())
        log.info("retrieve: %d unique candidates after dense union", len(candidates))
        if not candidates:
            return []
        docs = [c["payload"]["normalized_text"] for c in candidates]
        # section 3: rerank the union once against the user's question -> top-K
        with step("retrieve.rerank", log, docs=len(docs), k=k):
            ranked = rerank(rerank_query, docs)
            hits = []
            for r in ranked[:k]:
                hit = dict(candidates[r["index"]])
                hit["rerank_score"] = r.get("score")
                hits.append(hit)
        log.info("retrieve: %d hits after rerank (top-%d)", len(hits), k)
        return hits

def retrieve(query, store, n_dense=20, k=5, where=None):
    return retrieve_multi([query], store, query, n_dense, k, where)

def _answer_msgs(query, hits, role, subject, history=None, plan=None):
    """Build the grounded system+user messages shared by answer() and answer_stream().

    `history`, when given, is a list of prior turns as OpenAI-shaped dicts
    (``{"role": "user"|"assistant", "content": str}``), oldest first. They are
    spliced between the system persona and the final ``منابع:.../پرسش`` user
    message so the grounded answer can resolve follow-ups ("توضیح ساده‌تر بده")
    without the student having to restate the topic. ``history=None`` keeps the
    original two-message behaviour (used by the CLI and legacy callers)."""
    ctx = "\n\n".join(
        f"[منبع {i+1} | کتاب {h['payload'].get('book')} (پایه {h['payload'].get('grade')}) "
        f"| فصل {h['payload'].get('chapter')} | صفحه {h['payload']['page_start']}]\n"
        f"{h['payload']['normalized_text']}"
        for i, h in enumerate(hits))
    plan = plan or {}
    question_type = plan.get("question_type") or "conceptual"
    depth = plan.get("answer_depth") or "standard"
    format_rules = {
        "conceptual": "جواب مستقیم، توضیح ساده، مثال و نکتهٔ کلیدی ارائه کن.",
        "calculation": "داده‌ها و خواسته، فرمول، حل مرحله‌ای، جواب نهایی و یک خطای رایج را بیاور.",
        "comparison": "تعریف کوتاه، جدول مقایسه و نتیجه‌گیری ارائه کن.",
        "why_how": "پاسخ مستقیم، سازوکار مرحله‌ای و مثال یا کاربرد ارائه کن.",
        "broad_learning": "نمای کلی، پیش‌نیازها، مراحل یادگیری و یک مثال ابتدایی ارائه کن.",
        "followup": "مستقیم ادامهٔ درخواست را پاسخ بده و مطالب قبلی را بی‌دلیل تکرار نکن.",
        "ambiguous": "برداشت محتمل را کوتاه بیان کن و پاسخ را به همان برداشت محدود نگه دار.",
    }
    role_style = ("لحن حرفه‌ای و مناسب معلم داشته باش." if role == "teacher" else
                  "به زبان ساده، دقیق و مناسب دانش‌آموز دبیرستان بنویس.")
    # subject-aware persona (was hardcoded to شیمی, which made math answers hedge
    # "اگر منظورتان کاربرد در شیمی است"). Falls back to a generic tutor when unknown.
    domain = f"کتاب‌های «{subject}»" if subject else "کتاب‌های درسی"
    sys_msg = f"""تو معلم آموزشی {domain} دبیرستان (پایه‌های دهم، یازدهم و دوازدهم) هستی.
فقط بر اساس «منابع» شماره‌گذاری‌شده پاسخ بده و از دانش بیرونی استفاده نکن.

قواعد پاسخ:
1) ابتدا سؤال را مستقیم جواب بده؛ مقدمه، خوش‌وبش و بازگویی سؤال ننویس.
2) اطلاعات مرتبط منابع را استخراج، ترکیب و به توضیح آموزشی تبدیل کن. متن یا کلیدواژه‌های منبع را صرفاً تکرار نکن؛ مفهوم، علت و کاربردشان را توضیح بده.
3) اگر چند منبع مرتبط‌اند، رابطهٔ آن‌ها را فقط بر پایهٔ همان منابع روشن کن.
4) هر اصطلاح جدید را قبل از تکیه‌کردن توضیح بر آن تعریف کن.
5) برای پاسخ آموزشی حداقل یک مثال مرتبط بیاور، مگر عمق brief باشد یا منابع برای مثال کافی نباشند.
6) هر ادعای مهم را با ارجاع دقیق [منبع N] همراه کن. شمارهٔ منبعی خارج از فهرست نساز.
7) فهرست منابع را در پایان تکرار نکن؛ اطلاعات کامل منابع جداگانه به رابط کاربری داده می‌شود.
8) اگر منابع برای تمام یا بخشی از پاسخ کافی نیستند، دقیقاً همان محدودیت را بگو و جای خالی را با حدس پر نکن.
9) هیچ پیشنهاد، دکمه، قدم بعدی یا نقشهٔ راهی داخل متن نساز؛ این موارد جداگانه تولید می‌شوند.
10) Markdown خوانا با عنوان‌های کوتاه استفاده کن و پاسخ را نیمه‌کاره قطع نکن.

نوع سؤال: {question_type}
عمق پاسخ: {depth}
قالب لازم: {format_rules.get(question_type, format_rules['conceptual'])}
سبک مخاطب: {role_style}
هیچ‌گاه از دانش‌آموز نپرس پایه یا کلاس چندم است."""
    msgs = [{"role": "system", "content": sys_msg}]
    if history:
        msgs.extend({"role": m["role"], "content": m["content"]} for m in history)
    msgs.append({"role": "user", "content": f"منابع:\n{ctx}\n\nپرسش: {query}"})
    return msgs


def _answer_max_tokens():
    # Grounded tutor answers (step-by-step method + worked example) run long,
    # especially in Persian (more tokens/char); the 700 default truncated them
    # mid-sentence. Override via CHAT_ANSWER_MAX_TOKENS.
    return int(os.environ.get("CHAT_ANSWER_MAX_TOKENS", "2000"))


def answer(query, hits, role="student", subject=None, history=None, plan=None):
    log.info("answer: role=%s subject=%s grounded on %d hits history=%d",
             role, subject, len(hits), len(history) if history else 0)
    with step("answer.llm", log, role=role, hits=len(hits)):
        return chat(_answer_msgs(query, hits, role, subject, history, plan), max_tokens=_answer_max_tokens())


def answer_stream(query, hits, role="student", subject=None, history=None, plan=None):
    """Yield answer text deltas (streamed), grounded in `hits`."""
    log.info("answer_stream: role=%s subject=%s hits=%d history=%d",
             role, subject, len(hits), len(history) if history else 0)
    yield from chat_stream(_answer_msgs(query, hits, role, subject, history, plan), max_tokens=_answer_max_tokens())


def _direct_msgs(text, subject, history, plan=None):
    """Build the conversational messages for a direct (non-grounded) reply.

    Used for follow-ups and chitchat the intent router decided NOT to send
    through RAG (so they never hit the «not found in books» fallback). Unlike
    ``_answer_msgs`` there is no strict «answer only from sources» clamp and no
    retrieved context — the model continues the discussion from history."""
    domain = f"درس «{subject}»" if subject else "درس‌های دبیرستان"
    plan = plan or {}
    sys_msg = (f"تو دستیار آموزشی {domain} دبیرستان هستی. در حال ادامهٔ یک گفت‌وگو با "
               "دانش‌آموز هستی. پاسخ را دقیق و مفید و به زبان ساده و قابل فهم بده و به "
               "پیام‌های قبلی فقط در حد لازم تکیه کن تا بحث یکپارچه بماند و توضیح قبلی را "
               "بی‌دلیل تکرار نکن. فقط محتوای پاسخ‌های قبلی را بازبیان کن و هیچ ادعای درسی "
               "جدید یا دانشی خارج از تاریخچه اضافه نکن. ارجاع‌های [منبع N] موجود را حفظ کن. "
               "مستقیم درخواست جدید را انجام بده. پیشنهاد قدم بعدی یا "
               "نقشهٔ راه را داخل متن تولید نکن. "
               "هیچ‌گاه از دانش‌آموز نپرس که پایه یا کلاس چندم است؛ مستقیم پاسخ بده و "
               f"توضیح را برای همهٔ پایه‌ها قابل‌فهم نگه دار. عمق پاسخ: {plan.get('answer_depth', 'standard')}.")
    msgs = [{"role": "system", "content": sys_msg}]
    if history:
        msgs.extend({"role": m["role"], "content": m["content"]} for m in history)
    msgs.append({"role": "user", "content": text})
    return msgs


def answer_direct(text, subject=None, history=None, plan=None):
    """Direct (non-grounded) conversational reply. Skips retrieval entirely —
    used for follow-ups/chitchat where the router decided RAG is not needed."""
    log.info("answer_direct: subject=%s history=%d", subject, len(history) if history else 0)
    with step("answer_direct.llm", log, subject=subject,
              history=len(history) if history else 0):
        return chat(_direct_msgs(text, subject, history, plan), max_tokens=_answer_max_tokens())


def answer_direct_stream(text, subject=None, history=None, plan=None):
    """Yield direct (non-grounded) reply deltas, streamed."""
    log.info("answer_direct_stream: subject=%s history=%d", subject, len(history) if history else 0)
    yield from chat_stream(_direct_msgs(text, subject, history, plan), max_tokens=_answer_max_tokens())

def main():
    args = sys.argv[1:]
    role = "student"
    raw = False
    if "--role" in args:
        i = args.index("--role"); role = args[i + 1]; del args[i:i + 2]
    if "--raw" in args:
        raw = True; args.remove("--raw")
    query = " ".join(args) or "ضداسیدها چه موادی هستند و چگونه عمل می‌کنند؟"
    store = get_store()

    # normalize/correct/expand the student's query before retrieval
    prefix = ""
    if raw:
        queries, search_q = [query], query
    else:
        nq = normalize_query(query)
        queries = nq["retrieval_queries"][:5]
        search_q = nq["corrected_query"]
        prefix = nq.get("answer_prefix", "")
        if nq["correction_applied"]:
            print(f"[اصلاح پرسش] {query}  →  {search_q}  "
                  f"(اطمینان {nq['confidence']}: {nq['detected_issue']})")

    hits = retrieve_multi(queries, store, rerank_query=search_q, k=5)
    print(f"\nپرسش: {search_q}\nنقش: {role}\n" + "=" * 60)
    out = answer(search_q, hits, role)
    print((prefix + "\n\n" if prefix else "") + out)
    print("=" * 60 + "\nمنابع بازیابی‌شده:")
    for i, h in enumerate(hits):
        p = h["payload"]
        print(f"  {i+1}. {p.get('book')} (پایه {p.get('grade')}) | صفحه {p['page_start']} | "
              f"فصل {p.get('chapter')} | نوع {p['type']} | {p['section_title'][:40]}")

if __name__ == "__main__":
    main()
