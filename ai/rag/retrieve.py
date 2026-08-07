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
from collections import Counter
from ai.rag.clients import embed_texts, rerank, chat, chat_stream
from ai.index.vector_store import get_store
from ai.rag.query_normalizer import normalize_query
from ai.common.logging import get_logger, step

log = get_logger("ai.rag.retrieve")

# ---- chunk-quality gate ----------------------------------------------------
# The index holds table-of-contents pages, figure captions and stray OCR crumbs
# ("a", "π5", "106"). They embed close to the topic word yet teach nothing, and
# each one burns a top-K slot. Anything shorter than this is dropped before
# ranking — EXCEPT types that are legitimately short (below).
MIN_CHUNK_CHARS = int(os.environ.get("RAG_MIN_CHUNK_CHARS", "120"))
# Persian poetry is short by nature: a 120-char floor would drop every one of the
# 138 short `literature` chunks in farsi_books, i.e. the actual subject matter.
SHORT_OK_TYPES = {"literature"}
# For a calculation question a bare equation IS the answer, so short equation and
# formula chunks stay; for conceptual questions they remain gated as crumbs.
CALC_SHORT_OK_TYPES = {"equation", "formula"}
# Formula/figure chunks ARE the answer for a calculation question but are poor
# prose for a conceptual one, so they take a small ranking penalty there instead
# of being dropped — 27 of the 46 chunks in ریاضی۲ فصل۴ are `formula`, so hard
# filtering them would gut the chapter.
SUPPORT_TYPES = {"formula", "sidebar"}
SUPPORT_PENALTY = float(os.environ.get("RAG_SUPPORT_PENALTY", "0.03"))
FORMULA_QUESTION_TYPES = {"calculation"}
# Chapters that exist as metadata but hold no teachable chapter content.
_NON_CHAPTERS = {None, "", "unknown", "front_matter", "back_matter"}
# Topic mode: chunks from the chapter the student named rank above equally
# similar chunks from elsewhere, so the chapter — not the noise around it —
# fills the answer budget.
CHAPTER_BONUS = float(os.environ.get("RAG_CHAPTER_BONUS", "0.05"))
_FA_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه", "‌": " "})


def _fold(text):
    """Normalize Persian text for literal comparison (ی/ي, ک/ك, ZWNJ)."""
    return " ".join(str(text or "").translate(_FA_FOLD).split()).strip()


def _text(candidate):
    return (candidate["payload"].get("normalized_text") or "").strip()


def _key(candidate):
    return candidate["payload"].get("id") or _text(candidate)[:40]


def _dense_union(query_vectors, store, n_dense, where):
    """Dense top-N per query vector, unioned and deduped by chunk id.

    A chunk several queries find keeps its BEST similarity; plain assignment kept
    whichever query happened to run last, which decoupled a chunk's score from
    its real relevance.
    """
    pool = {}
    for qv in query_vectors:
        for c in store.query(qv, k=n_dense, where=where):
            prev = pool.get(_key(c))
            if prev is None or (c.get("score") or 0) > (prev.get("score") or 0):
                pool[_key(c)] = c
    return pool


def _chapter_of(candidate):
    p = candidate["payload"]
    return (p.get("grade"), str(p.get("chapter")))


def _ranking_score(candidate, question_type=None, boost_chapters=()):
    """Similarity, minus a penalty for support-only types, plus the topic bonus."""
    score = candidate.get("score") or 0
    if (candidate["payload"].get("type") in SUPPORT_TYPES
            and question_type not in FORMULA_QUESTION_TYPES):
        score -= SUPPORT_PENALTY
    if boost_chapters and _chapter_of(candidate) in boost_chapters:
        score += CHAPTER_BONUS
    return score


def _long_enough(candidate, question_type=None):
    """Whether a chunk carries enough text to teach from, by its type."""
    ctype = candidate["payload"].get("type")
    if ctype in SHORT_OK_TYPES:
        return True
    if question_type in FORMULA_QUESTION_TYPES and ctype in CALC_SHORT_OK_TYPES:
        return True
    return len(_text(candidate)) >= MIN_CHUNK_CHARS


def _rank(pool, rerank_query, k, question_type=None, boost_chapters=()):
    """Drop low-value chunks, order by similarity, then rerank down to top-K."""
    usable = [c for c in pool.values() if _long_enough(c, question_type)]
    dropped = len(pool) - len(usable)
    if dropped:
        log.info("retrieve: dropped %d chunk(s) under %d chars", dropped, MIN_CHUNK_CHARS)
    # Order the union by similarity, not by which query found it first. When the
    # reranker is on it re-sorts anyway; when RERANK_DISABLED it passes candidates
    # through untouched, so this ordering IS the top-K.
    candidates = sorted(usable,
                        key=lambda c: _ranking_score(c, question_type, boost_chapters),
                        reverse=True)
    log.info("retrieve: %d unique candidates after dense union", len(candidates))
    if not candidates:
        return []
    docs = [c["payload"]["normalized_text"] for c in candidates]
    with step("retrieve.rerank", log, docs=len(docs), k=k):
        ranked = rerank(rerank_query, docs)
        hits = []
        for r in ranked[:k]:
            hit = dict(candidates[r["index"]])
            hit["rerank_score"] = r.get("score")
            hits.append(hit)
    log.info("retrieve: %d hits after rerank (top-%d)", len(hits), k)
    return hits


def _teachable(candidate):
    return str(candidate["payload"].get("chapter")) not in {str(v) for v in _NON_CHAPTERS}


def _named_chapters(pool, topic, limit=2):
    """Chapters whose TITLE the student literally named, best-scoring first.

    «مثلثات» IS a chapter title, and that is a far stronger signal than dense
    similarity: the bare word embeds closest to the geometry chapter (triangles),
    so majority-vote on similarity expands into هندسه and buries the trigonometry
    the student asked for. The same topic can span books (ریاضی۲ فصل۴ and
    ریاضی۳ فصل۲ are both «مثلثات»), so more than one chapter may match.
    """
    topic = _fold(topic)
    if not topic:
        return []
    best = {}
    for c in pool.values():
        if not _teachable(c):
            continue
        title = _fold(c["payload"].get("chapter_title"))
        if not title:
            continue
        if title in topic or topic in title:
            key = _chapter_of(c)
            best[key] = max(best.get(key, 0), c.get("score") or 0)
    return [key for key, _ in sorted(best.items(), key=lambda kv: kv[1],
                                     reverse=True)][:limit]


def _dominant_chapter(pool, look_at=8, min_share=0.5):
    """The (grade, chapter) most of the best hits agree on, or None.

    Fallback for a topic ask that doesn't name a chapter title. The bar is
    deliberately high: expanding the wrong chapter floods the answer with
    off-topic material.
    """
    top = sorted(pool.values(), key=lambda c: c.get("score") or 0,
                 reverse=True)[:look_at]
    counts = Counter(_chapter_of(c) for c in top if _teachable(c))
    if not counts:
        return None
    (grade, chapter), n = counts.most_common(1)[0]
    if n < 2 or n / len(top) < min_share:
        return None
    return grade, chapter


def _with_chapter(where, grade, chapter):
    """Narrow an existing metadata filter to one chapter (Chroma needs $and)."""
    clauses = [c for c in (where, {"grade": str(grade)} if grade else None) if c]
    clauses.append({"chapter": str(chapter)})
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


def retrieve_multi(queries, store, rerank_query, n_dense=15, k=5, where=None,
                   question_type=None):
    """Embed several (normalized/expanded) queries, union the candidates, then
    rerank the union once against the user's corrected question."""
    with step("retrieve", log, queries=len(queries), n_dense=n_dense, k=k):
        with step("retrieve.embed", log, queries=len(queries)):
            query_vectors = embed_texts(queries)
        with step("retrieve.dense_search", log, n_dense=n_dense):
            pool = _dense_union(query_vectors, store, n_dense, where)
        return _rank(pool, rerank_query, k, question_type)


def retrieve_topic(queries, store, rerank_query, n_dense=40, k=12, where=None,
                   question_type=None):
    """Retrieval for a whole-topic ask («مثلثات») rather than a point question.

    A topic is a chapter, not a sentence: «مثلثات» must also return سینوس/کسینوس/
    رادیان even though the student never typed those words. Plain similarity
    cannot do that — chapter metadata can. So we run the normal dense pass, work
    out which chapter(s) the ask is about, and run a SECOND pass scoped to each
    (reusing the same query vectors, so no extra embedding cost). Chunks from
    those chapters then rank with a small bonus, so the chapter fills the answer
    budget instead of the noise that merely looks similar.
    """
    with step("retrieve.topic", log, queries=len(queries), n_dense=n_dense, k=k):
        with step("retrieve.embed", log, queries=len(queries)):
            query_vectors = embed_texts(queries)
        with step("retrieve.dense_search", log, n_dense=n_dense):
            pool = _dense_union(query_vectors, store, n_dense, where)
        targets = _named_chapters(pool, rerank_query)
        how = "named"
        if not targets:
            found = _dominant_chapter(pool)
            targets = [found] if found else []
            how = "dominant"
        if not targets:
            log.info("retrieve.topic: no chapter identified -> plain retrieval")
            return _rank(pool, rerank_query, k, question_type)
        log.info("retrieve.topic: expanding %d %s chapter(s): %s",
                 len(targets), how, targets)
        for grade, chapter in targets:
            with step("retrieve.chapter_expand", log, chapter=chapter, grade=grade):
                extra = _dense_union(query_vectors, store, n_dense,
                                     _with_chapter(where, grade, chapter))
            for key, c in extra.items():
                prev = pool.get(key)
                if prev is None or (c.get("score") or 0) > (prev.get("score") or 0):
                    pool[key] = c
        log.info("retrieve.topic: pool %d after chapter expansion", len(pool))
        return _rank(pool, rerank_query, k, question_type, boost_chapters=set(targets))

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
