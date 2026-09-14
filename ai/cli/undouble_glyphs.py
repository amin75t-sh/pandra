#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Repair labels whose every glyph the PDF text layer emitted twice.

Bold pedagogical labels in several text-layer books come out doubled:
«تتممرریینن 11 33» (= تمرین ۱-۳), «پپررسسشش», «ججغغررااففییاا». The letters are all
there, so this is mechanically reversible -- but a wrong collapse silently corrupts
a real word, so the rules are conservative:

  * a token is "doubled" only if EVERY consecutive pair of characters is equal
    (after unifying ي/ی and ك/ک, which the text layer mixes inside one label);
  * a doubled token of 4+ characters collapses only if the result is a word the
    clean corpus already uses (vocab);
  * short doubled tokens -- «وو», «11», «؟؟» -- collapse only when chained to such a
    collapse, since outside a doubled label they are ordinary text.

Changing text leaves the chunk id unchanged, and prepare_embeddings.py skips ids
it has already embedded -- so repaired chunks are also removed from
embeddings_ready.jsonl and Chroma here, to be re-embedded as missing.

Usage:
  python3 -m ai.cli.undouble_glyphs geography_10 physics_11            # dry run
  python3 -m ai.cli.undouble_glyphs geography_10 physics_11 --write
  then: python3 -m ai.cli.sync_corpus --write
        python3 -m ai.cli.prepare_embeddings && python3 -m ai.cli.load_vectordb
"""
import argparse
import json
import os
import re
import sys
from collections import Counter

_SPLIT = re.compile(r"(\s+)")
_LETTERS = re.compile(r"[؀-ۿ]+")


def _unify(t):
    return t.replace("ي", "ی").replace("ك", "ک")


def _collapse(token):
    """The token with every pair collapsed, or None if it is not fully doubled."""
    u = _unify(token)
    if len(u) < 2 or len(u) % 2:
        return None
    if any(u[i] != u[i + 1] for i in range(0, len(u), 2)):
        return None
    return u[::2]


def _core(t):
    m = _LETTERS.findall(t)
    return "".join(m)


def undouble_text(text, vocab):
    parts = _SPLIT.split(text)
    idx = [i for i, p in enumerate(parts) if p and not p.isspace()]
    collapsed = {i: _collapse(parts[i]) for i in idx}
    # only a collapse into a known word of 3+ letters is evidence of a doubled
    # label; shorter ones (بر, خط, digits, punctuation) are too easy to match by
    # accident and may only ride along a chain started by such evidence
    strong = {i for i in idx
              if collapsed[i] is not None and len(_core(collapsed[i])) >= 3
              and _core(collapsed[i]) in vocab}
    run = set(strong)
    for order in (idx, list(reversed(idx))):
        prev_in_run = False
        for i in order:
            if i in strong:
                prev_in_run = True
            elif prev_in_run and collapsed[i] is not None and len(_core(collapsed[i])) < 3:
                run.add(i)
            else:
                prev_in_run = False
    for i in run:
        parts[i] = collapsed[i]
    return "".join(parts)


# ---- corpus driver --------------------------------------------------------------
def build_vocab(records, min_count=2):
    counts = Counter()
    for r in records:
        for tok in (r.get("normalized_text") or r.get("text") or "").split():
            if _collapse(tok) is None:
                core = _core(_unify(tok))
                if len(core) >= 2:
                    counts[core] += 1
    return {w for w, n in counts.items() if n >= min_count}


def main() -> int:
    from ai.config import OUTPUT_DIR, get_books_meta, get_collection_for_subject
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("books", nargs="+")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    books_out = os.path.join(OUTPUT_DIR, "books")
    everything = []
    for b in get_books_meta():
        p = os.path.join(books_out, b["book_id"], "chunks_clean.jsonl")
        if os.path.exists(p):
            everything += [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
    vocab = build_vocab(everything)
    print(f"vocab: {len(vocab)} corpus words (count >= 2)")

    repaired_by_coll = {}
    for bid in args.books:
        meta = next((b for b in get_books_meta() if b["book_id"] == bid), None)
        path = os.path.join(books_out, bid, "chunks_clean.jsonl")
        if meta is None or not os.path.exists(path):
            print(f"[{bid}] unknown book or no chunks -- skipped")
            continue
        rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
        changed, examples = [], []
        for r in rows:
            for key in ("normalized_text", "text", "section_title"):
                if r.get(key):
                    new = undouble_text(r[key], vocab)
                    if new != r[key]:
                        if key != "section_title" and len(examples) < 4:
                            before = [t for t in r[key].split() if t not in new.split()][:3]
                            examples.append(f"{' '.join(before)} -> "
                                            f"{' '.join(undouble_text(t, vocab) for t in before)}")
                        r[key] = new
                        if r["id"] not in changed:
                            changed.append(r["id"])
        print(f"[{bid}] {len(changed)} chunks repaired")
        for e in examples:
            print(f"     {e}")
        if args.write and changed:
            tmp = path + ".undouble.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            os.replace(tmp, path)
            repaired_by_coll.setdefault(get_collection_for_subject(meta["subject"]), []).extend(changed)

    if not args.write:
        print("dry run -- nothing written. Re-run with --write to apply.")
        return 0

    # force re-embedding: drop the repaired ids' vectors so they load as "missing"
    ids = {i for v in repaired_by_coll.values() for i in v}
    emb = os.path.join(OUTPUT_DIR, "embeddings_ready.jsonl")
    kept = [l for l in open(emb, encoding="utf-8") if l.strip() and json.loads(l)["id"] not in ids]
    tmp = emb + ".undouble.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(kept)
    os.replace(tmp, emb)
    from ai.index.vector_store import get_store
    for coll, cids in repaired_by_coll.items():
        store = get_store(coll)
        present = store.existing_ids(cids)
        if present:
            store.col.delete(ids=list(present))
        print(f"  {coll}: {len(present)} vectors dropped for re-embedding")
    print("done. Next: python3 -m ai.cli.sync_corpus --write && "
          "python3 -m ai.cli.prepare_embeddings && python3 -m ai.cli.load_vectordb")
    return 0


if __name__ == "__main__":
    sys.exit(main())
