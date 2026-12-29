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
from ai.rag.clients import embed_texts, rerank, chat, chat_stream, decide
from ai.rag.conversation_notes import format_notes
from ai.rag.lexical import get_index as get_bm25_index
from ai.index.vector_store import get_store
from ai.rag.query_normalizer import normalize_query
from ai.rag.intent_router import speaks_casually
from ai.common.logging import get_logger, step
from ai.config import get_prompt, render_prompt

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
# Source authority (PRD §5.2, RAG-004): the official book outranks a supplementary
# guide covering the same page. Applied AFTER the reranker, which would otherwise
# re-sort any earlier nudge away. Off only for diagnosis.
OFFICIAL_FIRST = os.environ.get("RAG_OFFICIAL_FIRST", "1").strip().lower() not in {"0", "false", "no"}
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
#
# Which ranker orders the fused pool: "jev" (default, `_jev_rerank`), "llm" (the
# listwise ranker above, kept for rollback) or "cross" (the bge cross-encoder).
# Jev replaced the LLM after a 110-question benchmark across 9 subjects: the gold
# chunk reached the answer prompt in 99% of questions vs 92% for the LLM, with no
# subject losing, at ~1.8s median vs ~11s.
RERANKER = os.environ.get("RAG_RERANKER", "").strip().lower() or "jev"
LLM_RERANK_MAX_DOCS = int(os.environ.get("RAG_LLM_RERANK_MAX_DOCS", "40"))
# Chars of each chunk shown to the ranker. Relevance is judged from the opening
# of a chunk; sending all ~665 chars of 40 chunks would be a 26k-char prompt for
# a decision that does not need it.
LLM_RERANK_DOC_CHARS = int(os.environ.get("RAG_LLM_RERANK_DOC_CHARS", "320"))
# Cap for the cross-encoder path (RAG_RERANKER=cross and the fallback), ~0.5s/doc.
CROSS_RERANK_MAX_DOCS = int(os.environ.get("RAG_CROSS_RERANK_MAX_DOCS", "24"))

# Prompt text lives in ai/config/prompts.yaml (retrieve.rerank_system) so it
# can be edited without touching this file.
_LLM_RERANK_SYS = get_prompt("retrieve.rerank_system")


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


JEV_MAX_DOCS = int(os.environ.get("RAG_JEV_MAX_DOCS", "40"))
# Chars of each chunk Jev reads. Unlike the LLM ranker's 320, Jev is billed per
# input token at a tiny rate and judges each passage on its own, so it gets most
# of the chunk: at 320 chars it ranked WORSE than the LLM, at 800 clearly better
# (the answer often sits past a chunk's opening).
JEV_DOC_CHARS = int(os.environ.get("RAG_JEV_DOC_CHARS", "800"))
# All passages travel in one state and each noul question names its passage id.
# Putting each passage inside its own question instead ranked worse.
_JEV_INSTRUCTIONS = (
    "state.query is a high-school student's question about an Iranian textbook; "
    "state.passages holds candidate textbook passages keyed by id. "
    "Does passage {pid} contain information that helps answer state.query?")
_JEV_CRITERIA = {
    "true": "The passage states facts, definitions, rules, examples or worked "
            "steps that directly help answer the question.",
    "false": "The passage is only on a nearby topic, merely shares words with the "
             "question, or does not help answer it.",
}


def _jev_rerank(query, docs):
    """Score every doc in ONE Jev call (one noul question per passage) and order
    by the yes-probability.

    Same [{index, document, score}] shape as `rerank`, but here the score IS a
    calibrated probability. Raises on any failure, including a missing answer
    for some passage; the caller falls back.
    """
    passages = {f"p{i}": (d or "")[:JEV_DOC_CHARS] for i, d in enumerate(docs)}
    questions = {pid: {"type": "noul",
                       "instructions": _JEV_INSTRUCTIONS.format(pid=pid),
                       "criteria": _JEV_CRITERIA}
                 for pid in passages}
    answers = decide({"query": query, "passages": passages}, questions)
    scored = []
    for i, d in enumerate(docs):
        prob = (answers.get(f"p{i}") or {}).get("noul")
        if not isinstance(prob, (int, float)):
            raise ValueError(f"jev: no noul for p{i}: {answers.get(f'p{i}')!r}")
        scored.append({"index": i, "document": d, "score": float(prob)})
    # Stable on ties, so equal probabilities keep the fused order.
    return sorted(scored, key=lambda r: r["score"], reverse=True)


def _rank_docs(query, docs):
    """Rank `docs` with whichever ranker is configured, degrading safely.

    Jev or LLM ranker (per RERANKER) -> cross-encoder -> incoming order. A
    ranking failure must never fail the answer; it only costs ordering quality.
    """
    if RERANKER in {"llm", "jev"} and len(docs) > 1:
        ranker, cap = ((_jev_rerank, JEV_MAX_DOCS) if RERANKER == "jev"
                       else (_llm_rerank, LLM_RERANK_MAX_DOCS))
        try:
            with step(f"retrieve.{RERANKER}_rerank", log, docs=len(docs)):
                return ranker(query, docs[:cap])
        except Exception as e:  # noqa: BLE001 -- ranking is best-effort
            log.warning("%s_rerank failed, falling back: %s: %s",
                        RERANKER, type(e).__name__, e)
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


def _is_supplementary(candidate):
    p = candidate["payload"]
    return p.get("source_kind") == "supplementary" or p.get("is_official") is False


def _prefer_official(shortlist, k):
    """Keep the guide out while the official book can fill the answer.

    `shortlist` is in reranker order. When it holds at least `k` official chunks,
    the supplementary ones are dropped for this turn; otherwise they are appended
    AFTER every official chunk, filling only the missing slots. A pool with no
    official chunk at all (a chapter only the guide covers) is returned as is,
    so those questions are still answered.
    """
    if not OFFICIAL_FIRST:
        return shortlist
    official = [c for c in shortlist if not _is_supplementary(c)]
    if not official or len(official) == len(shortlist):
        return shortlist
    if len(official) >= k:
        log.info("retrieve: official-first kept %d official, dropped %d supplementary",
                 len(official), len(shortlist) - len(official))
        return official
    supplementary = [c for c in shortlist if _is_supplementary(c)]
    fill = supplementary[:k - len(official)]
    log.info("retrieve: official-first %d official + %d supplementary gap-fill",
             len(official), len(fill))
    return official + fill


def _own_grade_first(hits, prefer_grade):
    """Stable reorder: the learner's own grade leads, earlier grades follow.

    Selection is untouched — a grade-12 learner asking about the mole still gets
    the grade-10 definition — only the order changes, which decides which source
    the model reads first and which one becomes [منبع ۱] (RAG-003)."""
    if not prefer_grade:
        return hits
    own = [h for h in hits if str(h["payload"].get("grade")) == str(prefer_grade)]
    rest = [h for h in hits if str(h["payload"].get("grade")) != str(prefer_grade)]
    return own + rest


def _rank(pool, rerank_query, k, question_type=None, boost_chapters=(),
          store=None, use_mmr=True, prefer_grade=None):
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
    shortlist = _prefer_official(shortlist, k)
    if not use_mmr or len(shortlist) <= k:
        return _own_grade_first(shortlist[:k], prefer_grade)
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
    return _own_grade_first(hits, prefer_grade)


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
                   question_type=None, collection=None, prefer_grade=None):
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
        return _rank(pool, rerank_query, k, question_type, store=store,
                     prefer_grade=prefer_grade)


def retrieve_topic(queries, store, rerank_query, n_dense=40, k=12, where=None,
                   question_type=None, prefer_grade=None):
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
            return _rank(pool, rerank_query, k, question_type,
                         prefer_grade=prefer_grade)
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
        return _rank(pool, rerank_query, k, question_type, boost_chapters=set(targets),
                     prefer_grade=prefer_grade)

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


def _is_casual(role, learner_text, history):
    """Whether to answer in spoken Persian. Read from the learner's words here
    rather than carried on the plan, so every path that builds a prompt
    (including plan=None callers) gets it. A teacher always gets their own style."""
    return role != "teacher" and speaks_casually(learner_text, history)


def _role_style(role, casual):
    """The «سبک مخاطب» line: the teacher's, or the student's in their register."""
    styles = get_prompt("retrieve.answer_role_style")
    if role == "teacher":
        return styles["teacher"]
    return styles["student_casual"] if casual else styles["student"]


def _with_casual_note(turn, casual):
    """The learner's turn, with the register repeated after it when casual: the
    system prompt alone left most casual questions with textbook prose."""
    return f"{turn}\n\n{get_prompt('retrieve.casual_turn_note')}" if casual else turn


def _answer_msgs(query, hits, role, subject, history=None, plan=None,
                 original_query=None, notes=None):
    """Build the grounded system+user messages shared by answer() and answer_stream().

    `history`, when given, is a list of prior turns as OpenAI-shaped dicts
    (``{"role": "user"|"assistant", "content": str}``), oldest first. They are
    spliced between the system persona and the final ``منابع:.../پرسش`` user
    message so the grounded answer can resolve follow-ups ("توضیح ساده‌تر بده")
    without the student having to restate the topic. ``history=None`` keeps the
    original two-message behaviour (used by the CLI and legacy callers).
    `notes` are facts recalled from earlier in the chat than `history` reaches;
    they are appended to the system message."""
    ctx = "\n\n".join(
        f"[منبع {i+1} | کتاب {h['payload'].get('book')} (پایه {h['payload'].get('grade')}) "
        f"| فصل {h['payload'].get('chapter')} | صفحه {h['payload']['page_start']}]\n"
        f"{h['payload']['normalized_text']}"
        for i, h in enumerate(hits))
    plan = plan or {}
    question_type = plan.get("question_type") or "conceptual"
    depth = plan.get("answer_depth") or "standard"
    false_claim = (plan.get("false_claim") or "").strip()
    # Prompt text (system persona, per-question-type/depth/role fragments) lives
    # in ai/config/prompts.yaml (retrieve.*) so it can be edited without touching
    # this file.
    format_rules = get_prompt("retrieve.answer_format_rules")
    # The «ساده‌تر توضیح بده» chip is classified `followup` by some models and
    # `rag_question` by others, so the instruction has to exist on BOTH paths or
    # the everyday example appears only half the time.
    wants_simpler = _wants_simpler(query, original_query)
    if wants_simpler:
        # get_prompt() is lru_cache'd -- this dict is shared across every
        # request. Copy before mutating or the override leaks process-wide.
        format_rules = dict(format_rules)
        format_rules[question_type] = get_prompt("retrieve.answer_simpler_override")
    # `answer_depth` used to be printed in the prompt and nothing else, so a
    # one-line question got the same five-heading skeleton as a whole chapter.
    # These rules give the depth an actual shape to produce.
    depth_rules = get_prompt("retrieve.answer_depth_rules")
    depth_rule = depth_rules.get(depth, depth_rules["standard"])
    # The learner's own sentence, not the normalizer's corrected (formalized) query.
    casual = _is_casual(role, original_query or query, history)
    role_style = _role_style(role, casual)
    # subject-aware persona (was hardcoded to شیمی, which made math answers hedge
    # "اگر منظورتان کاربرد در شیمی است"). Falls back to a generic tutor when unknown.
    domain = f"کتاب‌های «{subject}»" if subject else "کتاب‌های درسی"
    format_rule = format_rules.get(question_type, format_rules["conceptual"])
    if role != "teacher" and question_type == "calculation" and not wants_simpler:
        format_rule = get_prompt("retrieve.student_calculation_format")
    sys_msg = render_prompt("retrieve.answer_system", domain=domain,
                            question_type=question_type, depth=depth,
                            depth_rule=depth_rule, claim_line=_claim_line(false_claim),
                            format_rule=format_rule, role_style=role_style,
                            voice_rules=get_prompt("retrieve.voice_rules"),
                            decimal_rule=get_prompt("retrieve.decimal_rule"))
    if role != "teacher":
        sys_msg += "\n\n" + get_prompt("retrieve.student_exercise_rules")
    notes_block = format_notes(notes)
    if notes_block:
        sys_msg = f"{sys_msg}\n\n{notes_block}"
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
    msgs.append({"role": "user",
                 "content": _with_casual_note(f"منابع:\n{ctx}\n\n{ask}", casual)})
    return msgs


def _answer_max_tokens():
    # Grounded tutor answers (step-by-step method + worked example) run long,
    # especially in Persian (more tokens/char); the 700 default truncated them
    # mid-sentence. Override via CHAT_ANSWER_MAX_TOKENS.
    return int(os.environ.get("CHAT_ANSWER_MAX_TOKENS", "2000"))


def answer(query, hits, role="student", subject=None, history=None, plan=None,
           original_query=None, notes=None):
    log.info("answer: role=%s subject=%s grounded on %d hits history=%d",
             role, subject, len(hits), len(history) if history else 0)
    with step("answer.llm", log, role=role, hits=len(hits)):
        return chat(_answer_msgs(query, hits, role, subject, history, plan,
                                 original_query, notes=notes),
                    max_tokens=_answer_max_tokens(), strict=True)


def answer_stream(query, hits, role="student", subject=None, history=None, plan=None,
                  original_query=None, notes=None):
    """Yield answer text deltas (streamed), grounded in `hits`."""
    log.info("answer_stream: role=%s subject=%s hits=%d history=%d",
             role, subject, len(hits), len(history) if history else 0)
    yield from chat_stream(_answer_msgs(query, hits, role, subject, history, plan,
                                        original_query, notes=notes),
                           max_tokens=_answer_max_tokens())


def _direct_msgs(text, subject, history, plan=None, notes=None):
    """Build the conversational messages for a direct (non-grounded) reply.

    Used for follow-ups and chitchat the intent router decided NOT to send
    through RAG (so they never hit the «not found in books» fallback). Unlike
    ``_answer_msgs`` there is no strict «answer only from sources» clamp and no
    retrieved context — the model continues the discussion from history."""
    domain = f"درس «{subject}»" if subject else "درس‌های دبیرستان"
    plan = plan or {}
    casual = _is_casual("student", text, history)
    sys_msg = render_prompt("retrieve.direct_system", domain=domain,
                            answer_depth=plan.get("answer_depth", "standard"),
                            voice_rules=get_prompt("retrieve.voice_rules"),
                            role_style=_role_style("student", casual),
                            decimal_rule=get_prompt("retrieve.decimal_rule"))
    sys_msg += "\n\n" + get_prompt("retrieve.student_exercise_rules")
    notes_block = format_notes(notes)
    if notes_block:
        sys_msg = f"{sys_msg}\n\n{notes_block}"
    msgs = [{"role": "system", "content": sys_msg}]
    if history:
        msgs.extend({"role": m["role"], "content": m["content"]} for m in history)
    msgs.append({"role": "user", "content": _with_casual_note(text, casual)})
    return msgs


def answer_direct(text, subject=None, history=None, plan=None, notes=None):
    """Direct (non-grounded) conversational reply. Skips retrieval entirely —
    used for follow-ups/chitchat where the router decided RAG is not needed."""
    log.info("answer_direct: subject=%s history=%d", subject, len(history) if history else 0)
    with step("answer_direct.llm", log, subject=subject,
              history=len(history) if history else 0):
        return chat(_direct_msgs(text, subject, history, plan, notes=notes),
                    max_tokens=_answer_max_tokens(), strict=True)


def answer_direct_stream(text, subject=None, history=None, plan=None, notes=None):
    """Yield direct (non-grounded) reply deltas, streamed."""
    log.info("answer_direct_stream: subject=%s history=%d", subject, len(history) if history else 0)
    yield from chat_stream(_direct_msgs(text, subject, history, plan, notes=notes),
                           max_tokens=_answer_max_tokens())


# ---- image -> topic -> teaching --------------------------------------------
def _image_reading_block(reading: dict) -> str:
    """The structured reading the vision model extracted, as prompt context."""
    reading = reading or {}
    lines = []
    if reading.get("reading"):
        lines.append(f"خلاصهٔ تصویر: {reading['reading']}")
    if reading.get("subject"):
        lines.append(f"درس تشخیص‌داده‌شده: {reading['subject']}")
    hint = str(reading.get("grade_hint") or "").strip()
    if hint in {"10", "11", "12"}:
        label = {"10": "دهم", "11": "یازدهم", "12": "دوازدهم"}[hint]
        lines.append(f"پایهٔ تشخیص‌داده‌شده: {label}")
    elif hint == "other":
        lines.append("پایهٔ تشخیص‌داده‌شده: پایین‌تر از دهم تا دوازدهم (ابتدایی یا متوسطهٔ اول)")
    topics = [str(t).strip() for t in (reading.get("topics") or []) if str(t).strip()]
    if topics:
        lines.append("مبحث‌ها: " + "؛ ".join(topics))
    questions = reading.get("questions") or []
    if questions:
        lines.append("سؤال‌های تصویر:")
        for q in questions[:15]:
            if not isinstance(q, dict):
                continue
            num = str(q.get("num") or "").strip()
            summary = str(q.get("summary") or "").strip()
            topic = str(q.get("topic") or "").strip()
            line = f"- سؤال {num}: {summary}".strip()
            if topic:
                line += f" (مبحث: {topic})"
            lines.append(line)
    verbatim = [str(v).strip() for v in (reading.get("verbatim") or []) if str(v).strip()]
    if verbatim:
        lines.append("عیناً در تصویر: " + "، ".join(verbatim))
    data = reading.get("data") if isinstance(reading.get("data"), dict) else {}
    if data:
        if reading.get("kind") == "textbook_page" and data.get("text"):
            lines.append("متن صفحه: " + str(data["text"]).strip()[:1200])
        else:
            lines.append("جزئیات: " + json.dumps(data, ensure_ascii=False)[:1200])
    return "\n".join(lines) or "خوانش ساختاریافته‌ای در دسترس نیست."


def _image_teaching_msgs(reading, hits, subject=None, history=None,
                         original_text=None, focus_instruction="", notes=None):
    domain = f"کتاب‌های «{subject}»" if subject else "کتاب‌های درسی"
    reading_block = _image_reading_block(reading)
    focus = (focus_instruction or "").strip()
    focus_block = (f"درخواست فعلی دانش‌آموز: «{focus}»" if focus
                   else "دانش‌آموز درخواست خاصی جز آموزش این تصویر نداشته است.")
    casual = _is_casual("student", focus or original_text or "", history)
    sys_msg = render_prompt(
        "retrieve.image_teaching_system", domain=domain,
        reading_block=reading_block, focus_block=focus_block,
        voice_rules=get_prompt("retrieve.voice_rules"),
        decimal_rule=get_prompt("retrieve.decimal_rule"),
        role_style=_role_style("student", casual))
    notes_block = format_notes(notes)
    if notes_block:
        sys_msg = f"{sys_msg}\n\n{notes_block}"
    msgs = [{"role": "system", "content": sys_msg}]
    if history:
        msgs.extend({"role": m["role"], "content": m["content"]} for m in history)
    if hits:
        ctx = "\n\n".join(
            f"[منبع {i+1} | کتاب {h['payload'].get('book')} (پایه {h['payload'].get('grade')}) "
            f"| فصل {h['payload'].get('chapter')} | صفحه {h['payload']['page_start']}]\n"
            f"{h['payload']['normalized_text']}"
            for i, h in enumerate(hits))
        sources_block = f"منابع:\n{ctx}"
    else:
        sources_block = ("منابع:\n(برای این تصویر منبع کتابی بازیابی نشد؛ از دانش درسی "
                         "خودت ساده و درست آموزش بده و هیچ ارجاع [منبع N] نساز.)")
    ask = "این تصویر را برایم آموزش بده."
    if focus:
        ask = f"درخواست من: {focus}"
    if original_text and original_text.strip() and original_text.strip() != focus:
        ask += f"\nمتن همراه تصویر: {original_text.strip()}"
    msgs.append({"role": "user",
                 "content": _with_casual_note(f"{sources_block}\n\n{ask}", casual)})
    return msgs


def answer_image_teaching(reading, hits, subject=None, history=None,
                          original_text=None, focus_instruction="", notes=None):
    """Non-streamed teaching reply for the image -> topic -> teaching flow."""
    log.info("answer_image_teaching: subject=%s hits=%d history=%d",
             subject, len(hits), len(history) if history else 0)
    with step("answer_image_teaching.llm", log, subject=subject, hits=len(hits)):
        return chat(_image_teaching_msgs(
            reading, hits, subject=subject, history=history,
            original_text=original_text, focus_instruction=focus_instruction,
            notes=notes), max_tokens=_answer_max_tokens(), strict=True)


def answer_teaching_steps(question_text, sources, *, subject=None,
                          tone_guidance="", first_name="", focus_text="",
                          history=None, notes=None):
    """Return raw JSON text for one textbook-grounded TeachingV1 card."""
    ctx = "\n\n".join(
        f"[منبع {i} | کتاب {s.get('book') or ''} | صفحه {s.get('page_start') or ''}]\n"
        f"{s.get('content') or ''}"
        for i, s in enumerate(sources, start=1)
    )
    sys_msg = render_prompt(
        "teaching_card.system",
        subject=subject or "درس",
        tone_guidance=tone_guidance or "",
        first_name=first_name or "",
        focus_text=focus_text or "",
        sources=ctx,
    )
    notes_block = format_notes(notes)
    if notes_block:
        sys_msg = f"{sys_msg}\n\n{notes_block}"
    msgs = [{"role": "system", "content": sys_msg}]
    if history:
        msgs.extend({"role": m["role"], "content": m["content"]} for m in history[-8:])
    msgs.append({"role": "user", "content": question_text})
    with step("answer_teaching_steps.llm", log, subject=subject, sources=len(sources)):
        return chat(msgs, max_tokens=_answer_max_tokens(), temperature=0.2, strict=True)

# ---- guard replies (the tutor cannot answer from the books) -----------------
# These three cases used to return fixed strings, which is what made the tutor
# sound robotic ("این گفتگو فقط برای پرسش‌های درسیِ فارسی است..."). The model now
# writes them, so the refusal sounds like the same teacher who answers everything
# else. The caller keeps a fixed string as a fallback for provider failure.
# Prompt text lives in ai/config/prompts.yaml (retrieve.guard_system /
# retrieve.guard_cases) so it can be edited without touching this file.
_GUARD_SYS = get_prompt("retrieve.guard_system")
_GUARD_CASE = get_prompt("retrieve.guard_cases")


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
