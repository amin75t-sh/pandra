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
    AnswerOut, AttemptOut, CatalogOut, ChapterAttemptRequest, ExamChatOut, FlagsRequest,
    FreePickOut, GradesRequest, MyAttemptsOut, ReportOut, ReportRequest, ScoresRequest)
from backend.app.services.final_exam_service import FinalExamService
from backend.app.services.primary.access import primary_grade_of


def require_high_school_learner(user=Depends(get_current_user)) -> None:
    """Primary learners must not reach the high-school final-exam bank."""
    if primary_grade_of(user) is not None:
        raise not_found("PRIMARY_NOT_SUPPORTED",
                        "این بخش برای پایه‌های دبستان در دسترس نیست.")


def require_final_exam_enabled() -> None:
    """Same kill-switch shape as daily-challenge: off reads as not-built."""
    if not settings.FINAL_EXAM_ENABLED:
        raise not_found("FINAL_EXAM_DISABLED", "This feature is not enabled.")


def _learner_grade(user) -> Optional[int]:
    grade = normalize_grade(getattr(user, "grade", None))
    return int(grade) if grade else None


router = APIRouter(
    prefix="/api/final-exams", tags=["final-exams"],
    dependencies=[Depends(get_current_user), Depends(require_final_exam_enabled),
                  Depends(require_high_school_learner)])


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


@router.get("/attempts", response_model=MyAttemptsOut)
def list_my_attempts(db: Session = Depends(get_db), user=Depends(get_current_user)):
    """«امتحان‌هایی که دادی»: the latest attempt of each exam, newest first."""
    return FinalExamService(db).my_attempts(user.id)


@router.get("/attempts/{attempt_id}", response_model=AttemptOut)
def get_attempt(attempt_id: str, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    return FinalExamService(db).get(user.id, attempt_id)


@router.post("/attempts/{attempt_id}/finish", response_model=AttemptOut)
def finish_attempt(attempt_id: str, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return FinalExamService(db).finish(user.id, attempt_id)


@router.post("/attempts/{attempt_id}/pause", response_model=AttemptOut)
def pause_attempt(attempt_id: str, db: Session = Depends(get_db),
                  user=Depends(get_current_user)):
    return FinalExamService(db).pause(user.id, attempt_id)


@router.post("/attempts/{attempt_id}/resume", response_model=AttemptOut)
def resume_attempt(attempt_id: str, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return FinalExamService(db).resume(user.id, attempt_id)


@router.put("/attempts/{attempt_id}/flags", response_model=AttemptOut)
def set_flags(attempt_id: str, req: FlagsRequest, db: Session = Depends(get_db),
              user=Depends(get_current_user)):
    return FinalExamService(db).set_flags(user.id, attempt_id, req.questionIds)


@router.put("/attempts/{attempt_id}/grades", response_model=AttemptOut)
def set_grades(attempt_id: str, req: GradesRequest, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    return FinalExamService(db).set_grades(user.id, attempt_id, req.grades)


@router.post("/attempts/{attempt_id}/questions/{question_id}/reviewed", response_model=AttemptOut)
def mark_reviewed(attempt_id: str, question_id: str, db: Session = Depends(get_db),
                  user=Depends(get_current_user)):
    return FinalExamService(db).mark_reviewed(user.id, attempt_id, question_id)


@router.post("/attempts/{attempt_id}/questions/{question_id}/chat", response_model=ExamChatOut)
def open_question_chat(attempt_id: str, question_id: str, db: Session = Depends(get_db),
                       user=Depends(get_current_user)):
    """The tutor chat for one question; messages go through /api/app/tutor (charged there)."""
    return FinalExamService(db).chat_session(user.id, attempt_id, question_id)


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
