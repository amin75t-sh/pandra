#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Apply the proofread question texts from ai/cli/reocr_final_exam_questions.py.

That tool re-reads garbled questions from their official PDF pages and writes
a proposals file. This script writes those proposals to the DB. Dry run by
default: it prints every change and writes nothing until --apply.

A proposal is applied only when:
  - it passes the re-read tool's checks, run again here: every edit is a
    provable text-layer repair (stretched letters, reversed lam-alef, spacing,
    letter forms), never a word swap, and never in a spelling question; and
  - the question's text in the DB is still exactly the `old` text. Anything
    edited since the scan (by staff, or by fix_final_exam_data) is skipped,
    never overwritten.

Back up the database first, and run this BEFORE fix_final_exam_data, because
that script edits question bodies too:

    cp output/roadmaps.db output/roadmaps.db.bak-$(date +%F)-text-fixes
    python -m backend.scripts.apply_final_exam_text_fixes proposals.json           # dry run
    python -m backend.scripts.apply_final_exam_text_fixes proposals.json --apply
"""
import argparse
import json
import sys

from ai.cli.reocr_final_exam_questions import check

FIELDS = ("body_md", "official_answer_md")


def plan(proposals: dict, current: dict) -> list:
    """(question_id, field, label, old, new, verdict) for every proposal.
    `current` maps question_id -> {field: text now in the DB}. verdict is
    "apply", "refused: …", "changed since the scan" or "question gone"."""
    out = []
    for exam in proposals.values():
        for qid, fields in (exam.get("fields") or {}).items():
            for field, p in fields.items():
                if field not in FIELDS:
                    continue
                # Re-checked here, not trusted from the file: the rules only ever
                # get stricter (prompt v1 «corrected» a deliberate misspelling,
                # احتزاز → اهتزاز, and its file predates the checks that catch it).
                refused = check(p["old"], p["new"])
                if refused:
                    verdict = "refused: " + ", ".join(refused)
                elif qid not in current:
                    verdict = "question gone"
                elif current[qid].get(field) != p["old"]:
                    verdict = "changed since the scan"
                else:
                    verdict = "apply"
                out.append((qid, field, p.get("label", ""), p["old"], p["new"], verdict))
    return out


def _short(s: str, n: int = 160) -> str:
    s = s.replace("\n", " ⏎ ")
    return s if len(s) <= n else s[:n] + "…"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Apply proofread final exam question texts.")
    p.add_argument("proposals", help="proposals.json from ai/cli/reocr_final_exam_questions.py")
    p.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    a = p.parse_args(argv)

    from backend.app.database import SessionLocal, init_db
    from backend.app.models.final_exam import FinalExamQuestion

    proposals = json.load(open(a.proposals, encoding="utf-8"))
    init_db()
    db = SessionLocal()
    try:
        ids = [qid for e in proposals.values() for qid in (e.get("fields") or {})]
        rows = {q.id: q for q in db.query(FinalExamQuestion).filter(FinalExamQuestion.id.in_(ids)).all()}
        current = {qid: {f: getattr(q, f) for f in FIELDS} for qid, q in rows.items()}
        changes = plan(proposals, current)
        titles = {qid: e.get("title", "") for e in proposals.values() for qid in (e.get("fields") or {})}
        counts = {}
        for qid, field, label, old, new, verdict in changes:
            key = verdict.split(":")[0]
            counts[key] = counts.get(key, 0) + 1
            print(f"# {titles[qid]} q{label} {field} [{verdict}]")
            print(f"   - {_short(old)}\n   + {_short(new)}")
            if verdict == "apply" and a.apply:
                setattr(rows[qid], field, new)
        print("\n" + " · ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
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
