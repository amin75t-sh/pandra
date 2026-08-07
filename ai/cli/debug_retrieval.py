#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Retrieval debugger: dump EVERYTHING the RAG finds for a query, stage by stage,
BEFORE any of it reaches the answering LLM.

Drives the REAL production path (backend/app/services/tutor_rag_service.py):
  normalize_query -> retrieve_multi(...) -> top-K hits
The store is wrapped in a recorder, so every stage below is what production
actually computed — not a reimplementation that could drift from it. Instead of
answering, it saves the stages so you can see where wrong chunks come in.

Stages saved per variant:
  1. normalize   the normalizer's output (retrieval_queries / corrected_query)
  2. dense       each query's top-N with cosine scores + book/chapter/page, as
                 recorded from the real store.query() calls
  3. pool        the deduped union (best score per chunk), score-sorted, tagged
                 with the query that contributed each row
  4. final       what retrieve_multi actually returns — the chunks the LLM would
                 be given — checked against the score-sorted pool's top-K

Two variants run by default so the normalizer can be ruled in or out:
  normalized  = production path (normalize_query expansion)
  raw         = the literal query, no normalization

Usage:
  python3 -m ai.cli.debug_retrieval                        # "مثلثات" / ریاضی
  python3 -m ai.cli.debug_retrieval "مثلثات" --subject ریاضی
  python3 -m ai.cli.debug_retrieval "..." --k 5 --n-dense 20 --variant raw

Output: ai/output/debug/retrieval_<slug>_<timestamp>.json  (full chunk text)
        ai/output/debug/retrieval_<slug>_<timestamp>.txt   (skimmable summary)
"""
import argparse, json, os, re, sys, time, traceback

from ai.rag.clients import RERANK_DISABLED
from ai.rag.retrieve import retrieve_multi, retrieve_topic
from ai.rag.query_normalizer import normalize_query
from ai.index.vector_store import get_store, COLLECTION
from ai.config import get_collection_for_subject
from ai.config.paths import OUTPUT_DIR

DEBUG_DIR = os.path.join(OUTPUT_DIR, "debug")
PREVIEW = 160          # chars of chunk text in the .txt summary (JSON keeps it all)


def _meta(payload, score=None, rerank_score=None):
    """Flatten a store payload into the row shape used across all stages."""
    row = {
        "id": payload.get("id"),
        "score": score,
        "subject": payload.get("subject"),
        "book": payload.get("book"),
        "grade": payload.get("grade"),
        "chapter": payload.get("chapter"),
        "chapter_title": payload.get("chapter_title"),
        "section_title": payload.get("section_title"),
        "page_start": payload.get("page_start"),
        "page_end": payload.get("page_end"),
        "type": payload.get("type"),
        "text": payload.get("normalized_text") or "",
    }
    if rerank_score is not None:
        row["rerank_score"] = rerank_score
    return row


def _normalize(query, subject):
    """Run the query normalizer, tolerating a down CHAT_URL gateway."""
    try:
        nq = normalize_query(query, subject=subject)
        return {"ok": True, "output": nq,
                "queries": (nq.get("retrieval_queries") or [query])[:5],
                "rerank_query": nq.get("corrected_query") or query}
    except Exception as e:                      # gateway down, bad JSON, 429...
        return {"ok": False, "error": f"{type(e).__name__}: {e}",
                "traceback": traceback.format_exc(),
                "queries": [query], "rerank_query": query,
                "note": "normalizer failed -> fell back to the raw query"}


class RecordingStore:
    """Store proxy that remembers what each store.query() call returned, so the
    per-query panel below is the real retrieval, recorded from inside the run."""

    def __init__(self, inner):
        self.inner = inner
        self.calls = []

    def query(self, vector, k=20, where=None):
        results = self.inner.query(vector, k=k, where=where)
        self.calls.append(results)
        return results

    def count(self):
        return self.inner.count()


def run_variant(name, queries, rerank_query, store, where, n_dense, k,
                normalize_info=None, topic=False, question_type=None):
    """Run the production retrieval and record every stage it went through."""
    stage = {"variant": name, "queries": queries, "rerank_query": rerank_query,
             "where": where, "n_dense": n_dense, "k": k,
             "question_type": question_type, "normalize": normalize_info}

    # --- stages 2+4: one real run, recorded ---------------------------------
    rec = RecordingStore(store)
    if topic:
        hits = retrieve_topic(queries, rec, rerank_query=rerank_query,
                              n_dense=n_dense, k=k, where=where,
                              question_type=question_type)
    else:
        hits = retrieve_multi(queries, rec, rerank_query=rerank_query,
                              n_dense=n_dense, k=k, where=where,
                              question_type=question_type)
    stage["mode"] = "topic (chapter-expanded)" if topic else "question"

    per_query, best, origin = [], {}, {}
    # topic mode runs a second, chapter-scoped pass over the same queries; those
    # extra recordings are labelled so the panel stays readable
    labels = list(queries) + [f"{q}  [chapter pass]" for q in queries]
    for q, results in zip(labels, rec.calls):
        per_query.append({
            "query": q,
            "n_results": len(results),
            "rows": [_meta(c["payload"], c["score"]) for c in results],
        })
        for c in results:                       # same keying as retrieve_multi
            key = c["payload"].get("id") or c["payload"]["normalized_text"][:40]
            if key not in best or (c.get("score") or 0) > (best[key].get("score") or 0):
                best[key] = c
                origin[key] = q
    stage["per_query"] = per_query

    # --- stage 3: union pool, best score per chunk, score-sorted -------------
    pool_sorted = sorted(best.items(), key=lambda kv: kv[1].get("score") or 0,
                         reverse=True)
    stage["pool"] = [dict(_meta(c["payload"], c["score"]),
                          pool_index=i, from_query=origin[key])
                     for i, (key, c) in enumerate(pool_sorted)]
    stage["pool_size"] = len(pool_sorted)

    final_rows = [_meta(h["payload"], h.get("score"),
                        rerank_score=h.get("rerank_score")) for h in hits]
    stage["final"] = {
        "rerank_disabled": RERANK_DISABLED,
        "hits": final_rows,                     # what the LLM would be given
        "by_cosine": stage["pool"][:k],         # best-scoring chunks in the pool
        "same_ids": ([r["id"] for r in final_rows]
                     == [r["id"] for r in stage["pool"][:k]]),
    }
    return stage


def _fmt_rows(rows, limit=None):
    out = []
    for i, r in enumerate(rows[:limit] if limit else rows):
        score = r.get("score")
        rr = r.get("rerank_score")
        head = f"  {i+1:2d}. score={score:.4f}" if isinstance(score, float) else f"  {i+1:2d}. score=?"
        if rr is not None:
            head += f" rerank={rr:.6f}"
        if r.get("pool_index") is not None:
            head += f" pool#{r['pool_index']}"
        out.append(head)
        out.append(f"      {r.get('book')} (پایه {r.get('grade')}) | فصل {r.get('chapter')} "
                   f"«{r.get('chapter_title')}» | ص {r.get('page_start')} | {r.get('type')}")
        out.append(f"      عنوان: {r.get('section_title')}")
        text = " ".join((r.get("text") or "").split())[:PREVIEW]
        out.append(f"      متن: {text}…")
        if r.get("from_query"):
            out.append(f"      از پرسش: {r['from_query']}")
    return out


def render_txt(report):
    L = [f"query      : {report['query']}",
         f"subject    : {report['subject']}",
         f"collection : {report['collection']}",
         f"where      : {report['where']}",
         f"n_dense={report['n_dense']}  k={report['k']}  "
         f"topic_mode={report.get('topic_mode')}  "
         f"question_type={report.get('question_type')}  "
         f"RERANK_DISABLED={report['rerank_disabled']}",
         f"generated  : {report['generated_at']}", ""]
    for stage in report["variants"]:
        L += ["=" * 78, f"VARIANT: {stage['variant']}", "=" * 78]
        nz = stage.get("normalize")
        if nz:
            L.append(f"normalizer ok={nz['ok']}" + ("" if nz["ok"] else f"  ({nz.get('error')})"))
        L += [f"queries ({len(stage['queries'])}):"]
        L += [f"  - {q}" for q in stage["queries"]]
        L += [f"rerank_query: {stage['rerank_query']}", ""]
        for pq in stage["per_query"]:
            L += [f"-- dense top-{report['n_dense']} for: {pq['query']}  "
                  f"({pq['n_results']} results)"]
            L += _fmt_rows(pq["rows"], limit=report["n_dense"])
            L.append("")
        L += [f"-- union pool, best score per chunk, score-sorted "
              f"({stage['pool_size']} unique)"]
        L += _fmt_rows(stage["pool"])
        L.append("")
        fin = stage["final"]
        L += [f"-- FINAL top-{report['k']} SENT TO THE LLM "
              f"(rerank_disabled={fin.get('rerank_disabled')})"]
        L += _fmt_rows(fin["hits"])
        L += ["", f"-- for comparison: best-scoring {report['k']} chunks in the pool"]
        L += _fmt_rows(fin["by_cosine"])
        L += ["", f"identical to what was sent? {fin.get('same_ids')}", ""]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Dump RAG retrieval stages for a query")
    ap.add_argument("query", nargs="*", default=[], help="the student's question")
    ap.add_argument("--subject", default="ریاضی")
    ap.add_argument("--k", type=int, default=None,
                    help="final hits (tutor default 5, topic mode 12)")
    ap.add_argument("--n-dense", type=int, default=None,
                    help="dense top-N (tutor default 20, topic mode 40)")
    ap.add_argument("--variant", choices=["both", "normalized", "raw"], default="both")
    ap.add_argument("--topic", action="store_true",
                    help="topic mode: chapter-expanded retrieval, as the tutor uses "
                         "for question_type=broad_learning")
    ap.add_argument("--question-type", default=None,
                    help="e.g. calculation — keeps formula/sidebar chunks unpenalized")
    ap.add_argument("--no-filter", action="store_true",
                    help="drop the where={'subject': ...} filter")
    args = ap.parse_args()

    k = args.k if args.k is not None else (12 if args.topic else 5)
    n_dense = args.n_dense if args.n_dense is not None else (40 if args.topic else 20)
    question_type = args.question_type or ("broad_learning" if args.topic else None)
    query = " ".join(args.query) or "مثلثات"
    subject = args.subject
    collection = get_collection_for_subject(subject) or COLLECTION
    store = get_store(collection)
    where = None if args.no_filter else {"subject": subject}

    report = {
        "query": query, "subject": subject, "collection": collection,
        "where": where, "k": k, "n_dense": n_dense,
        "topic_mode": args.topic, "question_type": question_type,
        "rerank_disabled": RERANK_DISABLED,
        "collection_count": store.count(),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "variants": [],
    }

    if args.variant in ("both", "normalized"):
        nz = _normalize(query, subject)
        report["variants"].append(
            run_variant("normalized", nz["queries"], nz["rerank_query"],
                        store, where, n_dense, k, normalize_info=nz,
                        topic=args.topic, question_type=question_type))
    if args.variant in ("both", "raw"):
        report["variants"].append(
            run_variant("raw", [query], query, store, where, n_dense, k,
                        topic=args.topic, question_type=question_type))

    os.makedirs(DEBUG_DIR, exist_ok=True)
    slug = re.sub(r"[^\w؀-ۿ]+", "_", query).strip("_")[:40] or "query"
    base = os.path.join(DEBUG_DIR, f"retrieval_{slug}_{time.strftime('%Y%m%d_%H%M%S')}")
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    txt = render_txt(report)
    with open(base + ".txt", "w", encoding="utf-8") as f:
        f.write(txt)

    print(txt)
    print(f"\nsaved:\n  {base}.json\n  {base}.txt", file=sys.stderr)


if __name__ == "__main__":
    main()
