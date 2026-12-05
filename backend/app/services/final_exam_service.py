#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Final exam bank (spec: docs/superpowers/specs/2026-10-06-final-exam-bank-design.md).

The access rule, in one place:
  * an exam an admin marked free (`is_free`) is open to everyone;
  * a learner whose plan lacks `final_exam.open` may open exactly ONE exam per
    subject for free — the one they pick (`pick_free`); the pick is permanent;
  * a learner whose plan grants `final_exam.open` opens any exam; the quota is
    charged ONCE — the first time they open that exam; reopening is free;
  * chapter practice is for entitled learners only and never charges.

An attempt is a snapshot. Whatever questions it was started with stay
readable, revealable and scorable even if the exam is later archived, made
paid, or the learner's subscription lapses — they already had it.

A finished exam attempt has every official answer open: the learner wrote on
paper, «پایان امتحان» is the moment they compare. Chapter drills reveal one
question at a time. The exam clock stops while the attempt is paused.
"""
import math
import os
import random
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

import ai.config as CFG
from ai.config.paths import OUTPUT_DIR
from backend.app.config import settings
from backend.app.errors import APIError, conflict, not_found
from backend.app.models.account import FocusSession
from backend.app.models.final_exam import (
    REPORT_REASONS, SELF_GRADES, FinalExam, FinalExamAttempt, FinalExamQuestion)
from backend.app.repositories.final_exam_repository import FinalExamRepository
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.billing.features import FINAL_EXAM_OPEN
from backend.app.services.marketing.activity import touch_last_learning

SCORE_STEP = 0.25
_EXAM_ID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
_FIGURE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\.png$")


def figures_dir() -> str:
    return settings.FINAL_EXAM_FIGURES_DIR or os.path.join(OUTPUT_DIR, "final_exam_figures")


def figure_url(exam_id: str, name: str) -> str:
    return f"/api/final-exams/figures/{exam_id}/{name}"


def is_valid_score(score: float, max_score: float) -> bool:
    if not math.isfinite(score) or score < 0 or score > max_score + 1e-9:
        return False
    steps = score / SCORE_STEP
    return abs(steps - round(steps)) < 1e-6


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _naive(dt: datetime) -> datetime:
    """SQLite hands back naive UTC; a fresh `_now()` is aware. Compare as naive UTC."""
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def active_seconds(attempt: FinalExamAttempt, now: datetime) -> int:
    """Seconds the exam clock has run: started → finished / paused / now, minus pauses."""
    end = attempt.finished_at or attempt.paused_at or now
    ran = (_naive(end) - _naive(attempt.started_at)).total_seconds()
    return max(0, int(ran) - int(attempt.paused_seconds or 0))


def remaining_seconds(attempt: FinalExamAttempt, duration_minutes: Optional[int],
                      now: datetime) -> Optional[int]:
    """None for a chapter drill (no clock); 0 once the time is up."""
    if attempt.mode != "exam" or not duration_minutes:
        return None
    return max(0, duration_minutes * 60 - active_seconds(attempt, now))


def grade_of(score: float, max_score: float) -> str:
    """The three-way grade a numeric self-score reads as (scores from before
    self_grades existed): the full بارم, nothing, or anything in between."""
    if score >= max_score - 1e-9:
        return "full"
    return "zero" if score <= 1e-9 else "half"


def score_for_grade(grade: str, max_score: float) -> float:
    return {"full": max_score, "half": max_score / 2, "zero": 0.0}[grade]


def revealed_ids(attempt: FinalExamAttempt) -> set[str]:
    """A finished exam has every answer open; a drill only what was revealed."""
    if attempt.mode == "exam" and attempt.finished_at is not None:
        return set(attempt.question_ids or [])
    return set(attempt.revealed or [])


def _self_grade(attempt: FinalExamAttempt, q: FinalExamQuestion) -> Optional[str]:
    grade = (attempt.self_grades or {}).get(q.id)
    if grade:
        return grade
    score = (attempt.self_scores or {}).get(q.id)
    return None if score is None else grade_of(float(score), q.max_score)


def _clip(text: Optional[str], limit: int = 2000) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _answer(q: FinalExamQuestion) -> dict:
    return {"officialAnswerMd": q.official_answer_md,
            "explanationMd": q.explanation_md,
            "textbookRefs": list(q.textbook_refs or [])}


class FinalExamService:
    def __init__(self, db: Session, entitlements: Optional[EntitlementService] = None):
        self.db = db
        self.repo = FinalExamRepository(db)
        self.ent = entitlements or EntitlementService(db)

    # ---- access -------------------------------------------------------------
    def _entitled(self, user_id: str) -> bool:
        """Whether the plan grants `final_exam.open` at all. Remaining quota is
        irrelevant here: it is enforced only on a first paid open (start_exam).
        Mirrors EntitlementService.check: a missing/None entry means locked,
        a caps dict (even `{}`, unlimited) means granted."""
        return self.ent.limits_for(user_id).get(FINAL_EXAM_OPEN) is not None

    def _live_picks(self, user_id: str, published_ids: set[str]) -> dict[str, str]:
        """The learner's picks whose exam is still published. A pick on an
        archived exam is void: the learner may pick again."""
        return {subject: exam_id for subject, exam_id in self.repo.free_picks(user_id).items()
                if exam_id in published_ids}

    # ---- catalog ------------------------------------------------------------
    def catalog(self, user_id: str, track: Optional[str], grade: Optional[int] = None) -> dict:
        """`grade` is the learner's own: a grade-12 learner never sees شیمی ۲.
        None (no grade on the profile) shows every grade."""
        published = self.repo.published_exams()
        exams = [e for e in published
                 if (not track or track in (e.tracks or []) or "common" in (e.tracks or []))
                 and (grade is None or e.grade == grade)]
        entitled = self._entitled(user_id)
        # checked against ALL published exams, not the track-filtered list
        picks = self._live_picks(user_id, {e.id for e in published})
        by_id = {e.id: e for e in exams}
        latest = self._latest_exam_attempts(user_id)
        summaries = self._summaries([a for exam_id, a in latest.items() if exam_id in by_id])
        counts = self.repo.question_counts(list(by_id))
        chapters: dict[str, Counter] = defaultdict(Counter)
        for exam_id, chapter in self.repo.chapters_for_exams(list(by_id)):
            chapters[by_id[exam_id].subject][chapter] += 1

        subjects: dict[str, dict] = {}
        for e in exams:
            s = subjects.setdefault(e.subject, {"subject": e.subject, "titleFa": e.title_fa,
                                                "exams": [], "chapters": [],
                                                "chaptersLocked": not entitled,
                                                "freePickExamId": None if entitled else picks.get(e.subject),
                                                "canPickFree": not entitled and e.subject not in picks})
            a = latest.get(e.id)
            s["exams"].append({
                "id": e.id, "sessionLabel": e.session_label, "year": e.year,
                "durationMinutes": e.duration_minutes, "totalScore": e.total_score,
                "questionCount": counts.get(e.id, 0), "isFree": e.is_free,
                "isFreePick": not entitled and picks.get(e.subject) == e.id,
                "locked": not (e.is_free or entitled or a is not None or picks.get(e.subject) == e.id),
                "tracks": list(e.tracks or []),
                "lastAttempt": None if a is None else {
                    "id": a.id, "totalScore": a.total_score, "gradedAt": a.graded_at,
                    "finishedAt": a.finished_at,
                    "status": summaries[a.id]["status"],
                    "remainingSeconds": summaries[a.id]["remainingSeconds"],
                    "flagCount": summaries[a.id]["flagCount"],
                    "maxTotal": summaries[a.id]["maxTotal"],
                    "unreviewedMistakes": summaries[a.id]["unreviewedMistakes"]},
            })
        for subject, s in subjects.items():
            s["chapters"] = [{"chapter": ch, "questionCount": n}
                             for ch, n in sorted(chapters[subject].items())]
        return {"subjects": list(subjects.values())}

    # ---- starting -------------------------------------------------------------
    def start_exam(self, user_id: str, exam_id: str) -> dict:
        exam = self.repo.get_exam(exam_id)
        if exam is None or exam.status != "published":
            raise not_found("EXAM_NOT_FOUND", "این امتحان پیدا نشد.")
        picks = self._live_picks(user_id, {e.id for e in self.repo.published_exams()})
        free_for_user = exam.is_free or picks.get(exam.subject) == exam.id
        first_paid_open = not free_for_user and not self.repo.has_exam_attempt(user_id, exam.id)
        if first_paid_open:
            if not self._entitled(user_id) and exam.subject not in picks:
                raise conflict("FREE_PICK_AVAILABLE",
                               "می‌توانی این امتحان را امتحان رایگانِ این درس انتخاب کنی.",
                               {"examId": exam.id, "subject": exam.subject})
            self.ent.check(user_id, FINAL_EXAM_OPEN)
        attempt = self.repo.add(FinalExamAttempt(
            user_id=user_id, mode="exam", exam_id=exam.id, subject=exam.subject,
            question_ids=[q.id for q in self.repo.questions_for_exam(exam.id) if q.hidden_at is None]))
        if first_paid_open:
            try:
                self.ent.consume(user_id, FINAL_EXAM_OPEN)
            except APIError:
                self.repo.delete(attempt)   # lost a race for the last unit
                raise
        return self.view(attempt)

    def pick_free(self, user_id: str, exam_id: str) -> dict:
        exam = self.repo.get_exam(exam_id)
        if exam is None or exam.status != "published":
            raise not_found("EXAM_NOT_FOUND", "این امتحان پیدا نشد.")
        if self._entitled(user_id):
            raise conflict("ALREADY_SUBSCRIBED", "اشتراک داری؛ همهٔ امتحان‌ها برایت باز است.")
        current = self.repo.free_picks(user_id).get(exam.subject)
        if current is not None and current != exam.id:
            old = self.repo.get_exam(current)
            if old is None or old.status != "published":      # void pick: move it
                self.repo.move_free_pick(user_id, exam.subject, exam.id)
                current = exam.id
        if current is None and self.repo.add_free_pick(user_id, exam.subject, exam.id):
            current = exam.id
        if current is None:          # lost a race: re-read what the winner stored
            current = self.repo.free_picks(user_id).get(exam.subject)
        if current != exam.id:
            raise conflict("FREE_PICK_USED", "امتحان رایگانِ این درس را قبلاً انتخاب کرده‌ای.",
                           {"examId": current})
        return {"subject": exam.subject, "examId": exam.id}

    def start_chapter(self, user_id: str, subject: str, chapter: int,
                      grade: Optional[int] = None) -> dict:
        if not self._entitled(user_id):
            self.ent.check(user_id, FINAL_EXAM_OPEN)        # raises PLAN_REQUIRED (402)
        limit = settings.FINAL_EXAM_CHAPTER_MAX_QUESTIONS
        pool = self.repo.chapter_questions(subject, chapter, None, grade=grade)
        picked = {q.id for q in random.sample(pool, min(len(pool), limit))}
        questions = [q for q in pool if q.id in picked]      # keep the natural order
        if not questions:
            raise not_found("CHAPTER_EMPTY", "برای این فصل هنوز سؤالی منتشر نشده است.")
        attempt = self.repo.add(FinalExamAttempt(
            user_id=user_id, mode="chapter", subject=subject, chapter=chapter,
            question_ids=[q.id for q in questions]))
        return self.view(attempt)

    # ---- reading an attempt ----------------------------------------------------
    def _attempt(self, user_id: str, attempt_id: str) -> FinalExamAttempt:
        attempt = self.repo.get_attempt(attempt_id, user_id)
        if attempt is None:
            raise not_found("ATTEMPT_NOT_FOUND", "این جلسه پیدا نشد.")
        return attempt

    def get(self, user_id: str, attempt_id: str) -> dict:
        return self.view(self._attempt(user_id, attempt_id))

    def view(self, attempt: FinalExamAttempt) -> dict:
        qs = self.repo.questions_by_ids(attempt.question_ids or [])
        revealed = revealed_ids(attempt)
        scores = attempt.self_scores or {}
        items = []
        for qid in attempt.question_ids or []:
            q = qs.get(qid)
            if q is None:
                continue
            if q.hidden_at is not None:
                items.append({"id": q.id, "label": q.label, "bodyMd": "", "figures": [],
                              "maxScore": q.max_score, "revealed": False, "selfScore": None,
                              "selfGrade": None, "answer": None, "underReview": True})
                continue
            items.append({
                "id": q.id, "label": q.label, "bodyMd": q.body_md,
                "figures": [figure_url(q.exam_id, f) for f in (q.figures or [])],
                "maxScore": q.max_score, "revealed": qid in revealed,
                "selfScore": scores.get(qid),
                "selfGrade": _self_grade(attempt, q),
                "answer": _answer(q) if qid in revealed else None,
                "underReview": False,
            })
        exam = self.repo.get_exam(attempt.exam_id) if attempt.exam_id else None
        if exam is None and qs:
            exam_for_title = self.repo.get_exam(next(iter(qs.values())).exam_id)
        else:
            exam_for_title = exam
        return {
            "id": attempt.id, "mode": attempt.mode, "examId": attempt.exam_id,
            "titleFa": exam_for_title.title_fa if exam_for_title else "",
            "sessionLabel": exam.session_label if exam else None,
            "subject": attempt.subject or (exam.subject if exam else ""),
            "chapter": attempt.chapter,
            "durationMinutes": exam.duration_minutes if exam else None,
            "startedAt": attempt.started_at, "finishedAt": attempt.finished_at,
            "gradedAt": attempt.graded_at, "totalScore": attempt.total_score,
            "maxTotal": sum(i["maxScore"] for i in items if not i["underReview"]), "questions": items,
            "remainingSeconds": remaining_seconds(attempt, exam.duration_minutes if exam else None, _now()),
            "pausedAt": attempt.paused_at,
            "flags": [qid for qid in (attempt.flags or []) if qid in qs],
            "reviewed": list(attempt.reviewed or []),
        }

    def _summary(self, attempt: FinalExamAttempt, exam: Optional[FinalExam],
                 qs: dict[str, FinalExamQuestion], now: datetime) -> dict:
        """One row of «امتحان‌هایی که دادی» / the catalog's last attempt."""
        visible = [qs[qid] for qid in (attempt.question_ids or [])
                   if qid in qs and qs[qid].hidden_at is None]
        scores = attempt.self_scores or {}
        reviewed = set(attempt.reviewed or [])
        mistakes = [q.id for q in visible
                    if q.id in scores and float(scores[q.id]) < q.max_score - 1e-9]
        status = ("graded" if attempt.graded_at else
                  "finished" if attempt.finished_at else "in_progress")
        return {
            "id": attempt.id, "examId": attempt.exam_id,
            "subject": attempt.subject or (exam.subject if exam else ""),
            "titleFa": exam.title_fa if exam else "",
            "sessionLabel": exam.session_label if exam else None,
            "durationMinutes": exam.duration_minutes if exam else None,
            "status": status, "startedAt": attempt.started_at,
            "finishedAt": attempt.finished_at, "gradedAt": attempt.graded_at,
            "remainingSeconds": remaining_seconds(attempt, exam.duration_minutes if exam else None, now),
            "paused": attempt.paused_at is not None,
            "flagCount": len([qid for qid in (attempt.flags or []) if qid in qs]),
            "totalScore": attempt.total_score,
            "maxTotal": sum(q.max_score for q in visible),
            "questionCount": len(visible),
            "gradedCount": len([q for q in visible if q.id in scores]),
            "mistakes": len(mistakes),
            "unreviewedMistakes": len([m for m in mistakes if m not in reviewed]),
        }

    def _latest_exam_attempts(self, user_id: str) -> dict[str, FinalExamAttempt]:
        latest: dict[str, FinalExamAttempt] = {}
        for a in self.repo.user_attempts(user_id):          # newest first
            if a.exam_id and a.exam_id not in latest:
                latest[a.exam_id] = a
        return latest

    def _summaries(self, attempts: list[FinalExamAttempt]) -> dict[str, dict]:
        """{attempt id: summary}, with one question query for all of them."""
        qs = self.repo.questions_by_ids({qid for a in attempts for qid in (a.question_ids or [])})
        now = _now()
        return {a.id: self._summary(a, self.repo.get_exam(a.exam_id) if a.exam_id else None, qs, now)
                for a in attempts}

    def my_attempts(self, user_id: str) -> dict:
        """The learner's whole exams, newest first: the latest attempt per exam."""
        latest = list(self._latest_exam_attempts(user_id).values())
        summaries = self._summaries(latest)
        return {"attempts": [summaries[a.id] for a in latest]}

    # ---- acting on an attempt ----------------------------------------------------
    def finish(self, user_id: str, attempt_id: str) -> dict:
        attempt = self._attempt(user_id, attempt_id)
        if attempt.mode != "exam":
            raise conflict("NOT_EXAM_MODE", "تمرین فصلی پایان ندارد؛ هر جا خواستی جواب را ببین.")
        if attempt.finished_at is None:
            now = _now()
            self._close_pause(attempt, now)
            attempt.finished_at = now
            self._credit_focus(attempt, now)
            touch_last_learning(self.db, user_id, _naive(now))
            self.repo.save(attempt)
        return self.view(attempt)

    def _credit_focus(self, attempt: FinalExamAttempt, now: datetime) -> None:
        """The exam's time counts toward today's تمرکز (no XP: the spec says so).
        Added in the same commit as finished_at, so it happens exactly once."""
        exam = self.repo.get_exam(attempt.exam_id) if attempt.exam_id else None
        seconds = active_seconds(attempt, now)
        if exam and exam.duration_minutes:
            seconds = min(seconds, exam.duration_minutes * 60)
        if seconds <= 0:
            return
        topic = f"امتحان نهایی: {exam.title_fa} — {exam.session_label}" if exam else "امتحان نهایی"
        start = _naive(now) - timedelta(seconds=seconds)
        self.db.add(FocusSession(user_id=attempt.user_id, topic=topic[:160],
                                 planned_seconds=seconds, elapsed_seconds=seconds,
                                 status="completed", started_at=start, ended_at=_naive(now)))

    # ---- the exam clock -----------------------------------------------------------
    @staticmethod
    def _close_pause(attempt: FinalExamAttempt, now: datetime) -> None:
        if attempt.paused_at is not None:
            gap = int((_naive(now) - _naive(attempt.paused_at)).total_seconds())
            attempt.paused_seconds = int(attempt.paused_seconds or 0) + max(0, gap)
            attempt.paused_at = None

    def _running_exam(self, user_id: str, attempt_id: str) -> FinalExamAttempt:
        attempt = self._attempt(user_id, attempt_id)
        if attempt.mode != "exam":
            raise conflict("NOT_EXAM_MODE", "تمرین فصلی زمان ندارد.")
        return attempt

    def pause(self, user_id: str, attempt_id: str) -> dict:
        """Stop the clock (the «مکث» button, or leaving to continue later).
        Idempotent; a finished exam has no clock to stop."""
        attempt = self._running_exam(user_id, attempt_id)
        if attempt.finished_at is None and attempt.paused_at is None:
            attempt.paused_at = _now()
            self.repo.save(attempt)
        return self.view(attempt)

    def resume(self, user_id: str, attempt_id: str) -> dict:
        attempt = self._running_exam(user_id, attempt_id)
        if attempt.finished_at is None and attempt.paused_at is not None:
            self._close_pause(attempt, _now())
            self.repo.save(attempt)
        return self.view(attempt)

    def set_flags(self, user_id: str, attempt_id: str, question_ids: list[str]) -> dict:
        """Replace the «علامت برای بعد» set with `question_ids` (order kept, deduped)."""
        attempt = self._attempt(user_id, attempt_id)
        ids = set(attempt.question_ids or [])
        unknown = [qid for qid in question_ids if qid not in ids]
        if unknown:
            raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
        attempt.flags = list(dict.fromkeys(question_ids))     # new list: JSON change tracking
        self.repo.save(attempt)
        return self.view(attempt)

    def reveal(self, user_id: str, attempt_id: str, question_id: str) -> dict:
        attempt = self._attempt(user_id, attempt_id)
        if question_id not in (attempt.question_ids or []):
            raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
        if attempt.mode == "exam" and attempt.finished_at is None:
            raise conflict("EXAM_NOT_FINISHED", "اول امتحان را تمام کن، بعد جواب‌ها را ببین.")
        q = self.repo.questions_by_ids([question_id]).get(question_id)
        if q is None:
            raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
        if q.hidden_at is not None:
            raise conflict("QUESTION_UNDER_REVIEW", "این سؤال در حال بررسی است.")
        if question_id not in revealed_ids(attempt):
            attempt.revealed = [*(attempt.revealed or []), question_id]   # new list: JSON change tracking
            self.repo.save(attempt)
        return _answer(q)

    def _scorable(self, attempt: FinalExamAttempt, question_ids) -> tuple[dict, set[str]]:
        """(questions, visible ids) after checking every id may be scored now."""
        ids = set(attempt.question_ids or [])
        revealed = revealed_ids(attempt)
        qs = self.repo.questions_by_ids(ids)
        visible = {qid for qid in ids if qid in qs and qs[qid].hidden_at is None}
        for qid in question_ids:
            if qid not in ids or qid not in qs:
                raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
            if qid not in visible:
                raise conflict("QUESTION_UNDER_REVIEW", "این سؤال در حال بررسی است.")
            if qid not in revealed:
                raise conflict("ANSWER_NOT_REVEALED", "اول جواب این سؤال را ببین، بعد نمره بده.")
        return qs, visible

    def _store_scores(self, attempt: FinalExamAttempt, visible: set[str],
                      scores: dict[str, float], grades: dict[str, str]) -> dict:
        merged = {**(attempt.self_scores or {}), **{k: float(v) for k, v in scores.items()}}
        # a numeric score overrides an earlier three-way grade of the same question
        kept = {k: v for k, v in (attempt.self_grades or {}).items() if k not in scores}
        attempt.self_scores = merged
        attempt.self_grades = {**kept, **grades}
        attempt.total_score = round(sum(v for k, v in merged.items() if k in visible), 3)   # «نصفه» halves land on 0.125
        if attempt.graded_at is None and visible and visible <= set(merged):
            attempt.graded_at = _now()
        self.repo.save(attempt)
        return self.view(attempt)

    def set_scores(self, user_id: str, attempt_id: str, scores: dict[str, float]) -> dict:
        attempt = self._attempt(user_id, attempt_id)
        qs, visible = self._scorable(attempt, scores)
        for qid, score in scores.items():
            if not is_valid_score(float(score), qs[qid].max_score):
                raise APIError(422, "INVALID_SCORE",
                               "نمره باید بین ۰ و بارم سؤال و مضربی از ۰٫۲۵ باشد.")
        return self._store_scores(attempt, visible, scores, {})

    def set_grades(self, user_id: str, attempt_id: str, grades: dict[str, str]) -> dict:
        """درست / نصفه / غلط per question. The score follows from the grade, so
        «نصفه» of a 1.25 question is 0.625 — exact, not snapped to a 0.25 step."""
        attempt = self._attempt(user_id, attempt_id)
        for grade in grades.values():
            if grade not in SELF_GRADES:
                raise APIError(422, "INVALID_GRADE", "نمره باید درست، نصفه یا غلط باشد.")
        qs, visible = self._scorable(attempt, grades)
        scores = {qid: score_for_grade(g, qs[qid].max_score) for qid, g in grades.items()}
        return self._store_scores(attempt, visible, scores, dict(grades))

    def mark_reviewed(self, user_id: str, attempt_id: str, question_id: str) -> dict:
        """«آره، فهمیدم» after going over a mistake with the tutor."""
        attempt = self._attempt(user_id, attempt_id)
        if question_id not in (attempt.question_ids or []):
            raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
        if question_id not in (attempt.reviewed or []):
            attempt.reviewed = [*(attempt.reviewed or []), question_id]
            self.repo.save(attempt)
        return self.view(attempt)

    # ---- going over a question with the tutor -------------------------------------
    def chat_session(self, user_id: str, attempt_id: str, question_id: str) -> dict:
        """The tutor chat bound to one question of this attempt, opened once and
        reused. Only for an answer the learner may already see: the tutor knows
        the official answer, so during an exam it would be a cheat sheet.
        Charged per message like any chat, through the tutor's own routes."""
        attempt = self._attempt(user_id, attempt_id)
        q = self.repo.questions_by_ids([question_id]).get(question_id)
        if question_id not in (attempt.question_ids or []) or q is None:
            raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
        if q.hidden_at is not None:
            raise conflict("QUESTION_UNDER_REVIEW", "این سؤال در حال بررسی است.")
        if question_id not in revealed_ids(attempt):
            raise conflict("ANSWER_NOT_REVEALED", "اول امتحان را تمام کن، بعد با پاندا مرورش کن.")
        tutor = TutorRepository(self.db)
        existing = tutor.final_exam_session(user_id, attempt.id, question_id)
        if existing is not None:
            return {"sessionId": existing.id}
        exam = self.repo.get_exam(q.exam_id)
        # The question itself is the context, so a subject with no textbook in
        # the corpus (no «available» check here) can still be gone over.
        rec = CFG.get_subject_record(attempt.subject or (exam.subject if exam else "")) or {}
        title_fa = exam.title_fa if exam else ""
        created = tutor.create_session(
            user_id=user_id, subject=rec.get("subject") or title_fa or "امتحان نهایی",
            subject_en=rec.get("subject_en") or attempt.subject,
            title=f"مرور {title_fa} — سؤال {q.label}"[:120],
            final_exam_attempt_id=attempt.id, final_exam_question_id=question_id)
        return {"sessionId": created.id}

    def report(self, user_id: str, attempt_id: str, question_id: str,
               reason: str, note: str) -> dict:
        attempt = self._attempt(user_id, attempt_id)
        q = self.repo.questions_by_ids([question_id]).get(question_id)
        if question_id not in (attempt.question_ids or []) or q is None:
            raise not_found("QUESTION_NOT_IN_ATTEMPT", "این سؤال در این جلسه نیست.")
        if reason not in REPORT_REASONS:
            raise APIError(422, "INVALID_REASON", "نوع گزارش نامعتبر است.")
        created = self.repo.add_report(question_id, user_id, reason, (note or "").strip()[:500])
        if created and q.hidden_at is None and \
                self.repo.unresolved_report_count(question_id) >= settings.FINAL_EXAM_REPORT_HIDE_THRESHOLD:
            q.hidden_at = _now()
            self.repo.save(q)
        return {"reported": True, "alreadyReported": not created}

    # ---- figures ----------------------------------------------------------------
    def figure_path(self, user_id: str, exam_id: str, name: str) -> str:
        missing = not_found("FIGURE_NOT_FOUND", "تصویر پیدا نشد.")
        if not _EXAM_ID_RE.match(exam_id or "") or not _FIGURE_RE.match(name or ""):
            raise missing
        exam = self.repo.get_exam(exam_id)
        if exam is None:
            raise missing
        allowed = self.repo.user_saw_exam(user_id, exam_id) or (
            exam.status == "published" and (
                exam.is_free or self._entitled(user_id)
                or self.repo.free_picks(user_id).get(exam.subject) == exam.id))
        if not allowed:
            raise missing     # a locked exam's figures are as hidden as its text
        path = os.path.join(figures_dir(), exam_id, name)
        if not os.path.isfile(path):
            raise missing
        return path


# ---- what the tutor is told about an exam chat ---------------------------------------
_GRADE_FA = {"full": "درست", "half": "نصفه", "zero": "غلط"}


def _chat_question(db: Session, attempt_id: Optional[str], question_id: Optional[str]):
    attempt = db.get(FinalExamAttempt, attempt_id) if attempt_id else None
    q = db.get(FinalExamQuestion, question_id) if question_id else None
    if attempt is None or q is None or question_id not in (attempt.question_ids or []):
        return None, None
    return attempt, q


def chat_context(db: Session, attempt_id: Optional[str], question_id: Optional[str]) -> Optional[str]:
    """A note for the tutor's prompt: the question, its official answer and the
    learner's self-grade. None when the chat is not bound to an exam question."""
    attempt, q = _chat_question(db, attempt_id, question_id)
    if q is None:
        return None
    exam = db.get(FinalExam, q.exam_id)
    where = f"{exam.title_fa} — {exam.session_label}" if exam else "امتحان نهایی"
    lines = [
        "این گفتگو دربارهٔ یک سؤال امتحان نهایی است که دانش‌آموز داده و خودش با پاسخ رسمی تصحیح کرده؛ "
        "سؤال‌هایش («چرا غلط شد»، «قدم‌به‌قدم بگو»، …) دربارهٔ همین سؤال است.",
        f"سؤال {q.label} از {where} (بارم {q.max_score:g}):\n{_clip(q.body_md)}",
        f"پاسخ رسمی:\n{_clip(q.official_answer_md)}",
    ]
    if q.explanation_md:
        lines.append(f"توضیح:\n{_clip(q.explanation_md)}")
    grade = _self_grade(attempt, q)
    if grade:
        score = (attempt.self_scores or {}).get(q.id)
        lines.append(f"نمره‌ای که دانش‌آموز به جوابش داده: {_GRADE_FA[grade]}"
                     + (f" ({float(score):g} از {q.max_score:g})" if score is not None else ""))
    return "\n".join(lines)


def chat_opener(db: Session, attempt_id: Optional[str], question_id: Optional[str]) -> Optional[str]:
    """The tutor's first line in an exam chat, from the learner's self-grade."""
    attempt, q = _chat_question(db, attempt_id, question_id)
    if q is None:
        return None
    grade = _self_grade(attempt, q)
    if grade == "zero":
        return "این سؤال رو غلط زدی، اشکالی نداره. از کجا شروع کنیم؟"
    if grade == "half":
        return "این سؤال رو نصفه جواب دادی. بیا ببینیم کجاش جا موند."
    return "هر چی درباره‌ی این سؤال برات سؤاله بپرس."
