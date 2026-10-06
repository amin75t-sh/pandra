#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ingest ONE official final exam as a draft for staff review.

Lives under backend/ (not ai/cli/) because it writes the backend DB; ai/ must
not import backend/. Sources and their URLs: ai/books/final_exams/manifest.json.

    python -m backend.scripts.ingest_final_exam \
      --questions ai/books/final_exams/12/1403-khordad/chemistry-question.pdf \
      --key ai/books/final_exams/12/1403-khordad/chemistry-key.pdf \
      --subject chemistry --title "شیمی ۳" --tracks riazi,tajrobi \
      --session "خرداد ۱۴۰۳" --year 1403 --duration 120

    # 1401–1402 papers: one PDF holds questions and guide
    python -m backend.scripts.ingest_final_exam --combined .../chemistry-both.pdf ...
"""
import argparse
import json
import sys
from dataclasses import asdict

from backend.app.models.final_exam import TRACKS


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Ingest one final exam as a DRAFT.")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--questions", help="question PDF (needs --key)")
    src.add_argument("--combined", help="one PDF with questions and the correction guide")
    p.add_argument("--key", help="correction-guide PDF")
    p.add_argument("--subject", required=True, help="subject_en, e.g. chemistry")
    p.add_argument("--title", required=True, help="Persian title, e.g. «شیمی ۳»")
    p.add_argument("--grade", type=int, default=12)
    p.add_argument("--tracks", required=True, help="comma-separated: " + ",".join(TRACKS))
    p.add_argument("--session", required=True, help="e.g. «خرداد ۱۴۰۳»")
    p.add_argument("--year", type=int, required=True)
    p.add_argument("--duration", type=int, default=120)
    p.add_argument("--total-score", type=float, default=20.0)
    p.add_argument("--force", action="store_true", help="archive a published copy and replace it")
    p.add_argument("--dry-run", action="store_true", help="print the extraction, write nothing")
    a = p.parse_args(argv)
    if a.questions and not a.key:
        p.error("--questions needs --key")
    if a.combined and a.key:
        p.error("--key cannot be used with --combined")
    tracks = [t.strip() for t in a.tracks.split(",") if t.strip()]
    unknown = [t for t in tracks if t not in TRACKS]
    if not tracks or unknown:
        p.error(f"unknown track(s): {unknown or tracks}; allowed: {', '.join(TRACKS)}")

    # Heavy imports after argument checks so --help and bad args stay instant.
    from ai.config.prompts import get_prompt
    from ai.index.vector_store import get_store
    from ai.ingest.final_exam_explain import write_explanation
    from ai.ingest.final_exam_extract import extract_exam
    from ai.ingest.final_exam_pages import render_pdf
    from ai.ingest.final_exam_refs import collection_for, enrich
    from ai.rag.vision import read_page_json
    from backend.app.database import SessionLocal, init_db
    from backend.app.services.final_exam_ingest import (ExamMeta, IngestRefused, published_twin,
                                                         refusal_message, save_draft)

    meta = ExamMeta(subject=a.subject, title_fa=a.title, grade=a.grade, tracks=tracks,
                    session_label=a.session, year=a.year, duration_minutes=a.duration,
                    total_score=a.total_score,
                    source_questions_pdf=a.combined or a.questions, source_key_pdf=a.key or "")
    if not (a.force or a.dry_run):          # refuse BEFORE spending on render + vision + LLM
        init_db()
        check = SessionLocal()
        try:
            twin = published_twin(check, meta)
            twin_message = refusal_message(twin) if twin is not None else None
        finally:
            check.close()
        if twin_message:
            print(twin_message, file=sys.stderr)
            return 2

    pages = (render_pdf(a.combined, "combined") if a.combined
             else render_pdf(a.questions, "questions") + render_pdf(a.key, "key"))
    prompt = get_prompt("final_exam.page")
    print(f"reading {len(pages)} page(s) with vision…", file=sys.stderr)
    extraction = extract_exam(pages, lambda page: read_page_json(page.png(), prompt, text_layer=page.text_layer),
                              a.total_score)
    collection = collection_for(a.subject)
    store = get_store(collection) if collection else None
    enrichments = {m.position: enrich(m, subject=a.subject, grade=a.grade, store=store,
                                      explain=write_explanation)
                   for m in extraction.questions}
    if a.dry_run:
        print(json.dumps({"questions": [asdict(m) for m in extraction.questions],
                          "enrichments": {k: asdict(v) for k, v in enrichments.items()},
                          "warnings": extraction.warnings}, ensure_ascii=False, indent=1))
        return 0

    init_db()
    db = SessionLocal()
    try:
        exam = save_draft(db, meta, extraction, enrichments, pages, force=a.force)
        # Read ORM attributes before close(): they expire on commit and a
        # detached instance cannot reload them.
        print(f"draft exam {exam.id}: {len(exam.questions)} question(s)")
        for w in exam.ingest_warnings:
            print(f"  ! {w}")
    except IngestRefused as exc:
        print(str(exc), file=sys.stderr)
        return 2
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
