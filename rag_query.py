#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RAG query over the textbook chunks.

Pipeline:  embed query (BGE-M3) -> cosine top-N -> rerank (bge-reranker) -> top-K
           -> answer with Qwen, grounded in the chunks, WITH page citations.

Usage:
  python3 rag_query.py "ضداسیدها چه موادی هستند؟"
  python3 rag_query.py --role teacher "نقش شیمی در سلامت چیست؟"
"""
import sys
from rag_clients import embed_texts, rerank, chat
from vector_store import get_store

def retrieve(query, store, n_dense=20, k=5, where=None):
    qv = embed_texts([query])[0]
    candidates = store.query(qv, k=n_dense, where=where)   # ANN search in the DB
    if not candidates:
        return []
    # rerank the dense candidates with the cross-encoder
    docs = [c["payload"]["normalized_text"] for c in candidates]
    ranked = rerank(query, docs)
    return [candidates[r["index"]] for r in ranked[:k]]

def answer(query, hits, role="student"):
    ctx = "\n\n".join(
        f"[منبع {i+1} | فصل {h['payload'].get('chapter')} | صفحه {h['payload']['page_start']}]\n"
        f"{h['payload']['normalized_text']}"
        for i, h in enumerate(hits))
    if role == "teacher":
        style = ("پاسخ دقیق و کامل بده و در پایان فهرست منابع با شماره صفحه را بیاور.")
    else:
        style = ("به زبان ساده و قابل فهم برای دانش‌آموز توضیح بده و شماره صفحهٔ "
                 "کتاب را در پاسخ ذکر کن.")
    sys_msg = ("تو دستیار آموزشی کتاب شیمی دوازدهم هستی. فقط بر اساس «منابع» زیر "
               "پاسخ بده و از دانش بیرونی استفاده نکن. اگر پاسخ در منابع نبود، بگو "
               "که در کتاب یافت نشد. " + style)
    msgs = [{"role": "system", "content": sys_msg},
            {"role": "user", "content": f"منابع:\n{ctx}\n\nپرسش: {query}"}]
    return chat(msgs)

def main():
    args = sys.argv[1:]
    role = "student"
    if "--role" in args:
        i = args.index("--role"); role = args[i + 1]; del args[i:i + 2]
    query = " ".join(args) or "ضداسیدها چه موادی هستند و چگونه عمل می‌کنند؟"
    store = get_store()
    hits = retrieve(query, store)
    print(f"\nپرسش: {query}\nنقش: {role}\n" + "=" * 60)
    print(answer(query, hits, role))
    print("=" * 60 + "\nمنابع بازیابی‌شده:")
    for i, h in enumerate(hits):
        p = h["payload"]
        print(f"  {i+1}. صفحه {p['page_start']} | فصل {p.get('chapter')} | "
              f"نوع {p['type']} | {p['section_title'][:40]}")

if __name__ == "__main__":
    main()
