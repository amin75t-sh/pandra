#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fill in textbook refs and explanations on DRAFT final exams that came out of
ingest without them: the textbook was not in the corpus yet, the exam's subject
code did not match the corpus, or the chat gateway was down.

Only empty fields are written — a staff edit is never overwritten. Drafts by
default; --published takes published exams instead (filling an empty chapter,
ref or explanation changes no text a learner already saw).

    python -m backend.scripts.enrich_final_exam --all-drafts --dry-run
    python -m backend.scripts.enrich_final_exam --exam-id <uuid> [--exam-id ...]
    python -m backend.scripts.enrich_final_exam --published --grade 10 --dry-run
"""
import argparse
import sys
from types import SimpleNamespace


def _pages(q) -> list:
    return [r["page"] for r in (q.textbook_refs or []) if isinstance(r.get("page"), int)]


def _chapter_of_refs(refs) -> "int | None":
    chapters = [r["chapter"] for r in (refs or []) if isinstance(r.get("chapter"), int)]
    return max(set(chapters), key=chapters.count) if chapters else None


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Backfill refs and explanations on draft final exams.")
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument("--exam-id", action="append", help="draft exam id (repeatable)")
    which.add_argument("--all-drafts", action="store_true")
    which.add_argument("--published", action="store_true", help="published exams instead of drafts")
    p.add_argument("--grade", type=int, help="only this grade")
    p.add_argument("--subject", action="append", help="only this subject code (repeatable)")
    p.add_argument("--dry-run", action="store_true", help="count what would be filled, call nothing")
    a = p.parse_args(argv)

    from ai.index.vector_store import get_store
    from ai.ingest.final_exam_explain import write_explanation
    from ai.ingest.final_exam_refs import NO_EXPLANATION_SUBJECTS, _page_vote, book_for, collection_for, enrich
    from backend.app.database import SessionLocal, init_db
    from backend.app.models.final_exam import FinalExam

    init_db()
    db = SessionLocal()
    try:
        status = "published" if a.published else "draft"
        q = db.query(FinalExam).filter(FinalExam.status == status)
        if a.exam_id:
            q = q.filter(FinalExam.id.in_(a.exam_id))
        if a.grade:
            q = q.filter(FinalExam.grade == a.grade)
        if a.subject:
            q = q.filter(FinalExam.subject.in_(a.subject))
        exams = q.order_by(FinalExam.session_label, FinalExam.subject).all()
        total_refs = total_expl = 0
        for exam in exams:
            book = book_for(exam.subject, exam.grade)
            wants_expl = exam.subject not in NO_EXPLANATION_SUBJECTS
            # A question with refs but no chapter takes its refs' chapter, or else
            # the chapter its cited pages fall in by the book's فهرست: no call needed.
            from_refs = [(qq, _chapter_of_refs(qq.textbook_refs) or _page_vote(book, _pages(qq)))
                         for qq in exam.questions if qq.chapter is None]
            from_refs = [(qq, ch) for qq, ch in from_refs if ch is not None]
            if from_refs:
                print(f"{'~' if a.dry_run else '✓'} {exam.title_fa} · {exam.session_label}: "
                      f"chapter from refs on {len(from_refs)} question(s)")
                if not a.dry_run:
                    for qq, ch in from_refs:
                        qq.chapter = ch
                    db.commit()
            todo = [qq for qq in exam.questions
                    if not qq.textbook_refs or (wants_expl and not qq.explanation_md)]
            label = f"{exam.title_fa} · {exam.session_label} ({exam.id[:8]})"
            if not todo:
                continue
            if book is None:
                print(f"- {label}: no textbook for {exam.subject}, grade {exam.grade}; skipped")
                continue
            if a.dry_run:
                print(f"~ {label}: {len(todo)} question(s) to fill")
                continue
            collection = collection_for(exam.subject)
            store = get_store(collection) if collection else None
            refs = expl = 0
            for qq in todo:
                pages = [r["page"] for r in (qq.textbook_refs or []) if isinstance(r.get("page"), int)]
                src = SimpleNamespace(label=qq.label, body_md=qq.body_md,
                                      answer_md=qq.official_answer_md, book_pages=pages)
                en = enrich(src, subject=exam.subject, grade=exam.grade, store=store,
                            explain=write_explanation, book=book)
                if not qq.textbook_refs and en.textbook_refs:
                    qq.textbook_refs, refs = en.textbook_refs, refs + 1
                if qq.chapter is None and en.chapter is not None:
                    qq.chapter = en.chapter
                if wants_expl and not qq.explanation_md and en.explanation_md:
                    qq.explanation_md, expl = en.explanation_md, expl + 1
                for w in en.warnings:
                    print(f"  ! {w}")
            db.commit()
            total_refs += refs
            total_expl += expl
            print(f"✓ {label}: +{refs} refs, +{expl} explanations ({len(todo)} tried)")
        print(f"done: +{total_refs} refs, +{total_expl} explanations across {len(exams)} {status} exam(s)")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
