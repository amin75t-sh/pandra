#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Complete held-back DRAFT final exams from a full re-read of the official PDF
page images: every printed row with its question, official answer and بارم,
including rows the ingest missed, in printed order.

Input (one entry per exam):

    {"<exam_id>": {"total": 20, "rows": [
        {"qid": "<existing question id, or null for a row the draft lacked>",
         "label": "3", "max_score": 1.5, "body_md": "…", "official_answer_md": "…",
         "figures": ["q3-1.png"]}, …],
      "extra_qids": [{"qid": "…", "reason": "…"}]}}

Per exam, refused unless: it is still a draft, the rows' بارم add up to its
total_score, every row has an official answer, and every draft question is
either a row or listed in extra_qids. Then existing questions are rewritten,
missing rows inserted, positions set to printed order, extra questions deleted
(a draft has no attempts; publishing checks hidden questions too), every
question marked reviewed, and new figure files copied
from --figures-src/<exam_id[:8]>/ into the figures folder. --publish then
publishes it through the normal publish checks.

    python -m backend.scripts.complete_final_exam_drafts out.json --figures-src figs        # dry run
    python -m backend.scripts.complete_final_exam_drafts out.json --figures-src figs --apply --publish
"""
import argparse
import json
import os
import shutil
import sys


def figure_list(value) -> list:
    """`figures` as a list of file names. A re-read may hold it as the JSON text
    the DB column dumps to ('["q3-1.png"]'); list() of that string would store
    one entry per character."""
    if isinstance(value, str):
        value = json.loads(value or "[]")
    return [str(f) for f in (value or [])]


def check(exam_total: float, status: str, draft_qids: set, entry: dict, figures_src: str,
          short_id: str) -> list:
    """Reasons this exam must not be completed; empty means go."""
    errs = []
    rows = entry.get("rows") or []
    if status != "draft":
        errs.append(f"status is {status}, not draft")
    total = sum(float(r["max_score"]) for r in rows)
    if abs(total - float(exam_total)) > 1e-6:
        errs.append(f"rows add up to {total:g}, exam total is {exam_total:g}")
    empty = [r["label"] for r in rows if not (r.get("official_answer_md") or "").strip()]
    if empty:
        errs.append("no official answer: " + ", ".join(empty))
    seen = [r["qid"] for r in rows if r.get("qid")] + [x["qid"] for x in entry.get("extra_qids") or []]
    if len(seen) != len(set(seen)):
        errs.append("a question is listed twice")
    if set(seen) - draft_qids:
        errs.append("unknown question ids: " + ", ".join(sorted(set(seen) - draft_qids)))
    if draft_qids - set(seen):
        errs.append("draft questions not accounted for: " + ", ".join(sorted(draft_qids - set(seen))))
    for r in rows:
        if r.get("qid"):
            continue
        for f in figure_list(r.get("figures")):
            if not os.path.exists(os.path.join(figures_src or "", short_id, f)):
                errs.append(f"figure missing for new row {r['label']}: {f}")
    return errs


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Complete held-back draft final exams from a PDF re-read.")
    p.add_argument("rows", help="the re-read file (see the module docstring)")
    p.add_argument("--figures-src", default="", help="folder holding <exam_id[:8]>/<figure>.png for new rows")
    p.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    p.add_argument("--publish", action="store_true", help="publish each completed exam (with --apply)")
    a = p.parse_args(argv)

    from backend.app.database import SessionLocal, init_db
    from backend.app.models.final_exam import FinalExam, FinalExamQuestion
    from backend.app.services.final_exam_publish import PublishError, publish_exam
    from backend.app.services.final_exam_service import figures_dir

    data = json.load(open(a.rows, encoding="utf-8"))
    init_db()
    db = SessionLocal()
    done = refused = 0
    try:
        for eid, entry in data.items():
            exam = db.get(FinalExam, eid)
            if exam is None:
                print(f"✗ {eid[:8]}: no such exam")
                refused += 1
                continue
            name = f"{exam.title_fa} · {exam.session_label} ({eid[:8]})"
            existing = {q.id: q for q in exam.questions}
            errs = check(exam.total_score, exam.status, set(existing), entry, a.figures_src, eid[:8])
            if errs:
                print(f"✗ {name}: " + "; ".join(errs))
                refused += 1
                continue
            rows = entry["rows"]
            new = [r for r in rows if not r.get("qid")]
            extra = [x["qid"] for x in entry.get("extra_qids") or []]
            print(f"✓ {name}: {len(rows) - len(new)} rewritten, {len(new)} added, {len(extra)} deleted")
            if not a.apply:
                done += 1
                continue
            # positions are not unique, but move everything out of the way first anyway
            for q in exam.questions:
                q.position += 1000
            for pos, r in enumerate(rows, start=1):
                q = existing[r["qid"]] if r.get("qid") else FinalExamQuestion(exam_id=eid, textbook_refs=[])
                q.position, q.label = pos, str(r["label"])
                q.body_md, q.official_answer_md = r["body_md"], r["official_answer_md"]
                q.max_score = float(r["max_score"])
                q.figures = figure_list(r.get("figures"))
                q.review_status = "approved"
                if not r.get("qid"):
                    db.add(q)
            for qid in extra:
                exam.questions.remove(existing[qid])
            dest = os.path.join(figures_dir(), eid)
            for r in new:
                for f in figure_list(r.get("figures")):
                    os.makedirs(dest, exist_ok=True)
                    shutil.copyfile(os.path.join(a.figures_src, eid[:8], f), os.path.join(dest, f))
            db.commit()
            if a.publish:
                db.refresh(exam)
                try:
                    publish_exam(db, exam)
                    print("   published")
                except PublishError as e:
                    print(f"   NOT published: {e}")
            done += 1
        print(f"\n{done} ok · {refused} refused" + ("" if a.apply else " — dry run, nothing written"))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
