#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Apply hand-verified final exam corrections: question text and official
answer re-read from the official PDF page images (not from the broken text
layer), one question at a time.

Unlike apply_final_exam_text_fixes, no rule re-checks the new text: it was read
off the printed page, so a swapped word («رر» → «هر») is exactly what it fixes.
The only guard is the old text: a field is written only while the DB still
holds exactly the text the correction was made against, so a staff edit made
since is never overwritten.

    {"<question_id>": {"exam": "…", "label": "…",
                       "fields": {"body_md": {"old": "…", "new": "…"},
                                  "official_answer_md": {"old": "…", "new": "…"}}}}

--unhide also clears hidden_at on a question once all its fields are in place
(it was hidden only because its text was broken).

    cp output/roadmaps.db output/roadmaps.db.bak-$(date +%F)-corrections
    python -m backend.scripts.apply_final_exam_corrections corrections.json            # dry run
    python -m backend.scripts.apply_final_exam_corrections corrections.json --apply --unhide
"""
import argparse
import json
import sys

FIELDS = ("body_md", "official_answer_md")


def plan(corrections: dict, current: dict) -> list:
    """(question_id, field, verdict) per field; verdict is "apply", "done"
    (already the new text), "changed since" or "question gone".
    `current` maps question_id -> {field: text now in the DB}."""
    out = []
    for qid, c in corrections.items():
        for field, p in (c.get("fields") or {}).items():
            if field not in FIELDS:
                continue
            now = current.get(qid)
            if now is None:
                verdict = "question gone"
            elif now[field] == p["new"]:
                verdict = "done"
            elif now[field] == p["old"]:
                verdict = "apply"
            else:
                verdict = "changed since"
            out.append((qid, field, verdict))
    return out


def unhideable(corrections: dict, changes: list) -> set:
    """Questions whose every corrected field is applied or already in place."""
    bad = {qid for qid, _, v in changes if v not in ("apply", "done")}
    return {qid for qid in corrections if qid not in bad}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Apply hand-verified final exam corrections.")
    p.add_argument("corrections", help="corrections.json")
    p.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    p.add_argument("--unhide", action="store_true", help="clear hidden_at on fully corrected questions")
    a = p.parse_args(argv)

    from backend.app.database import SessionLocal, init_db
    from backend.app.models.final_exam import FinalExamQuestion

    corrections = json.load(open(a.corrections, encoding="utf-8"))
    init_db()
    db = SessionLocal()
    try:
        rows = {q.id: q for q in db.query(FinalExamQuestion).filter(FinalExamQuestion.id.in_(list(corrections))).all()}
        current = {qid: {f: getattr(q, f) for f in FIELDS} for qid, q in rows.items()}
        changes = plan(corrections, current)
        counts: dict = {}
        for qid, field, verdict in changes:
            counts[verdict] = counts.get(verdict, 0) + 1
            c = corrections[qid]
            if verdict != "done":
                print(f"{c.get('exam', '')} q{c.get('label', '')} {field}: {verdict}")
            if verdict == "apply" and a.apply:
                setattr(rows[qid], field, c["fields"][field]["new"])
        unhide = [rows[q] for q in unhideable(corrections, changes) if q in rows and rows[q].hidden_at is not None]
        if a.unhide:
            for q in unhide:
                print(f"unhide: {corrections[q.id].get('exam', '')} q{q.label}")
                if a.apply:
                    q.hidden_at = None
        print("\n" + " · ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
              + (f" · unhide: {len(unhide)}" if a.unhide else ""))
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
