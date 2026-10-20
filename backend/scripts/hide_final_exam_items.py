#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Temporarily take broken final exam content out of the learners' view.

Input is a JSON file: {"exams": ["<exam_id>", ...], "questions": ["<question_id>", ...]}.
- An exam goes back from published to draft: it leaves the catalog, keeps its
  questions, attempts and free picks, and comes back with a normal publish.
  (Not archived: archived means superseded, and it voids learners' free picks.)
- A question gets hidden_at, which every learner-facing query already filters.

Dry run by default; --apply writes. --undo reverses the same file: exams back to
published, hidden_at cleared — only on rows this script would have touched.

    python -m backend.scripts.hide_final_exam_items hide.json            # dry run
    python -m backend.scripts.hide_final_exam_items hide.json --apply
    python -m backend.scripts.hide_final_exam_items hide.json --undo --apply
"""
import argparse
import json
import sys
from datetime import datetime, timezone


def plan(spec: dict, exams: dict, questions: dict, undo: bool = False) -> list:
    """(kind, id, title, change) for every row that would change. `exams` maps
    id -> object with .status/.title_fa; `questions` id -> .hidden_at/.label."""
    out = []
    for eid in spec.get("exams", []):
        e = exams.get(eid)
        if e is None:
            out.append(("exam", eid, "?", "missing"))
        elif not undo and e.status == "published":
            out.append(("exam", eid, f"{e.title_fa} {e.session_label}", "published → draft"))
        elif undo and e.status == "draft":
            out.append(("exam", eid, f"{e.title_fa} {e.session_label}", "draft → published"))
    for qid in spec.get("questions", []):
        q = questions.get(qid)
        if q is None:
            out.append(("question", qid, "?", "missing"))
        elif not undo and q.hidden_at is None:
            out.append(("question", qid, f"q{q.label}", "hide"))
        elif undo and q.hidden_at is not None:
            out.append(("question", qid, f"q{q.label}", "unhide"))
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Hide broken final exams/questions (reversible).")
    p.add_argument("spec")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--undo", action="store_true")
    a = p.parse_args(argv)

    from backend.app.database import SessionLocal, init_db
    from backend.app.models.final_exam import FinalExam, FinalExamQuestion

    spec = json.load(open(a.spec, encoding="utf-8"))
    init_db()
    db = SessionLocal()
    try:
        exams = {e.id: e for e in db.query(FinalExam).filter(FinalExam.id.in_(spec.get("exams", []))).all()}
        qs = {q.id: q for q in db.query(FinalExamQuestion)
              .filter(FinalExamQuestion.id.in_(spec.get("questions", []))).all()}
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        changes = plan(spec, exams, qs, undo=a.undo)
        for kind, rid, title, change in changes:
            print(f"{kind:8} {rid[:8]} {title}: {change}")
            if not a.apply or change == "missing":
                continue
            if kind == "exam":
                exams[rid].status = "published" if a.undo else "draft"
            else:
                qs[rid].hidden_at = None if a.undo else now
        print(f"\n{len(changes)} changes")
        if a.apply:
            db.commit()
            print("applied.")
        else:
            print("dry run — nothing written. Re-run with --apply.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
