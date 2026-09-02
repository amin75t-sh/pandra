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
import os, sys, re, json
from collections import Counter
from ai.rag.clients import embed_texts, rerank, chat, chat_stream
from ai.rag.lexical import get_index as get_bm25_index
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


# ---- hybrid retrieval + diversification -------------------------------------
# Lexical channel. Off by default is NOT an option worth having: the dense
# channel alone provably drops the answer for proper-noun questions (see
# ai/rag/lexical.py). RAG_BM25_DISABLED exists only as an escape hatch.
BM25_DISABLED = os.environ.get("RAG_BM25_DISABLED", "").strip().lower() in {"1", "true", "yes"}
BM25_K = int(os.environ.get("RAG_BM25_K", "50"))
# Reciprocal Rank Fusion constant. The dense cosine (0..1) and the BM25 score
# (unbounded) live on different scales, so they are fused by RANK, never by
# adding the numbers. 60 is the value from the original RRF paper; it damps the
# difference between rank 1 and rank 2 so neither channel can dominate on a
# single confident hit.
RRF_K = int(os.environ.get("RAG_RRF_K", "60"))
# MMR: how much relevance to trade for diversity when picking the final k.
# 1.0 = pure relevance (MMR off), 0.0 = pure diversity. 0.7 keeps the ordering
# essentially relevance-driven and only intervenes on near-duplicates — which is
# the actual problem in this corpus, where the same exam question is reprinted
# across books and eats two or three of the five answer slots.
MMR_LAMBDA = float(os.environ.get("RAG_MMR_LAMBDA", "0.7"))
MMR_DISABLED = os.environ.get("RAG_MMR_DISABLED", "").strip().lower() in {"1", "true", "yes"}


# ---- LLM reranker ----------------------------------------------------------
# Why not the cross-encoder: bge-reranker-base scores each (query, doc) pair
# separately, so its cost is linear in the candidate count. Measured against the
# self-hosted service on this corpus: ~0.5s per chunk, i.e. 33s for a 64-chunk
# pool — which is why it was switched off in the first place. The LLM sees the
# whole shortlist in ONE call and returns an ordering, so cost is flat in the
# candidate count. It is less precise than a real cross-encoder, but a ranking
# that arrives is worth more than a better one that times out.
LLM_RERANK = os.environ.get("RAG_LLM_RERANK", "1").strip().lower() in {"1", "true", "yes"}
LLM_RERANK_MAX_DOCS = int(os.environ.get("RAG_LLM_RERANK_MAX_DOCS", "40"))
# Chars of each chunk shown to the ranker. Relevance is judged from the opening
# of a chunk; sending all ~665 chars of 40 chunks would be a 26k-char prompt for
# a decision that does not need it.
LLM_RERANK_DOC_CHARS = int(os.environ.get("RAG_LLM_RERANK_DOC_CHARS", "320"))
# Cap for the cross-encoder path (RAG_LLM_RERANK=0), measured at ~0.5s/doc.
CROSS_RERANK_MAX_DOCS = int(os.environ.get("RAG_CROSS_RERANK_MAX_DOCS", "24"))

_LLM_RERANK_SYS = """تو یک رتبه‌بند سند برای یک دستیار آموزشی فارسی هستی.
فهرستی از قطعه‌متن‌های کتاب درسی و یک پرسش به تو داده می‌شود.
قطعه‌ها را بر اساس اینکه چقدر مستقیماً به پرسش پاسخ می‌دهند مرتب کن.

قواعد:
1) قطعه‌ای که پاسخ صریح پرسش را دارد بالاتر از قطعه‌ای است که فقط هم‌موضوع است.
2) واژه‌های مشترک به‌تنهایی ملاک نیست؛ پاسخ‌دادن ملاک است.
3) قطعه‌های بی‌ربط را در انتها بگذار، حذفشان نکن.
4) فقط یک آرایهٔ JSON از شماره‌های قطعه‌ها به ترتیب از مرتبط‌ترین بده، مثل [3,1,7,2].
5) هر شماره دقیقاً یک‌بار بیاید. هیچ متنی بیرون از JSON ننویس."""


def _llm_rerank(query, docs):
    """Order `docs` by relevance to `query` in one LLM call.

    Returns the same [{index, document, score}] shape as `rerank`, so it is a
    drop-in for the cross-encoder. Raises on any failure; the caller falls back.
    """
    listing = "\n\n".join(
        f"[{i}] {(d or '')[:LLM_RERANK_DOC_CHARS]}" for i, d in enumerate(docs))
    raw = chat([{"role": "system", "content": _LLM_RERANK_SYS},
                {"role": "user", "content": f"پرسش: {query}\n\nقطعه‌ها:\n{listing}"}],
               max_tokens=600, temperature=0.0)
    match = re.search(r"\[[\s\d,]*\]", raw)
    if not match:
        raise ValueError(f"llm_rerank: no JSON array in response: {raw[:120]!r}")
    order = [i for i in json.loads(match.group(0))
             if isinstance(i, int) and 0 <= i < len(docs)]
    # de-dup, then append anything the model dropped so no candidate is lost
    seen, final = set(), []
    for i in order:
        if i not in seen:
            seen.add(i); final.append(i)
    final.extend(i for i in range(len(docs)) if i not in seen)
    # Positional scores: the LLM returns an ORDER, not calibrated scores. These
    # are strictly monotonic so downstream ordering is preserved, and are NOT
    # comparable to a cross-encoder score — never threshold on them.
    return [{"index": i, "document": docs[i], "score": 1.0 - rank / max(len(final), 1)}
            for rank, i in enumerate(final)]


def _rank_docs(query, docs):
    """Rank `docs` with whichever ranker is configured, degrading safely.

    LLM ranker (when enabled) -> cross-encoder -> incoming order. A ranking
    failure must never fail the answer; it only costs ordering quality.
    """
    if LLM_RERANK and len(docs) > 1:
        try:
            with step("retrieve.llm_rerank", log, docs=len(docs)):
                return _llm_rerank(query, docs[:LLM_RERANK_MAX_DOCS])
        except Exception as e:  # noqa: BLE001 -- ranking is best-effort
            log.warning("llm_rerank failed, falling back: %s: %s",
                        type(e).__name__, e)
    # Hard cap for the cross-encoder. It costs ~0.5s per document on this host,
    # so an uncapped 64-chunk pool is a 30s+ stall in the middle of a chat turn.
    # Candidates arrive in fused-rank order, so the cap keeps the best ones.
    capped = docs[:CROSS_RERANK_MAX_DOCS]
    if len(docs) > len(capped):
        log.info("retrieve: capped cross-encoder input %d -> %d docs",
                 len(docs), len(capped))
    return rerank(query, capped)


def _cosine(a, b):
    dot = num_a = num_b = 0.0
    for x, y in zip(a, b):
        dot += x * y
        num_a += x * x
        num_b += y * y
    if num_a <= 0 or num_b <= 0:
        return 0.0
    return dot / ((num_a ** 0.5) * (num_b ** 0.5))


def _jaccard(a_text, b_text):
    """Token-overlap similarity: the fallback when vectors are unavailable.

    Weaker than cosine at spotting paraphrase, but it is exactly as good at
    spotting the reprinted-verbatim case MMR is here to fix.
    """
    a = set(_fold(a_text).split())
    b = set(_fold(b_text).split())
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _bm25_candidates(store, collection, query, where, k=None):
    """Lexical top-k, or [] if the lexical channel is off or unavailable."""
    if BM25_DISABLED or not collection:
        return []
    index = get_bm25_index(store, collection)
    if index is None:
        return []
    hits = index.search(query, k=k or BM25_K, where=where)
    log.info("retrieve: bm25 returned %d candidate(s)", len(hits))
    return hits


def _rrf_fuse(dense_pool, lexical_hits):
    """Merge the dense and lexical candidate lists by Reciprocal Rank Fusion.

    Each channel contributes 1/(RRF_K + rank) for every chunk it found; a chunk
    both channels rank highly wins, and a chunk only ONE channel found still
    enters the pool — which is the entire point, since the answer chunk for a
    proper-noun question is typically lexical-only.
    """
    fused = {}

    def _add(candidate, rank, field):
        key = _key(candidate)
        row = fused.get(key)
        if row is None:
            row = dict(candidate)
            row.setdefault("score", candidate.get("score"))
            row["rrf_score"] = 0.0
            fused[key] = row
        # keep whichever channel's metadata is richer (dense carries the cosine)
        if candidate.get("score") is not None and row.get("score") is None:
            row["score"] = candidate["score"]
        if candidate.get("bm25_score") is not None:
            row["bm25_score"] = candidate["bm25_score"]
        row["rrf_score"] += 1.0 / (RRF_K + rank)
        row[field] = rank

    ranked_dense = sorted(dense_pool.values(),
                          key=lambda c: c.get("score") or 0, reverse=True)
    for rank, candidate in enumerate(ranked_dense, start=1):
        _add(candidate, rank, "dense_rank")
    for rank, candidate in enumerate(lexical_hits, start=1):
        _add(candidate, rank, "bm25_rank")
    return fused


def mmr_select(candidates, k, query_vector=None, vectors=None,
               lambda_=None):
    """Pick k candidates balancing relevance against redundancy (Carbonell &
    Goldstein 1998).

    `candidates` must already be in relevance order — MMR reorders *within* the
    shortlist, it does not rescue anything that is not in it. When `vectors` is
    given, doc-to-doc similarity is cosine on the stored embeddings; otherwise it
    falls back to token overlap.
    """
    lambda_ = MMR_LAMBDA if lambda_ is None else lambda_
    if MMR_DISABLED or k <= 0 or len(candidates) <= 1:
        return candidates[:k]
    vectors = vectors or {}

    def rel(candidate, position):
        """Relevance in 0..1. Uses the reranker/cosine score when present, and
        otherwise derives it from the incoming position so the pre-MMR order is
        still what MMR trades against."""
        for field in ("rerank_score", "score"):
            value = candidate.get(field)
            if value is not None:
                return max(0.0, min(1.0, float(value)))
        return 1.0 - (position / max(len(candidates), 1))

    def sim(a, b):
        va, vb = vectors.get(_key(a)), vectors.get(_key(b))
        if va and vb:
            return _cosine(va, vb)
        return _jaccard(_text(a), _text(b))

    pool = list(candidates)
    relevance = {_key(c): rel(c, i) for i, c in enumerate(pool)}
    selected = [pool.pop(0)]                     # the top candidate always stays
    while pool and len(selected) < k:
        best_i, best_score = 0, None
        for i, candidate in enumerate(pool):
            redundancy = max(sim(candidate, chosen) for chosen in selected)
            score = lambda_ * relevance[_key(candidate)] - (1 - lambda_) * redundancy
            if best_score is None or score > best_score:
                best_i, best_score = i, score
        selected.append(pool.pop(best_i))
    dropped = [c for c in candidates if c not in selected][:3]
    if dropped:
        log.info("retrieve: mmr reordered top-%d (lambda=%.2f, %d candidate(s) deferred)",
                 k, lambda_, len(candidates) - len(selected))
    return selected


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
    """Ranking key, minus a penalty for support-only types, plus the topic bonus.

    Prefers the fused RRF score when the lexical channel ran: a chunk only BM25
    found has no cosine at all, so ordering by `score` alone would sort it to the
    bottom — silently undoing the merge.
    """
    score = candidate.get("rrf_score")
    if score is None:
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


def _rank(pool, rerank_query, k, question_type=None, boost_chapters=(),
          store=None, use_mmr=True):
    """Drop low-value chunks, order, rerank, then diversify down to top-K.

    MMR runs LAST, on the reranked shortlist. Running it earlier would trade away
    relevance before the ranker has established what relevance even is; running
    it here only decides which of several near-identical good chunks to keep, so
    the answer budget is not spent three times on the same reprinted verse.
    """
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
    # Over-fetch before MMR so it has alternatives to choose between; without a
    # wider shortlist "diversify the top 5" can only reorder the same 5.
    shortlist_k = k if not use_mmr else min(len(candidates), max(k * 3, k + 5))
    with step("retrieve.rerank", log, docs=len(docs), k=shortlist_k):
        ranked = _rank_docs(rerank_query, docs)
        shortlist = []
        for r in ranked[:shortlist_k]:
            hit = dict(candidates[r["index"]])
            hit["rerank_score"] = r.get("score")
            shortlist.append(hit)
    log.info("retrieve: %d candidate(s) shortlisted after rerank", len(shortlist))
    if not use_mmr or len(shortlist) <= k:
        return shortlist[:k]
    vectors = {}
    if store is not None:
        try:
            ids = [c["payload"].get("id") for c in shortlist if c["payload"].get("id")]
            vectors = store.get_embeddings(ids)
        except Exception as e:  # noqa: BLE001 -- MMR falls back to token overlap
            log.warning("retrieve: embedding fetch for MMR failed: %s: %s",
                        type(e).__name__, e)
    with step("retrieve.mmr", log, shortlist=len(shortlist), k=k,
              vectors=len(vectors)):
        hits = mmr_select(shortlist, k, vectors=vectors)
    log.info("retrieve: %d hits after mmr (top-%d)", len(hits), k)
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
                   question_type=None, collection=None):
    """Hybrid retrieval: dense (meaning) + BM25 (literal words), fused by rank,
    reranked once against the corrected question, then diversified by MMR.

    The lexical channel searches the ORIGINAL question, not the expansions: the
    expansions are paraphrases meant for the embedding space, and paraphrasing is
    exactly what destroys a literal keyword match.
    """
    with step("retrieve", log, queries=len(queries), n_dense=n_dense, k=k):
        with step("retrieve.embed", log, queries=len(queries)):
            query_vectors = embed_texts(queries)
        with step("retrieve.dense_search", log, n_dense=n_dense):
            pool = _dense_union(query_vectors, store, n_dense, where)
        with step("retrieve.bm25", log, k=BM25_K):
            lexical = _bm25_candidates(store, collection, rerank_query, where)
        if lexical:
            pool = _rrf_fuse(pool, lexical)
            log.info("retrieve: fused pool = %d candidate(s)", len(pool))
        return _rank(pool, rerank_query, k, question_type, store=store)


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

# Phrasings that ask for a simpler explanation — the chip's own wording plus what
# a student types unprompted. Checked against both the rewritten query and the
# student's original sentence, since the router rewrites one into the other.
_SIMPLER_MARKERS = ("ساده‌تر", "ساده تر", "ساده‌ تر", "خیلی ساده", "آسون‌تر", "آسون تر",
                    "آسان‌تر", "ساده‌سازی", "مثال روزمره", "قابل فهم‌تر", "simpler")


def _wants_simpler(*texts):
    """Whether any of `texts` asks for a simpler explanation."""
    for text in texts:
        low = " ".join(str(text or "").replace("\u200c", " ").split())
        if any(marker.replace("\u200c", " ") in low for marker in _SIMPLER_MARKERS):
            return True
    return False


def _claim_line(false_claim):
    """The line that tells the answer model exactly what to correct. Empty when
    the router found no false claim, so a normal question gains no preamble."""
    if not false_claim:
        return ""
    return (f"\nادعای نادرست دانش‌آموز (باید طبق قاعدهٔ ۱۲ تصحیح شود): «{false_claim}»")


def _answer_msgs(query, hits, role, subject, history=None, plan=None,
                 original_query=None):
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
    false_claim = (plan.get("false_claim") or "").strip()
    format_rules = {
        "conceptual": ("اول یک جواب مستقیم و ساده بده، بعد در صورت لازم آن را با یک مثال "
                       "روشن کن. اگر پرسش کوتاه است، پاسخ هم کوتاه بماند."),
        "calculation": "داده‌ها و خواسته، فرمول، حل مرحله‌ای، جواب نهایی و یک خطای رایج را بیاور.",
        "comparison": "تعریف کوتاه، جدول مقایسه و نتیجه‌گیری ارائه کن.",
        "why_how": "پاسخ مستقیم، سازوکار مرحله‌ای و مثال یا کاربرد ارائه کن.",
        "broad_learning": "نمای کلی، پیش‌نیازها، مراحل یادگیری و یک مثال ابتدایی ارائه کن.",
        "followup": "مستقیم ادامهٔ درخواست را پاسخ بده و مطالب قبلی را بی‌دلیل تکرار نکن.",
        "ambiguous": "برداشت محتمل را کوتاه بیان کن و پاسخ را به همان برداشت محدود نگه دار.",
        "false_premise": ("پاسخ را با یک جملهٔ کوتاه و مهربان شروع کن که ادعای نادرست دانش‌آموز را "
                          "تصحیح می‌کند، بعد پاسخ درست را با توضیح و مثال بده."),
    }
    # The «ساده‌تر توضیح بده» chip is classified `followup` by some models and
    # `rag_question` by others, so the instruction has to exist on BOTH paths or
    # the everyday example appears only half the time.
    if _wants_simpler(query, original_query):
        format_rules = dict(format_rules)
        format_rules[question_type] = (
            "دانش‌آموز خواسته ساده‌تر توضیح بدهی. با جمله‌های کوتاه و کلمات روزمره بنویس و "
            "حتماً یک مثال از زندگی روزمره بساز که همان مفهوم را روشن کند (مثال را خودت "
            "بساز؛ لازم نیست در منابع باشد، فقط نباید واقعیت درسیِ تازه‌ای به آن اضافه کنی). "
            "اصطلاح تخصصی را فقط بعد از توضیح ساده و به‌عنوان «اسم کتابی‌اش» بیاور.")
    # `answer_depth` used to be printed in the prompt and nothing else, so a
    # one-line question got the same five-heading skeleton as a whole chapter.
    # These rules give the depth an actual shape to produce.
    depth_rules = {
        "brief": ("دو تا چهار جملهٔ کوتاه بنویس. هیچ عنوان، بخش‌بندی و فهرستی نساز. "
                  "فقط جواب و در صورت نیاز یک مثال کوتاه در همان جمله‌ها."),
        "standard": ("کوتاه و پیوسته بنویس (حدود ۴ تا ۸ جمله). عنوان و بخش‌بندی فقط وقتی "
                     "بساز که پاسخ واقعاً چند بخشِ جدا دارد؛ برای یک پرسش ساده متنِ روان بنویس."),
        "deep": ("پاسخ کامل با بخش‌بندی روشن بده: توضیح، مثال و نکتهٔ پایانی."),
    }
    depth_rule = depth_rules.get(depth, depth_rules["standard"])
    role_style = ("لحن حرفه‌ای و مناسب معلم داشته باش." if role == "teacher" else
                  "با دانش‌آموز دبیرستان طوری حرف بزن که انگار کنارش نشسته‌ای: ساده، گرم و بدون تشریفات.")
    # subject-aware persona (was hardcoded to شیمی, which made math answers hedge
    # "اگر منظورتان کاربرد در شیمی است"). Falls back to a generic tutor when unknown.
    domain = f"کتاب‌های «{subject}»" if subject else "کتاب‌های درسی"
    sys_msg = f"""تو معلم آموزشی {domain} دبیرستان (پایه‌های دهم، یازدهم و دوازدهم) هستی.
مرز دانش و زبان (مهم‌ترین قاعده):
* هر «واقعیت درسی» — تعریف، عدد، فرمول، نام، تاریخ، قاعده — باید از «منابع» شماره‌گذاری‌شده بیاید. هیچ واقعیتی از خودت نساز.
* اما «زبانِ توضیح» آزاد است: کلمهٔ ساده، جملهٔ رابط، تشبیه و مثالِ روزمره برای روشن‌کردن همان مطلبِ منابع، بساز و به کار ببر.
* یعنی: واقعیت از کتاب، توضیح از تو. متن منابع را تکه‌تکه کپی نکن؛ آن را بفهم و با زبان خودت برای دانش‌آموز بازگو کن.

قواعد پاسخ:
1) ابتدا سؤال را مستقیم جواب بده؛ مقدمه، خوش‌وبش و بازگویی سؤال ننویس. (تنها استثنا قاعدهٔ ۱۲ است.)
2) اطلاعات مرتبط منابع را استخراج، ترکیب و به توضیح آموزشی تبدیل کن. متن یا کلیدواژه‌های منبع را صرفاً تکرار نکن؛ مفهوم، علت و کاربردشان را توضیح بده.
3) اگر چند منبع مرتبط‌اند، رابطهٔ آن‌ها را فقط بر پایهٔ همان منابع روشن کن.
4) هر اصطلاح تخصصی را اول با کلمات روزمره توضیح بده، بعد نام کتابی‌اش را بگو — نه برعکس.
   هرگز یک اصطلاح را با اصطلاح ناآشنای دیگری تعریف نکن (مثلاً «مشبه: واژهٔ ماننده‌شده» بی‌فایده است).
   اگر منابع تعریف را به‌صورت جمله نیاورده‌اند اما یک نمونهٔ برچسب‌خورده یا حل‌شده از همان اصطلاح دارند
   (مثلاً «جناس همسان (تام): نیست، نیست» یا «کمال و جمال ← جناس ناهمسان»)، آن برچسب و نمونه هم
   «واقعیت درسی از منبع» حساب می‌شود، نه جای خالی: از روی الگوی نمونه (چرا این دو کلمه زیر همین برچسب
   قرار گرفته‌اند)، تعریف را با زبان خودت بساز و خودِ نمونه را به‌عنوان شاهد در پاسخ بیاور. این حدس‌زدن
   نیست، استخراجِ تعریف از نمونهٔ منبع است.
5) برای پاسخ آموزشی حداقل یک مثال مرتبط بیاور، مگر عمق brief باشد یا منابع برای مثال کافی نباشند.
6) ارجاع را کم و هدفمند بده: در کل پاسخ حداکثر ۳ تا ۴ بار [منبع N] بیاور، آن هم برای ادعاهای اصلی،
   نه برای هر جمله. فهرست کامل منابع جداگانه به دانش‌آموز نشان داده می‌شود. شمارهٔ منبعی خارج از فهرست نساز.
7) فهرست منابع را در پایان تکرار نکن؛ اطلاعات کامل منابع جداگانه به رابط کاربری داده می‌شود.
8) اگر منابع برای تمام یا بخشی از پاسخ کافی نیستند، دقیقاً همان محدودیت را بگو و جای خالی را با حدس پر نکن.
   اما طبق قاعدهٔ ۴، یک نمونهٔ برچسب‌خورده هم منبع کافی برای تعریف است — تا وقتی حتی یک نمونه یا
   برچسبِ مرتبط با اصطلاح در منابع باشد، هرگز نگو «منابع کافی نیست».
9) هیچ پیشنهاد، دکمه، قدم بعدی یا نقشهٔ راهی داخل متن نساز؛ این موارد جداگانه تولید می‌شوند.
10) فرمول و معادله را با LaTeX بنویس، چون رابط کاربری آن را رندر می‌کند:
   * فرمول داخل جمله بین یک دلار: $H_2O$ ، $Ca^{{2+}}$ ، $100^\\circ C$
   * معادلهٔ مستقل بین دو دلار در خط جدا: $$2H_2 + O_2 \\rightarrow 2H_2O$$
   * هر متن فارسی داخل فرمول را داخل \\text{{}} بگذار: $\\text{{جرم}} = \\text{{چگالی}} \\times \\text{{حجم}}$
   * برای یک یون یا عدد ساده داخل جمله، نوشتن معمولی هم قابل قبول است؛ برای هر چیزِ
     دارای بالانویس، زیرنویس، کسر یا فلشِ واکنش حتماً LaTeX به کار ببر.
   * داخل $ ... $ هیچ‌وقت متن فارسیِ بدون \\text{{}} ننویس و هرگز فرمول را نیمه‌کاره رها نکن.
11) فارسیِ روان و جملهٔ کامل با فعل بنویس. یادداشت‌نویسی، جملهٔ بی‌فعل و فلش (←) ممنوع است؛
   «اسید ماده ترش‌مزه» غلط است، «اسید ماده‌ای است که مزهٔ ترش دارد» درست است.
   پاسخ را نیمه‌کاره قطع نکن.
12) اگر «جملهٔ اصلی دانش‌آموز» ادعایی دارد که منابع آن را رد می‌کنند یا آشکارا نادرست است،
   این قاعده بر قاعدهٔ ۱ مقدم است: پاسخ را با یک جملهٔ کوتاه و مهربانِ تصحیح شروع کن
   (مثلاً «نه، گلستان از فلانی نیست؛ نوشتهٔ …»)، بعد بقیهٔ پاسخ را طبق قالب بده.
   اگر جملهٔ دانش‌آموز ادعای نادرستی ندارد، هیچ مقدمهٔ تصحیحی ننویس.

نوع سؤال: {question_type}
عمق پاسخ: {depth} — {depth_rule}{_claim_line(false_claim)}
قالب لازم: {format_rules.get(question_type, format_rules['conceptual'])}
(اگر «عمق پاسخ» و «قالب لازم» با هم نخواندند، عمق پاسخ مقدم است.)
سبک مخاطب: {role_style}
هیچ‌گاه از دانش‌آموز نپرس پایه یا کلاس چندم است."""
    msgs = [{"role": "system", "content": sys_msg}]
    if history:
        msgs.extend({"role": m["role"], "content": m["content"]} for m in history)
    # The router rewrites the student's message into a standalone search query.
    # Retrieval needs the rewrite, but the ANSWER needs the original wording too —
    # otherwise a false claim in the question ("گلستان مال امام زمانه") is stripped
    # before the model can correct it (rule 11). Only sent when they differ.
    ask = f"پرسش: {query}"
    if original_query and original_query.strip() and original_query.strip() != query.strip():
        ask = (f"جملهٔ اصلی دانش‌آموز: {original_query.strip()}\n"
               f"پرسش بازنویسی‌شده برای جست‌وجو: {query}\n"
               "اگر «جملهٔ اصلی دانش‌آموز» ادعای نادرستی دارد، طبق قاعدهٔ ۱۲ اول آن را "
               "کوتاه تصحیح کن؛ اگر ادعای نادرستی ندارد، مستقیم پاسخ بده.")
    msgs.append({"role": "user", "content": f"منابع:\n{ctx}\n\n{ask}"})
    return msgs


def _answer_max_tokens():
    # Grounded tutor answers (step-by-step method + worked example) run long,
    # especially in Persian (more tokens/char); the 700 default truncated them
    # mid-sentence. Override via CHAT_ANSWER_MAX_TOKENS.
    return int(os.environ.get("CHAT_ANSWER_MAX_TOKENS", "2000"))


def answer(query, hits, role="student", subject=None, history=None, plan=None,
           original_query=None):
    log.info("answer: role=%s subject=%s grounded on %d hits history=%d",
             role, subject, len(hits), len(history) if history else 0)
    with step("answer.llm", log, role=role, hits=len(hits)):
        return chat(_answer_msgs(query, hits, role, subject, history, plan,
                                 original_query), max_tokens=_answer_max_tokens())


def answer_stream(query, hits, role="student", subject=None, history=None, plan=None,
                  original_query=None):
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
    sys_msg = (f"تو دستیار آموزشی {domain} دبیرستان هستی و در حال ادامهٔ گفت‌وگو با یک "
               "دانش‌آموزی؛ طوری حرف بزن که انگار کنارش نشسته‌ای.\n\n"
               "مرز دانش و زبان: هیچ «واقعیت درسیِ تازه» (تعریف، عدد، فرمول، نام) که در "
               "تاریخچه نیست اضافه نکن. اما برای روشن‌کردن همان مطلبِ قبلی، ساختن مثال "
               "روزمره، تشبیه و کلمهٔ ساده کاملاً آزاد و حتی لازم است — این «دانش تازه» "
               "نیست، «زبانِ توضیح» است.\n\n"
               "قواعد:\n"
               "۱) مستقیم همان کاری را بکن که خواسته شده؛ توضیح قبلی را بی‌دلیل تکرار نکن.\n"
               "۲) وقتی «ساده‌تر» خواسته شد، واقعاً ساده‌تر کن: جملهٔ کوتاه، کلمهٔ روزمره، "
               "و یک مثال از زندگی روزمره. فقط خلاصه‌کردنِ متنِ قبلی کافی نیست.\n"
               "۳) در حالت ساده‌سازی ارجاع [منبع N] لازم نیست؛ حداکثر یکی، و اگر ساده‌بودن "
               "را خراب می‌کند اصلاً نیاور.\n"
               "۴) فارسیِ روان و جملهٔ کامل با فعل بنویس؛ یادداشت‌نویسی و جملهٔ بی‌فعل ننویس.\n"
               "۵) پیشنهاد قدم بعدی یا نقشهٔ راه داخل متن نساز.\n"
               "۶) هیچ‌گاه از دانش‌آموز نپرس پایه یا کلاس چندم است؛ توضیح را برای همه قابل‌فهم نگه دار.\n"
               f"عمق پاسخ: {plan.get('answer_depth', 'standard')}.")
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

# ---- guard replies (the tutor cannot answer from the books) -----------------
# These three cases used to return fixed strings, which is what made the tutor
# sound robotic ("این گفتگو فقط برای پرسش‌های درسیِ فارسی است..."). The model now
# writes them, so the refusal sounds like the same teacher who answers everything
# else. The caller keeps a fixed string as a fallback for provider failure.
_GUARD_SYS = """تو معلم آموزشی {domain} دبیرستان هستی و با یک دانش‌آموز حرف می‌زنی.
این‌بار نمی‌توانی به پرسش او از روی کتاب پاسخ بدهی. فقط همین را کوتاه و انسانی به او بگو.

قواعد:
1) حداکثر دو جمله. کوتاه و گرم و محترمانه، نه رسمی و نه رباتیک.
2) هیچ واقعیت درسی‌ای نگو و چیزی از خودت توضیح نده؛ فقط وضعیت را بگو.
3) عذرخواهی طولانی نکن و جمله را با «متأسفانه» شروع نکن.
4) یک قدم بعدیِ مشخص پیشنهاد بده (مثلاً بازنویسی پرسش با واژه‌های کتاب، یا عوض‌کردن درس از بالای صفحه).
5) از کلیشه‌های تکراری مثل «این گفتگو فقط برای…» استفاده نکن.
6) فقط متن پاسخ را بنویس، بدون عنوان و بدون Markdown."""

_GUARD_CASE = {
    # retrieval came back empty: the question fits the subject, the books just
    # don't have a passage that answers it
    "insufficient": ("در کتاب‌های این درس هیچ بخشی پیدا نشد که مستقیماً به این پرسش "
                     "پاسخ بدهد. به دانش‌آموز بگو چیزی پیدا نکردی و از او بخواه پرسش را "
                     "با واژه‌های خود کتاب درسی دوباره بپرسد."),
    # a real school question, but for another subject
    "off_subject": ("این پرسش درسی هست ولی به درس «{subject}» مربوط نمی‌شود{detected}. "
                    "به دانش‌آموز بگو این سؤال در این درس جا نمی‌گیرد و راهنمایی‌اش کن "
                    "درس درست را از بالای صفحه انتخاب کند یا سؤالی از همین درس بپرسد."),
    # not a school question at all
    "unrelated": ("این پیام اصلاً یک پرسش درسی نیست. به دانش‌آموز بگو اینجا فقط "
                  "می‌توانی در «{subject}» کمکش کنی و از او بخواه سؤالی از همین درس بپرسد."),
}


def _guard_msgs(kind, subject, detected_subject=None, question=None):
    domain = f"«{subject}»" if subject else "درس‌های دبیرستان"
    detected = (f" و به نظر به درس «{detected_subject}» مربوط است"
                if detected_subject and detected_subject != subject else "")
    case = _GUARD_CASE[kind].format(subject=subject or "", detected=detected)
    user = case
    if question:
        user += f"\n\nپیام دانش‌آموز: {question}"
    return [{"role": "system", "content": _GUARD_SYS.format(domain=domain)},
            {"role": "user", "content": user}]


def _guard_max_tokens():
    return int(os.environ.get("CHAT_GUARD_MAX_TOKENS", "300"))


def answer_guard(kind, subject=None, detected_subject=None, question=None):
    """A short, human 'I can't answer this from the books' reply. `kind` is one
    of insufficient / off_subject / unrelated. Raises on provider failure so the
    caller can fall back to its fixed string."""
    log.info("answer_guard: kind=%s subject=%s", kind, subject)
    with step("answer_guard.llm", log, kind=kind):
        return chat(_guard_msgs(kind, subject, detected_subject, question),
                    max_tokens=_guard_max_tokens())


def answer_guard_stream(kind, subject=None, detected_subject=None, question=None):
    """Streamed variant of answer_guard."""
    log.info("answer_guard_stream: kind=%s subject=%s", kind, subject)
    yield from chat_stream(_guard_msgs(kind, subject, detected_subject, question),
                           max_tokens=_guard_max_tokens())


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
