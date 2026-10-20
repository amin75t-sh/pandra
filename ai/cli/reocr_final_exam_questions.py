"""Proofread garbled final exam questions against their official PDF pages.

The text layer of some official PDFs is broken: stretched letters («انننرژی»),
a reversed lam-alef («سواالت», «باال»). The quality scan
(.scratch/final-exam-quality/) lists the questions. This tool sends each
exam's pages plus the current text of those questions to the vision model and
asks for the same text with only OCR errors fixed. Every reply is checked
mechanically before it is offered (see `check`), and nothing is written to the
DB: the output is a proposals file for backend/scripts/apply_final_exam_text_fixes.py.

    python -m ai.cli.reocr_final_exam_questions --db /data/roadmaps.db \
        --targets targets.json --out proposals.json [--workers 4]

targets.json: {"<exam_id>": ["<question_id>", ...], ...}
The DB is opened read-only. Re-running resumes: exams already in --out are skipped.
"""
import argparse, base64, difflib, io, json, os, re, sqlite3, sys, threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import pypdfium2 as pdfium

from ai.rag.clients import post_chat
from ai.rag.vision import _extract, _latex_safe_json, _parse

MODEL = os.environ.get("REOCR_MODEL", "cx/gpt-6-sol")
PROMPT_VERSION = 2  # 2: never correct deliberate misspellings (v1 «fixed» احتزاز → اهتزاز)
SPELLING = re.compile(r"املا|غلط\s*املایی|نادرستی\s*املایی")
MAX_PAGES = 6
FIELDS = (("body_md", "source_questions_pdf"), ("official_answer_md", "source_key_pdf"))

PROMPT = """You are proofreading the OCR text of an official Iranian high-school final exam ({which}) against the page images attached.
The text layer of this PDF is partly broken. Typical errors:
- stretched or doubled letters: «انننرژی» → «انرژی», «خاانواده» → «خانواده», «باشررند» → «باشند»
- a reversed lam-alef: «سواالت» → «سؤالات», «باال» → «بالا», «األفعال» → «الأفعال»
- a wrong letter or digit.

For EACH item below, find it on the pages by its label and return its text with ONLY those text-layer errors fixed, by reading the image.
Reproduce what is PRINTED on the page, letter for letter. Exam questions deliberately contain errors: a spelling question («املای … نادرست است», «غلط املایی») prints a misspelled word on purpose, and a true/false item prints a false statement. Never correct the exam's content; a word that is misspelled on the paper stays misspelled in your text.
Keep everything else exactly as it is: Markdown, LaTeX between $ signs (keep backslashes), <u>…</u> tags, line breaks, numbering, Persian or Latin digits, punctuation, and Arabic diacritics.
Do not translate, summarize, reword, reorder, add or drop anything. If an item is already correct, return it unchanged.

Items (JSON):
{items}

Reply with JSON only: {{"items": [{{"id": "<id>", "text": "<fixed text>"}}, ...]}}"""

DOUBLED = re.compile(r"([ء-يپچژکگ])\1")
LAMALEF = re.compile(r"ا[اأإآ]ل")
FA_WORD = re.compile(r"[؀-ۿ‌]{3,}")
SPACE = re.compile(r"\s+")


_PDFIUM = threading.Lock()  # pdfium is not thread-safe: parallel renders crash the process


def render(pdf_path: str) -> list:
    with _PDFIUM:
        return _render(pdf_path)


def _render(pdf_path: str) -> list:
    doc = pdfium.PdfDocument(pdf_path)
    out = []
    for i in range(min(len(doc), MAX_PAGES)):
        img = doc[i].render(scale=2).to_pil()
        buf = io.BytesIO()
        img.convert("L").save(buf, format="PNG", optimize=True)
        out.append(base64.b64encode(buf.getvalue()).decode("ascii"))
    return out


def ask(pages: list, which: str, items: list) -> dict:
    content = [{"type": "text", "text": PROMPT.format(which=which, items=json.dumps(items, ensure_ascii=False))}]
    content += [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b}"}} for b in pages]
    payload = {"model": MODEL, "messages": [{"role": "user", "content": content}],
               "max_tokens": 12000, "temperature": 0.0}
    last = None
    for _ in range(3):
        try:
            data = _parse(_latex_safe_json(_extract(post_chat(payload, timeout=300))))
            return {str(i.get("id")): str(i.get("text") or "") for i in data.get("items") or []}
        except Exception as e:  # noqa: BLE001 - retried, then reported per exam
            last = e
    raise RuntimeError(f"{type(last).__name__}: {last}")


def garble_count(text: str) -> int:
    n = len(LAMALEF.findall(text))
    for w in FA_WORD.findall(text):
        w = w.replace("‌", "")
        if "ّ" not in w and not w.startswith("نن") and any(m.group(1) not in "هلیو" for m in DOUBLED.finditer(w)):
            n += 1
    return n


_EQUIV = str.maketrans({"ي": "ی", "ى": "ی", "ئ": "ی", "ك": "ک", "ة": "ه", "ۀ": "ه", "ؤ": "و",
                        "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "٫": ".", "/": ".", "،": ",", "؛": ";",
                        **{chr(0x06F0 + i): str(i) for i in range(10)},
                        **{chr(0x0660 + i): str(i) for i in range(10)}})
_DROP = re.compile(r"[\s\u200c\u200f\u200e\u0640\u064B-\u065F\u0670]")


def _canon(text: str) -> str:
    """The text with everything a text-layer fix may legitimately change removed:
    spacing and ZWNJ, tatweel, harakat, Arabic/Persian letter forms, digits,
    and the order of a lam-alef."""
    # The broken text layer stores the lam-alef ligature reversed, anywhere in a
    # word («باال», «سواالت», «پالسما»), so «لا» and «ال» count as the same.
    return _DROP.sub("", text).translate(_EQUIV).replace("لا", "ال")


def unverified_changes(old: str, new: str) -> list:
    """The edits in old→new that are NOT provably a text-layer repair.

    Provable: anything _canon() ignores, plus deleting a stretched letter: a run
    of one repeated letter («نن» in «حننداقل»), or a letter next to its own twin
    («ا» in «خاانواده»). Every other edit, a letter swapped («رر» → «هر») or a
    single letter dropped, is a reading of the image no rule can check, so it
    waits for a person."""
    a, b = _canon(old), _canon(new)
    bad = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        gone = a[i1:i2]
        stretched = (op == "delete" and len(set(gone)) == 1 and
                     (len(gone) >= 2 or a[i1 - 1:i1] == gone[0] or a[i2:i2 + 1] == gone[0]))
        if not stretched:
            bad.append(f"{a[max(0, i1 - 3):i2 + 3]}→{b[max(0, j1 - 3):j2 + 3]}")
    return bad


def check(old: str, new: str) -> list:
    """Reasons to refuse a proposal; empty means it is safe to apply unattended.

    An edit is applied only when unverified_changes() proves it is a text-layer
    repair. The similarity and length figures are reported for the unproven
    ones, to help the person reviewing them: a provable repair can lose a third
    of a short heavily-stretched text («حننداقل انننرژی» → «حداقل انرژی»)."""
    why = []
    if not new.strip():
        why.append("empty")
    unproven = unverified_changes(old, new)
    if unproven:
        why.append("unverified: " + " ، ".join(unproven[:4]) + (" …" if len(unproven) > 4 else ""))
        a, b = SPACE.sub("", old), SPACE.sub("", new)
        ratio = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
        if ratio < 0.85:
            why.append(f"similarity {ratio:.2f}")
        if a and not 0.8 <= len(b) / len(a) <= 1.15:
            why.append(f"length {len(b) / len(a):.2f}")
    for token in ("$", "<u>", "</u>", "\\"):
        if old.count(token) != new.count(token):
            why.append(f"{token!r} {old.count(token)}→{new.count(token)}")
    if garble_count(new) > garble_count(old):
        why.append("more garble than before")
    if SPELLING.search(old):
        # The page prints a misspelling on purpose; a proofreader that «fixes» it
        # gives the answer away. Only a person can tell the two apart.
        why.append("spelling question: review by hand")
    return why


BATCH = 10  # items per call: a whole 46-question exam in one reply runs out of tokens


def run_exam(db_path: str, exam_id: str, qids) -> dict:
    # A list means "these questions, where garble is visible"; {"all": [...]} means
    # every listed question is proofread: in a PDF whose font maps ع→ب and ه→ر
    # («باار» for «عبارت») most broken words carry no mechanical signal at all.
    whole = isinstance(qids, dict)
    qids = qids["all"] if whole else qids
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    exam = db.execute("select * from final_exams where id=?", (exam_id,)).fetchone()
    marks = ",".join("?" * len(qids))
    rows = db.execute(f"select * from final_exam_questions where id in ({marks})", qids).fetchall()
    result = {"exam_id": exam_id, "title": f"{exam['title_fa']} {exam['session_label']}", "fields": {}, "errors": []}
    for field, src in FIELDS:
        items = [{"id": r["id"], "label": r["label"], "text": r[field]} for r in rows
                 if (r[field] or "").strip() and (whole or garble_count(r[field]))]
        if not items:
            continue
        # No key PDF means the answers were printed in the question paper itself.
        pdf = exam[src] or exam["source_questions_pdf"]
        if not pdf or not os.path.exists(pdf):
            result["errors"].append(f"{field}: missing pdf {pdf}")
            continue
        pages = render(pdf)
        fixed = {}
        for i in range(0, len(items), BATCH):
            try:
                fixed.update(ask(pages, "questions" if field == "body_md" else "official answer key",
                                 items[i:i + BATCH]))
            except Exception as e:  # noqa: BLE001
                result["errors"].append(f"{field} batch {i // BATCH}: {e}")
        for it in items:
            new = fixed.get(it["id"])
            if new is None:
                result["errors"].append(f"{field} {it['label']}: missing in reply")
                continue
            if new == it["text"]:
                continue
            result["fields"].setdefault(it["id"], {})[field] = {
                "label": it["label"], "old": it["text"], "new": new,
                "garble_before": garble_count(it["text"]), "garble_after": garble_count(new),
                "prompt_version": PROMPT_VERSION,
                "refused": check(it["text"], new)}
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--targets", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    targets = json.load(open(args.targets))
    done = json.load(open(args.out)) if os.path.exists(args.out) else {}
    todo = {k: v for k, v in targets.items() if k not in done}
    print(f"{len(targets)} exams, {len(todo)} to do, model={MODEL}", flush=True)
    lock = threading.Lock()
    with ThreadPoolExecutor(args.workers) as pool:
        futs = {pool.submit(run_exam, args.db, e, q): e for e, q in todo.items()}
        for i, f in enumerate(as_completed(futs), 1):
            r = f.result()
            with lock:
                done[futs[f]] = r
                tmp = args.out + ".tmp"
                json.dump(done, open(tmp, "w"), ensure_ascii=False, indent=1)
                os.replace(tmp, args.out)
            n = sum(len(v) for v in r["fields"].values())
            print(f"[{i}/{len(todo)}] {r['title']}: {n} fixes, {len(r['errors'])} errors", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
