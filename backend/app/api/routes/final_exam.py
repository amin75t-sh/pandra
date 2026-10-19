#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI routes for the final exam bank (spec:
docs/superpowers/specs/2026-10-06-final-exam-bank-design.md).

Every rule lives in FinalExamService; these handlers only translate HTTP.
Paywall: starting a PAID exam for the first time is the one charged call
(the service checks before and consumes after) — see billing_gate.py."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ai.config.grades import normalize_grade
from backend.app.api.routes.auth import get_current_user
from backend.app.config import settings
from backend.app.database import get_db
from backend.app.errors import not_found
from backend.app.schemas.final_exam import (
    AnswerOut, AttemptOut, CatalogOut, ChapterAttemptRequest, FreePickOut, ReportOut, ReportRequest,
    ScoresRequest)
from backend.app.services.final_exam_service import FinalExamService


def require_final_exam_enabled() -> None:
    """Same kill-switch shape as daily-challenge: off reads as not-built."""
    if not settings.FINAL_EXAM_ENABLED:
        raise not_found("FINAL_EXAM_DISABLED", "This feature is not enabled.")


def _learner_grade(user) -> Optional[int]:
    grade = normalize_grade(getattr(user, "grade", None))
    return int(grade) if grade else None


router = APIRouter(
    prefix="/api/final-exams", tags=["final-exams"],
    dependencies=[Depends(get_current_user), Depends(require_final_exam_enabled)])


@router.get("/catalog", response_model=CatalogOut)
def get_catalog(track: Optional[Literal["riazi", "tajrobi", "ensani"]] = None,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    return FinalExamService(db).catalog(user.id, track, _learner_grade(user))


@router.post("/chapter-attempts", response_model=AttemptOut)
def start_chapter_attempt(req: ChapterAttemptRequest, db: Session = Depends(get_db),
                          user=Depends(get_current_user)):
    return FinalExamService(db).start_chapter(user.id, req.subject, req.chapter,
                                              _learner_grade(user))


@router.post("/{exam_id}/free-pick", response_model=FreePickOut)
def pick_free_exam(exam_id: str, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return FinalExamService(db).pick_free(user.id, exam_id)


@router.post("/{exam_id}/attempts", response_model=AttemptOut)
def start_exam_attempt(exam_id: str, db: Session = Depends(get_db),
                       user=Depends(get_current_user)):
    return FinalExamService(db).start_exam(user.id, exam_id)


@router.get("/attempts/{attempt_id}", response_model=AttemptOut)
def get_attempt(attempt_id: str, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    return FinalExamService(db).get(user.id, attempt_id)


@router.post("/attempts/{attempt_id}/finish", response_model=AttemptOut)
def finish_attempt(attempt_id: str, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return FinalExamService(db).finish(user.id, attempt_id)


@router.post("/attempts/{attempt_id}/questions/{question_id}/reveal", response_model=AnswerOut)
def reveal_answer(attempt_id: str, question_id: str, db: Session = Depends(get_db),
                  user=Depends(get_current_user)):
    return FinalExamService(db).reveal(user.id, attempt_id, question_id)


@router.put("/attempts/{attempt_id}/scores", response_model=AttemptOut)
def set_scores(attempt_id: str, req: ScoresRequest, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    return FinalExamService(db).set_scores(user.id, attempt_id, req.scores)


@router.get("/figures/{exam_id}/{name}")
def get_figure(exam_id: str, name: str, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    return FileResponse(FinalExamService(db).figure_path(user.id, exam_id, name),
                        media_type="image/png")


@router.post("/attempts/{attempt_id}/questions/{question_id}/report", response_model=ReportOut)
def report_question(attempt_id: str, question_id: str, req: ReportRequest,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    return FinalExamService(db).report(user.id, attempt_id, question_id, req.reason, req.note or "")
