#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
BM25 lexical retrieval over a subject's chunk collection.

Why this exists next to the dense channel: an embedding matches on *meaning*,
which is exactly wrong when the load-bearing part of a question is a proper
noun. Measured on this corpus — for «گلستان مال امام زمانه» the dense channel
locked onto the function words «مال» (possession) and «زمانه» (from «امام
زمان», colliding with the literary «دفتر زمانه») and returned 20 candidates in
which the words «گلستان» and «سعدی» did not appear even once. The chunk that
answers the question was not in the pool at all, so no amount of reranking or
diversification downstream could recover it.

BM25 scores the literal words instead, so a chunk containing «گلستان» is found
because it contains «گلستان». It is not a replacement for the dense channel —
it cannot match a paraphrase — which is why both run and their candidates are
merged (see ai/rag/retrieve.py).

The index is built once per collection from the stored chunks and cached for
the process. The corpus is static at runtime (it is rebuilt offline by
ai/cli/load_vectordb.py), so a rebuild is only triggered when the collection's
document count changes.
"""
import math
import os
import re
import threading
from collections import Counter
from typing import Dict, List, Optional

from ai.common.logging import get_logger, step
from ai.rag.where import matches as where_matches

log = get_logger("ai.rag.lexical")

# BM25 free parameters. k1 controls term-frequency saturation, b the strength of
# the document-length normalization. These are the standard defaults and there is
# no tuning data for this corpus that would justify moving them.
BM25_K1 = float(os.environ.get("BM25_K1", "1.5"))
BM25_B = float(os.environ.get("BM25_B", "0.75"))

# Persian folding: the same normalization the retrieval side uses, so a query
# typed with Arabic ي/ك matches a chunk stored with Persian ی/ک. ZWNJ becomes a
# space, which splits «می‌خوام» into tokens that match «می خوام».
_FA_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه", "‌": " "})
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def tokenize(text: str) -> List[str]:
    """Fold, strip punctuation, split on whitespace, drop single characters.

    Single-character tokens are dropped because the corpus is full of OCR crumbs
    ("a", "پ", "۵") that carry no meaning but would otherwise match.
    """
    folded = str(text or "").translate(_FA_FOLD).translate(_DIGITS).lower()
    return [t for t in _PUNCT_RE.sub(" ", folded).split() if len(t) > 1]


class BM25Index:
    """An in-memory BM25 index over one collection's chunks."""

    def __init__(self, payloads: List[Dict]):
        self.payloads = payloads
        self.docs = [tokenize(p.get("normalized_text") or "") for p in payloads]
        self.n = len(self.docs)
        self.avgdl = (sum(len(d) for d in self.docs) / self.n) if self.n else 0.0
        self.tfs = [Counter(d) for d in self.docs]
        df = Counter()
        for doc in self.docs:
            df.update(set(doc))
        # Robertson/Sparck-Jones idf with the +1 guard, so a term appearing in
        # every document scores ~0 rather than going negative. This is what makes
        # ubiquitous Persian question words («است», «کتاب») cost almost nothing
        # without needing a hand-maintained stopword list.
        self.idf = {t: math.log(1 + (self.n - c + 0.5) / (c + 0.5))
                    for t, c in df.items()}

    def search(self, query: str, k: int = 50,
               where: Optional[Dict] = None) -> List[Dict]:
        """Top-k chunks for `query`, in the {payload, score} shape the dense
        channel returns, so both feed the same downstream ranking."""
        terms = tokenize(query)
        if not terms or not self.n:
            return []
        scored = []
        for i, tf in enumerate(self.tfs):
            payload = self.payloads[i]
            # Same filter semantics as the dense channel's Chroma query (RAG-011).
            if where and not where_matches(payload, where):
                continue
            dl = len(self.docs[i])
            total = 0.0
            for term in terms:
                freq = tf.get(term)
                if not freq:
                    continue
                total += (self.idf.get(term, 0.0) * freq * (BM25_K1 + 1)
                          / (freq + BM25_K1 * (1 - BM25_B + BM25_B * dl / self.avgdl)))
            if total > 0:
                scored.append((total, i))
        scored.sort(key=lambda t: t[0], reverse=True)
        # `bm25_score` is unbounded and NOT comparable to the dense cosine score;
        # the fusion step downstream ranks by position, never by mixing the two.
        return [{"payload": self.payloads[i], "bm25_score": s, "score": None}
                for s, i in scored[:k]]


_INDEX_CACHE: Dict[str, "BM25Index"] = {}
_INDEX_COUNTS: Dict[str, int] = {}
_INDEX_LOCK = threading.Lock()


def get_index(store, collection: str) -> Optional[BM25Index]:
    """Build (once) and return the BM25 index for `collection`.

    Rebuilds only if the collection's document count changed. Returns None if the
    index cannot be built, so a lexical failure degrades to dense-only retrieval
    rather than breaking the answer path.
    """
    try:
        count = store.count()
    except Exception as e:  # noqa: BLE001 -- lexical search is an enhancement
        log.warning("bm25: cannot count %s: %s: %s", collection, type(e).__name__, e)
        return None
    cached = _INDEX_CACHE.get(collection)
    if cached is not None and _INDEX_COUNTS.get(collection) == count:
        return cached
    with _INDEX_LOCK:
        cached = _INDEX_CACHE.get(collection)
        if cached is not None and _INDEX_COUNTS.get(collection) == count:
            return cached
        try:
            with step("bm25.build", log, collection=collection, chunks=count):
                payloads = store.get_payloads()
                index = BM25Index(payloads)
        except Exception as e:  # noqa: BLE001
            log.warning("bm25: build failed for %s: %s: %s",
                        collection, type(e).__name__, e)
            return None
        _INDEX_CACHE[collection] = index
        _INDEX_COUNTS[collection] = count
        log.info("bm25: indexed %d chunks for %s (avgdl=%.1f)",
                 index.n, collection, index.avgdl)
        return index
