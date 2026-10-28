#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The redesigned exam flow: pause, flags, three-way grades, «امتحان‌هایی که
دادی», going over a mistake with the tutor, and the focus credit."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
from backend.app.errors import APIError
import backend.app.models.auth  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
from backend.app.models.account import FocusSession
from backend.app.models.billing import Plan
from backend.app.models.final_exam import FinalExam, FinalExamAttempt, FinalExamQuestion
from backend.app.models.tutor import TutorSession
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services.final_exam_service import (
    FinalExamService, chat_context, chat_opener, grade_of)
from backend.app.services.tutor_service import TutorService

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False)


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    s.add(Plan(id="free", key="free", title_fa="رایگان", is_free=True, limits={}))
    s.commit()
    yield s
    s.close()


def _exam(db, n=3, max_score=1.25):
    exam = FinalExam(subject="chemistry", title_fa="شیمی ۳", tracks=["riazi"],
                     session_label="خرداد ۱۴۰۳", year=1403, status="published",
                     is_free=True, grade=12, duration_minutes=90)
    for i in range(n):
        exam.questions.append(FinalExamQuestion(
            position=i + 1, label=str(i + 1), body_md=f"متن سؤال {i + 1}", max_score=max_score,
            official_answer_md=f"پاسخ {i + 1}", explanation_md="توضیح", chapter=1,
            review_status="approved"))
    db.add(exam)
    db.commit()
    return exam


def _started(db, minutes_ago=30):
    exam = _exam(db)
    svc = FinalExamService(db)
    view = svc.start_exam("u1", exam.id)
    a = db.get(FinalExamAttempt, view["id"])
    a.started_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=minutes_ago)
    db.commit()
    return svc, a, [q["id"] for q in view["questions"]]


# ---- the clock -------------------------------------------------------------
def test_remaining_time_counts_down_from_the_duration(db):
    svc, a, _ = _started(db, minutes_ago=30)
    assert 59 * 60 <= svc.get("u1", a.id)["remainingSeconds"] <= 60 * 60


def test_a_paused_exam_keeps_its_time(db):
    svc, a, _ = _started(db, minutes_ago=30)
    paused = svc.pause("u1", a.id)
    assert paused["pausedAt"] is not None
    a.paused_at = a.paused_at - timedelta(minutes=20)       # paused 20 minutes ago
    db.commit()
    still = svc.get("u1", a.id)["remainingSeconds"]
    resumed = svc.resume("u1", a.id)
    assert resumed["pausedAt"] is None
    # the 20 paused minutes did not run the clock: 10 active minutes before the pause
    assert 79 * 60 <= still <= 80 * 60
    assert 79 * 60 <= resumed["remainingSeconds"] <= 80 * 60


def test_pause_is_refused_for_a_chapter_drill(db):
    svc, a, _ = _started(db)
    a.mode = "chapter"
    db.commit()
    with pytest.raises(APIError) as e:
        svc.pause("u1", a.id)
    assert e.value.code == "NOT_EXAM_MODE"


# ---- flags ---------------------------------------------------------------------
def test_flags_are_stored_deduped_and_checked(db):
    svc, a, ids = _started(db)
    assert svc.set_flags("u1", a.id, [ids[2], ids[0], ids[2]])["flags"] == [ids[2], ids[0]]
    with pytest.raises(APIError) as e:
        svc.set_flags("u1", a.id, ["nope"])
    assert e.value.code == "QUESTION_NOT_IN_ATTEMPT"


# ---- finishing -------------------------------------------------------------------
def test_finishing_opens_every_answer_and_credits_focus_once(db):
    svc, a, ids = _started(db, minutes_ago=30)
    svc.pause("u1", a.id)
    view = svc.finish("u1", a.id)
    assert view["pausedAt"] is None
    assert all(q["revealed"] and q["answer"] for q in view["questions"])
    svc.finish("u1", a.id)
    focus = db.query(FocusSession).filter_by(user_id="u1").all()
    assert len(focus) == 1 and focus[0].status == "completed"
    assert 29 * 60 <= focus[0].elapsed_seconds <= 31 * 60


def test_focus_credit_is_clamped_to_the_exam_duration(db):
    svc, a, _ = _started(db, minutes_ago=300)
    svc.finish("u1", a.id)
    assert db.query(FocusSession).one().elapsed_seconds == 90 * 60


# ---- grades ----------------------------------------------------------------------
def test_three_way_grades_score_exactly_half_of_an_odd_mark(db):
    svc, a, ids = _started(db)
    with pytest.raises(APIError) as e:
        svc.set_grades("u1", a.id, {ids[0]: "full"})
    assert e.value.code == "ANSWER_NOT_REVEALED"
    svc.finish("u1", a.id)
    view = svc.set_grades("u1", a.id, {ids[0]: "full", ids[1]: "half", ids[2]: "zero"})
    assert [q["selfGrade"] for q in view["questions"]] == ["full", "half", "zero"]
    assert view["totalScore"] == pytest.approx(1.25 + 0.625)
    assert view["gradedAt"] is not None


def test_a_numeric_score_replaces_an_earlier_grade(db):
    svc, a, ids = _started(db)
    svc.finish("u1", a.id)
    svc.set_grades("u1", a.id, {ids[0]: "half"})
    view = svc.set_scores("u1", a.id, {ids[0]: 1.25})
    assert view["questions"][0]["selfGrade"] == "full"


@pytest.mark.parametrize("score,grade", [(1.25, "full"), (0, "zero"), (0.5, "half"), (1.0, "half")])
def test_grade_of_reads_legacy_scores(score, grade):
    assert grade_of(score, 1.25) == grade


# ---- «امتحان‌هایی که دادی» and the catalog -------------------------------------------
def test_my_attempts_lists_the_latest_attempt_per_exam_with_mistakes(db):
    svc, a, ids = _started(db)
    svc.set_flags("u1", a.id, [ids[0]])
    rows = svc.my_attempts("u1")["attempts"]
    assert len(rows) == 1 and rows[0]["status"] == "in_progress" and rows[0]["flagCount"] == 1
    svc.finish("u1", a.id)
    svc.set_grades("u1", a.id, {ids[0]: "full", ids[1]: "half", ids[2]: "zero"})
    svc.mark_reviewed("u1", a.id, ids[2])
    row = svc.my_attempts("u1")["attempts"][0]
    assert row["status"] == "graded" and row["mistakes"] == 2 and row["unreviewedMistakes"] == 1
    last = svc.catalog("u1", None)["subjects"][0]["exams"][0]["lastAttempt"]
    assert last["status"] == "graded" and last["unreviewedMistakes"] == 1


def test_my_attempts_leaves_chapter_drills_out(db):
    svc, a, _ = _started(db)
    a.exam_id, a.mode = None, "chapter"
    db.commit()
    assert svc.my_attempts("u1")["attempts"] == []


# ---- going over a mistake with the tutor -------------------------------------------
def test_exam_chat_needs_a_finished_exam_and_is_reused(db):
    svc, a, ids = _started(db)
    with pytest.raises(APIError) as e:
        svc.chat_session("u1", a.id, ids[1])
    assert e.value.code == "ANSWER_NOT_REVEALED"
    svc.finish("u1", a.id)
    svc.set_grades("u1", a.id, {ids[1]: "zero"})
    first = svc.chat_session("u1", a.id, ids[1])["sessionId"]
    assert svc.chat_session("u1", a.id, ids[1])["sessionId"] == first
    s = db.get(TutorSession, first)
    assert s.final_exam_question_id == ids[1] and s.subject == "شیمی"
    note = chat_context(db, a.id, ids[1])
    assert "متن سؤال 2" in note and "پاسخ 2" in note and "غلط" in note
    assert "غلط زدی" in chat_opener(db, a.id, ids[1])


def test_exam_chat_of_another_learner_is_not_found(db):
    svc, a, ids = _started(db)
    svc.finish("u1", a.id)
    with pytest.raises(APIError) as e:
        svc.chat_session("u2", a.id, ids[0])
    assert e.value.code == "ATTEMPT_NOT_FOUND"


def test_a_plain_new_chat_never_reuses_an_exam_chat(db):
    svc, a, ids = _started(db)
    svc.finish("u1", a.id)
    sid = svc.chat_session("u1", a.id, ids[0])["sessionId"]
    assert TutorRepository(db).latest_empty_session("u1", "شیمی") is None
    assert db.get(TutorSession, sid) is not None


def test_tutor_sees_the_exam_note_and_keeps_exam_questions_on_topic(db):
    svc, a, ids = _started(db)
    svc.finish("u1", a.id)
    sid = svc.chat_session("u1", a.id, ids[0])["sessionId"]

    class _Memory:
        def recent(self, *_): return []
        def recall(self, *_): return ["یادداشت قبلی"]

    tutor = TutorService(TutorRepository(db), rag=object(), memory=_Memory())
    _, notes = tutor._context_for(sid, "چرا غلط شد؟")
    assert notes[0].startswith("این گفتگو دربارهٔ یک سؤال امتحان نهایی") and notes[1] == "یادداشت قبلی"
    s = db.get(TutorSession, sid)
    for intent in ("unrelated", "off_subject", "rag_question", "quiz_request"):
        assert TutorService._exam_intent(s, {"intent": intent})["intent"] == "followup"
    assert TutorService._exam_intent(s, {"intent": "roadmap_request"})["intent"] == "roadmap_request"
    plain = TutorSession(user_id="u1", subject="شیمی")
    assert TutorService._exam_intent(plain, {"intent": "unrelated"})["intent"] == "unrelated"


def test_a_photo_in_an_exam_chat_is_judged_against_the_official_answer(db):
    svc, a, ids = _started(db)
    svc.finish("u1", a.id)
    sid = svc.chat_session("u1", a.id, ids[0])["sessionId"]
    calls = {}

    class _Rag:
        def direct_reply(self, subject, text, history=None, plan=None, notes=None):
            calls["direct"] = notes
            return {"text": "جوابت رو با پاسخ رسمی مقایسه کردم", "grounding_status": "direct",
                    "evidence": {"sources": []}}

        def generate_reply(self, *a, **k):
            raise AssertionError("an exam chat must not search the books for a photo")

    class _Memory:
        def recent(self, *_): return []
        def recall(self, *_): return []
        def remember(self, *_): pass
        def extract(self, *_): pass

    tutor = TutorService(TutorRepository(db), rag=_Rag(), memory=_Memory())
    s = db.get(TutorSession, sid)
    user = type("U", (), {"grade": "دوازدهم", "field": "علوم تجربی"})()
    reading = {"kind": "problem", "reading": "x = 3t - 5", "query": "معادله مکان زمان", "verbatim": []}
    user_row = TutorRepository(db).add_message(session_id=sid, author="user", text="این جواب منه")
    _, ai = tutor._answer_from_reading(user, s, reading, user_row, None)
    assert ai.text == "جوابت رو با پاسخ رسمی مقایسه کردم"
    assert calls["direct"][0].startswith("این گفتگو دربارهٔ یک سؤال امتحان نهایی")
