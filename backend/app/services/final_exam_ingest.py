#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Persist one ingested exam as a DRAFT (spec «Pipeline استخراج», step 6).

At most one non-archived exam per (subject, grade, session_label, tracks):
re-ingesting replaces a draft outright, and refuses to touch a published one
unless forced — then the published one is archived, never deleted, because
learners' attempts point at it."""
import os
import shutil
from dataclasses import dataclass
from typing import Callable, Optional

from sqlalchemy.orm import Session

from ai.ingest.final_exam_pages import crop_figure
from ai.ingest.final_exam_refs import Enrichment
from backend.app.models.final_exam import FinalExam, FinalExamQuestion
from backend.app.services.final_exam_service import figures_dir


@dataclass
class ExamMeta:
    subject: str
    title_fa: str
    grade: int
    tracks: list
    session_label: str
    year: int
    duration_minutes: int = 120
    total_score: float = 20.0
    source_questions_pdf: str = ""
    source_key_pdf: str = ""


class IngestRefused(RuntimeError):
    pass


def _same_exams(db: Session, meta: ExamMeta) -> list[FinalExam]:
    return [e for e in db.query(FinalExam).filter(
                FinalExam.subject == meta.subject, FinalExam.grade == meta.grade,
                FinalExam.session_label == meta.session_label,
                FinalExam.status != "archived").all()
            if sorted(e.tracks or []) == sorted(meta.tracks)]


def refusal_message(old: FinalExam) -> str:
    return (f"این امتحان منتشر شده است ({old.id}). برای جایگزینی "
            f"--force بده؛ نسخهٔ قبلی بایگانی می‌شود.")


def published_twin(db: Session, meta: ExamMeta) -> Optional[FinalExam]:
    """The published exam save_draft would refuse to replace without --force."""
    return next((e for e in _same_exams(db, meta) if e.status == "published"), None)


def save_draft(db: Session, meta: ExamMeta, extraction, enrichments: dict, pages: list, *,
               force: bool = False, crop: Callable = crop_figure) -> FinalExam:
    same = _same_exams(db, meta)
    for old in same:
        if old.status == "published":
            if not force:
                raise IngestRefused(refusal_message(old))
            old.status = "archived"
        else:
            shutil.rmtree(os.path.join(figures_dir(), old.id), ignore_errors=True)
            db.delete(old)
    db.flush()

    exam = FinalExam(subject=meta.subject, title_fa=meta.title_fa, grade=meta.grade,
                     tracks=list(meta.tracks), session_label=meta.session_label, year=meta.year,
                     duration_minutes=meta.duration_minutes, total_score=meta.total_score,
                     status="draft", source_questions_pdf=meta.source_questions_pdf,
                     source_key_pdf=meta.source_key_pdf)
    db.add(exam)
    db.flush()                      # exam.id names the figures folder
    by_key = {(p.source, p.index): p for p in pages}
    warnings = list(extraction.warnings)
    for m in extraction.questions:
        en = enrichments.get(m.position) or Enrichment(None, [], None, [])
        warnings += en.warnings
        names = []
        for n, fig in enumerate(m.figures, start=1):
            name = f"q{m.position}-{n}.png"
            try:
                crop(by_key.get((fig.source, fig.page_index)), fig.bbox,
                     os.path.join(figures_dir(), exam.id, name))
                names.append(name)
            except (TypeError, ValueError, AttributeError, OSError) as exc:
                warnings.append(f"سؤال {m.label}: شکل {n} بریده نشد ({exc}).")
        exam.questions.append(FinalExamQuestion(
            position=m.position, label=m.label, body_md=m.body_md, figures=names,
            max_score=m.max_score, official_answer_md=m.answer_md,
            explanation_md=en.explanation_md, textbook_refs=en.textbook_refs,
            chapter=en.chapter, review_status="draft"))
    exam.ingest_warnings = warnings
    db.commit()
    return exam
