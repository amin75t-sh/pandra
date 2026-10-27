"""Read-only quality scan of published final exams. Prints JSON to stdout."""
import json, re, sqlite3, collections, os

DB = "file:/app/output/roadmaps.db?mode=ro"
CHROMA = "/app/ai/output/chroma_db/chroma.sqlite3"

FA_WORD = re.compile(r"[؀-ۿ‌]{3,}")
PRES_FORMS = re.compile(r"[ﭐ-﷿ﹰ-﻿]")
BAD_CHARS = re.compile(r"[�\x00-\x08\x0B\x0C\x0E-\x1F]")
MOJIBAKE = re.compile(r"[ØÙÚÛ][\x80-\xBF\u0080-¿]|Ã[\x80-\xBF\u0080-¿]")
CID = re.compile(r"\(cid:\d+\)")
SINGLE_RUN = re.compile(r"(?:(?<![\w؀-ۿ])[ء-يپچژکگی](?![\w؀-ۿ])\s+){3,}")
DANGLING_ZWNJ = re.compile(r"(?<![؀-ۿ])‌|‌(?![؀-ۿ])")
HTML_TAG = re.compile(r"</?(div|span|p|br|hr|table|thead|tbody|tr|td|th|b|i|u|s|sub|sup|img|strong|em|font|li|ul|ol|center|h[1-6]|a|style|script)\b[^>]*>", re.I)
HTML_ENT = re.compile(r"&(nbsp|lt|gt|amp|quot|zwnj|#\d+|#x[0-9a-f]+);", re.I)
LATEX = re.compile(r"\$[^$]*\$|\\\([^)]*\\\)|\\\[.*?\\\]", re.S)


DOUBLED = re.compile(r"([\u0621-\u064A\u067E\u0686\u0698\u06A9\u06AF])\1")
LAMALEF = re.compile(r"\u0627\u0627\u0644|\u0627[\u0623\u0625\u0622]\u0644")
SHADDA = "\u0651"


def is_stretched(w, vocab):
    """A letter repeated by a broken PDF text layer: «انننرژی», «خاانواده»."""
    n = norm(w)
    if len(n) < 3 or SHADDA in w or n.startswith("نن") or vocab[n] > 0:
        return False
    for m in DOUBLED.finditer(n):
        c = m.group(1)
        if c in "هلیو":
            continue
        once = re.sub(re.escape(c) + "{2,}", c, n)
        gone = re.sub(re.escape(c) + "{2,}", "", n)
        if c == "ا" or vocab[once] > 0 or vocab[gone] > 0:
            return True
    return False


HARAKAT = re.compile(r"[ً-ٰٟـۖ-ۭ]")


def norm(w):
    w = HARAKAT.sub("", w).replace("‌", "").replace("ي", "ی").replace("ك", "ک").replace("ى", "ی")
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ٱ", "ا"), ("ة", "ه"), ("ؤ", "و"), ("ئ", "ی"), ("؛", ""), ("،", "")):
        w = w.replace(a, b)
    return w


def textbook_vocab():
    vocab = collections.Counter()
    if not os.path.exists(CHROMA):
        return vocab
    c = sqlite3.connect(f"file:{CHROMA}?mode=ro", uri=True)
    for (doc,) in c.execute("select string_value from embedding_metadata where key='chroma:document'"):
        for w in FA_WORD.findall(doc or ""):
            vocab[norm(w)] += 1
    return vocab


def main():
    vocab = textbook_vocab()
    db = sqlite3.connect(DB, uri=True)
    db.row_factory = sqlite3.Row
    exams = db.execute("select * from final_exams where status='published'").fetchall()
    qs = collections.defaultdict(list)
    for q in db.execute("select q.* from final_exam_questions q join final_exams e on e.id=q.exam_id "
                        "where e.status='published' order by q.position"):
        qs[q["exam_id"]].append(q)

    # exam-corpus word frequency, to tell a rare-but-real word from OCR junk
    corpus = collections.Counter()
    for rows in qs.values():
        for q in rows:
            for f in ("body_md", "official_answer_md"):
                for w in FA_WORD.findall(LATEX.sub(" ", q[f] or "")):
                    corpus[norm(w)] += 1

    out = []
    for e in exams:
        rows = [q for q in qs[e["id"]] if q["hidden_at"] is None]
        r = {"id": e["id"], "title": e["title_fa"], "session": e["session_label"], "year": e["year"],
             "grade": e["grade"], "subject": e["subject"], "questions": len(rows),
             "total_score": e["total_score"], "score_sum": round(sum((q["max_score"] or 0) for q in rows), 2),
             "no_answer": [], "empty_body": [], "html": collections.Counter(), "html_q": [],
             "garbled": collections.Counter(), "garbled_samples": [], "garbled_q": set(),
             "unknown_words": [], "unknown_q": collections.Counter(), "words": 0,
             "gib": [], "gib_q": collections.Counter(), "qtext": {}, "strong_q": collections.Counter(), "qsnip": {}, "strong_w": {}, "lamalef": 0, "lamalef_q": set()}
        for q in rows:
            lab = q["label"] or str(q["position"])
            if not (q["official_answer_md"] or "").strip():
                r["no_answer"].append(lab)
            if not (q["body_md"] or "").strip():
                r["empty_body"].append(lab)
            for f in ("body_md", "official_answer_md"):
                t = q[f] or ""
                tags = [m.group(1).lower() for m in HTML_TAG.finditer(t)] + \
                       ["&" + m.group(1).lower() for m in HTML_ENT.finditer(t)]
                if tags:
                    r["html"].update(tags); r["html_q"].append(lab)
                for name, rx in (("pres_forms", PRES_FORMS), ("bad_chars", BAD_CHARS), ("mojibake", MOJIBAKE),
                                 ("cid", CID), ("single_letters", SINGLE_RUN), ("dangling_zwnj", DANGLING_ZWNJ)):
                    for m in rx.finditer(t):
                        r["garbled"][name] += 1; r["garbled_q"].add(lab)
                        if len(r["garbled_samples"]) < 4:
                            s = max(0, m.start() - 15)
                            r["garbled_samples"].append(f"{lab}: …{t[s:m.end() + 15]}…".replace("\n", " "))
                for w in FA_WORD.findall(LATEX.sub(" ", t)):
                    if LAMALEF.search(w):
                        r["lamalef"] += 1; r["lamalef_q"].add(lab)
                    if is_stretched(w, vocab):
                        r["strong_q"][lab] += 1
                        r["strong_w"].setdefault(lab, []).append(("Q" if f == "body_md" else "A") + ":" + w)
                    n = norm(w); r["words"] += 1
                    if len(n) >= 4 and vocab and vocab[n] == 0 and corpus[n] == 1:
                        r["unknown_q"][lab] += 1
                        if any(m.group(1) not in "هلیو" for m in DOUBLED.finditer(n)):
                            r["gib"].append(n); r["gib_q"][lab] += 1
                            r["qtext"].setdefault(lab, t[:260].replace("\n", " "))
                        r["unknown_words"].append(n)
        r["html"] = dict(r["html"]); r["garbled"] = dict(r["garbled"]); r["garbled_q"] = sorted(r["garbled_q"])
        r["unknown_rate"] = round(len(r["unknown_words"]) / r["words"], 4) if r["words"] else 0
        r["unknown_words"] = r["unknown_words"][:12]; r["unknown_q"] = dict(r["unknown_q"].most_common(5))
        r["strong_n"] = sum(r["strong_q"].values())
        bad = {k: v for k, v in r["strong_q"].items() if v >= 2}
        snip = {q["label"] or str(q["position"]): (q["body_md"] or "")[:220].replace("\n", " ") for q in rows}
        r["bad_q"] = {k: {"n": v, "text": snip.get(k, ""), "words": r["strong_w"].get(k, [])[:8]} for k, v in sorted(bad.items(), key=lambda x: -x[1])}
        r["strong_q"] = dict(r["strong_q"]); r.pop("strong_w"); r["lamalef_q"] = sorted(r["lamalef_q"])
        r["qids"] = {q["label"] or str(q["position"]): q["id"] for q in rows}
        r["gib_n"] = len(r["gib"]); r["gib"] = r["gib"][:15]; top = [k for k, _ in r["gib_q"].most_common(3)]
        r["gib_q"] = dict(r["gib_q"].most_common(6)); r["qtext"] = {k: r["qtext"][k] for k in top}
        out.append(r)
    print(json.dumps({"vocab_size": len(vocab), "exams": out}, ensure_ascii=False))


main()
