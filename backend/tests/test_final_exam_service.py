#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Service-level rules for the final exam bank: who may open what, what one
open costs, and what an attempt lets a learner see and score."""
import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base
from backend.app.errors import APIError
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import Plan, Subscription
from backend.app.models.final_exam import (
    FinalExam, FinalExamFreePick, FinalExamQuestion, FinalExamQuestionReport)
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import windows
from backend.app.services.final_exam_service import FinalExamService, is_valid_score

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False)


@pytest.fixture
def db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    s = _Session()
    s.add(Plan(id="free", key="free", title_fa="رایگان", is_free=True, limits={}))
    pro_limits = {"final_exam.open": {"monthly": 2}}
    s.add(Plan(id="pro", key="pro", title_fa="ویژه", is_free=False, limits=pro_limits))
    s.add(Subscription(user_id="paid", plan_id="pro", status="active",
                       ends_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=30),
                       plan_key_snapshot="pro", limits_snapshot=pro_limits))
    s.commit()
    yield s
    s.close()


def _exam(db, *, is_free=False, status="published", subject="chemistry", year=1403,
          n=2, chapter=1, tracks=("riazi", "tajrobi"), session=None, grade=12):
    exam = FinalExam(subject=subject, title_fa="شیمی ۳", tracks=list(tracks),
                     session_label=session or f"خرداد {year}", year=year,
                     status=status, is_free=is_free, grade=grade)
    for i in range(n):
        exam.questions.append(FinalExamQuestion(
            position=i + 1, label=str(i + 1), body_md=f"سؤال {i + 1}", max_score=1.25,
            official_answer_md=f"پاسخ {i + 1}", explanation_md="توضیح",
            textbook_refs=[{"book": "شیمی ۳", "grade": 12, "chapter": chapter, "page": 40}],
            chapter=chapter, review_status="approved"))
    db.add(exam)
    db.commit()
    return exam


def _used(db, user):
    return BillingRepository(db).used(user, "final_exam.open", windows.tehran_today())[1]


# ---- scores ---------------------------------------------------------------
@pytest.mark.parametrize("score,ok", [
    (0, True), (0.25, True), (0.75, True), (1.25, True), (0.1 + 0.2 + 0.45, True),
    (1.1, False), (-0.25, False), (1.5, False),
    (float("nan"), False), (float("inf"), False), (float("-inf"), False)])
def test_is_valid_score(score, ok):
    assert is_valid_score(score, 1.25) is ok


# ---- opening exams --------------------------------------------------------
def test_free_exam_opens_for_a_free_user_without_charging(db):
    exam = _exam(db, is_free=True)
    view = FinalExamService(db).start_exam("u1", exam.id)
    assert [q["label"] for q in view["questions"]] == ["1", "2"]
    assert all(q["answer"] is None for q in view["questions"])
    assert _used(db, "u1") == 0


def test_paid_exam_refuses_a_free_user_who_already_picked_with_402(db):
    picked, other = _exam(db, year=1402), _exam(db, year=1403)
    svc = FinalExamService(db)
    svc.pick_free("u1", picked.id)
    with pytest.raises(APIError) as e:
        svc.start_exam("u1", other.id)
    assert e.value.status_code == 402 and e.value.code == "PLAN_REQUIRED"


def test_paid_exam_charges_once_per_exam(db):
    exam = _exam(db)
    svc = FinalExamService(db)
    svc.start_exam("paid", exam.id)
    svc.start_exam("paid", exam.id)
    assert _used(db, "paid") == 1


def test_spent_quota_blocks_a_new_exam_but_not_a_reopen(db):
    a, b, c = (_exam(db, year=y) for y in (1401, 1402, 1403))
    svc = FinalExamService(db)
    svc.start_exam("paid", a.id)
    svc.start_exam("paid", b.id)
    with pytest.raises(APIError) as e:
        svc.start_exam("paid", c.id)
    assert e.value.code == "QUOTA_EXCEEDED"
    svc.start_exam("paid", a.id)   # already paid for — still opens


def test_draft_exam_is_not_found(db):
    exam = _exam(db, is_free=True, status="draft")
    with pytest.raises(APIError) as e:
        FinalExamService(db).start_exam("u1", exam.id)
    assert e.value.code == "EXAM_NOT_FOUND"


# ---- catalog ---------------------------------------------------------------
def test_catalog_marks_paid_exams_locked_and_never_leaks_question_text(db):
    _exam(db, is_free=True, year=1402)
    _exam(db, year=1403)
    cat = FinalExamService(db).catalog("u1", None)
    exams = cat["subjects"][0]["exams"]
    assert [(e["year"], e["isFree"], e["locked"]) for e in exams] == [
        (1403, False, True), (1402, True, False)]
    assert cat["subjects"][0]["chapters"] == [{"chapter": 1, "questionCount": 4}]   # every published question
    assert "سؤال" not in str(cat)


def test_catalog_chapter_counts_are_full_and_locked_for_free_users(db):
    _exam(db, is_free=True, year=1402)
    _exam(db, year=1403)
    free = FinalExamService(db).catalog("u1", None)["subjects"][0]
    assert free["chapters"] == [{"chapter": 1, "questionCount": 4}]
    assert free["chaptersLocked"] is True
    paid = FinalExamService(db).catalog("paid", None)["subjects"][0]
    assert paid["chaptersLocked"] is False


def test_catalog_shows_only_the_learners_grade(db):
    _exam(db, year=1403, grade=12)
    _exam(db, year=1404, grade=11)
    svc = FinalExamService(db)
    assert [e["year"] for e in svc.catalog("u1", None, 12)["subjects"][0]["exams"]] == [1403]
    assert [e["year"] for e in svc.catalog("u1", None, 11)["subjects"][0]["exams"]] == [1404]
    assert len(svc.catalog("u1", None, None)["subjects"][0]["exams"]) == 2   # no grade on the profile


def test_chapter_drill_draws_only_from_the_learners_grade(db):
    g12 = _exam(db, year=1403, grade=12)
    _exam(db, year=1404, grade=11)
    attempt = FinalExamService(db).start_chapter("paid", "chemistry", 1, grade=12)
    ids = {q.id for q in g12.questions}
    assert {q["id"] for q in attempt["questions"]} <= ids


def test_catalog_filters_by_track(db):
    _exam(db, is_free=True, tracks=("ensani",))
    assert FinalExamService(db).catalog("u1", "riazi") == {"subjects": []}


def test_catalog_shows_last_attempt(db):
    exam = _exam(db, is_free=True)
    svc = FinalExamService(db)
    started = svc.start_exam("u1", exam.id)
    last = svc.catalog("u1", None)["subjects"][0]["exams"][0]["lastAttempt"]
    assert last["id"] == started["id"]


# ---- chapter practice -----------------------------------------------------
def test_chapter_practice_is_402_for_a_free_user_even_with_free_exams(db):
    _exam(db, is_free=True)
    with pytest.raises(APIError) as e:
        FinalExamService(db).start_chapter("u1", "chemistry", 1)
    assert e.value.status_code == 402 and e.value.code == "PLAN_REQUIRED"


def test_empty_chapter_is_404(db):
    _exam(db, is_free=True, chapter=1)
    with pytest.raises(APIError) as e:
        FinalExamService(db).start_chapter("paid", "chemistry", 5)
    assert e.value.code == "CHAPTER_EMPTY"


def test_chapter_practice_never_charges(db):
    _exam(db)
    FinalExamService(db).start_chapter("paid", "chemistry", 1)
    assert _used(db, "paid") == 0


# ---- a subscriber whose quota is spent keeps chapter practice -------------
def _spend_quota(db, svc):
    for y in (1401, 1402):
        svc.start_exam("paid", _exam(db, year=y, subject="physics", chapter=2).id)


def test_spent_quota_still_allows_paid_chapter_practice_without_charging(db):
    svc = FinalExamService(db)
    _spend_quota(db, svc)
    _exam(db, year=1403, chapter=1)          # chemistry, never opened
    before = _used(db, "paid")
    view = svc.start_chapter("paid", "chemistry", 1)
    assert len(view["questions"]) == 2
    assert _used(db, "paid") == before == 2


def test_spent_quota_catalog_leaves_unopened_paid_exam_unlocked(db):
    svc = FinalExamService(db)
    _spend_quota(db, svc)
    _exam(db, year=1403)
    chem = [s for s in svc.catalog("paid", None)["subjects"] if s["subject"] == "chemistry"][0]
    assert chem["exams"][0]["locked"] is False


def test_spent_quota_still_blocks_opening_a_new_paid_exam(db):
    svc = FinalExamService(db)
    _spend_quota(db, svc)
    new = _exam(db, year=1403)
    with pytest.raises(APIError) as e:
        svc.start_exam("paid", new.id)
    assert e.value.code == "QUOTA_EXCEEDED"


# ---- reveal and score -----------------------------------------------------
def test_reveal_waits_for_finish_in_exam_mode(db):
    exam = _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_exam("u1", exam.id)
    qid = a["questions"][0]["id"]
    with pytest.raises(APIError) as e:
        svc.reveal("u1", a["id"], qid)
    assert e.value.code == "EXAM_NOT_FINISHED"
    svc.finish("u1", a["id"])
    answer = svc.reveal("u1", a["id"], qid)
    assert answer["officialAnswerMd"] == "پاسخ 1"
    assert svc.get("u1", a["id"])["questions"][0]["revealed"] is True


def test_chapter_mode_reveals_immediately_and_cannot_finish(db):
    _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_chapter("paid", "chemistry", 1)
    svc.reveal("paid", a["id"], a["questions"][0]["id"])
    with pytest.raises(APIError) as e:
        svc.finish("paid", a["id"])
    assert e.value.code == "NOT_EXAM_MODE"


def test_reveal_of_a_question_outside_the_attempt_is_404(db):
    exam = _exam(db, is_free=True)
    other = _exam(db, is_free=True, year=1402)
    svc = FinalExamService(db)
    a = svc.start_chapter("paid", "chemistry", 1)
    b = svc.start_exam("u1", exam.id)
    svc.finish("u1", b["id"])
    foreign = other.questions[0].id
    with pytest.raises(APIError) as e:
        svc.reveal("u1", b["id"], foreign)
    assert e.value.code == "QUESTION_NOT_IN_ATTEMPT"
    assert a  # chapter attempt unaffected


def test_another_users_attempt_is_404(db):
    exam = _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_exam("u1", exam.id)
    with pytest.raises(APIError) as e:
        svc.get("u2", a["id"])
    assert e.value.code == "ATTEMPT_NOT_FOUND"


def test_scores_need_a_revealed_answer_and_a_valid_step(db):
    _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_chapter("paid", "chemistry", 1)
    q1 = a["questions"][0]["id"]
    with pytest.raises(APIError) as e:
        svc.set_scores("paid", a["id"], {q1: 1.0})
    assert e.value.code == "ANSWER_NOT_REVEALED"
    svc.reveal("paid", a["id"], q1)
    for bad in (1.1, -0.25, 1.5):
        with pytest.raises(APIError) as e:
            svc.set_scores("paid", a["id"], {q1: bad})
        assert e.value.status_code == 422 and e.value.code == "INVALID_SCORE"


def test_total_and_graded_at_follow_the_scores(db):
    _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_chapter("paid", "chemistry", 1)
    q1, q2 = (q["id"] for q in a["questions"])
    for q in (q1, q2):
        svc.reveal("paid", a["id"], q)
    view = svc.set_scores("paid", a["id"], {q1: 0.75})
    assert view["totalScore"] == 0.75 and view["gradedAt"] is None
    view = svc.set_scores("paid", a["id"], {q2: 1.25})
    assert view["totalScore"] == 2.0 and view["gradedAt"] is not None
    assert view["maxTotal"] == 2.5


# ---- Review Focus 4: an attempt is a snapshot ----------------------------
def test_attempt_survives_archive_and_paywall_change(db):
    exam = _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_exam("u1", exam.id)
    exam.status = "archived"
    exam.is_free = False
    db.commit()
    svc.finish("u1", a["id"])
    qid = a["questions"][0]["id"]
    assert svc.reveal("u1", a["id"], qid)["officialAnswerMd"] == "پاسخ 1"
    assert svc.set_scores("u1", a["id"], {qid: 1.25})["totalScore"] == 1.25


# ---- Review Focus 3: figure paths ----------------------------------------
def test_figure_path_rejects_traversal_and_serves_only_known_files(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "FINAL_EXAM_FIGURES_DIR", str(tmp_path))
    exam = _exam(db, is_free=True)
    os.makedirs(tmp_path / exam.id)
    (tmp_path / exam.id / "q1-1.png").write_bytes(b"png")
    (tmp_path / "secret.png").write_bytes(b"secret")
    svc = FinalExamService(db)
    assert svc.figure_path("u1", exam.id, "q1-1.png").endswith("q1-1.png")
    for exam_id, name in [(exam.id, "../secret.png"), (exam.id, "..%2Fsecret.png"),
                          ("..", "secret.png"), (exam.id, "missing.png")]:
        with pytest.raises(APIError) as e:
            svc.figure_path("u1", exam_id, name)
        assert e.value.code == "FIGURE_NOT_FOUND"


def test_figure_of_a_locked_exam_is_hidden(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "FINAL_EXAM_FIGURES_DIR", str(tmp_path))
    exam = _exam(db)
    os.makedirs(tmp_path / exam.id)
    (tmp_path / exam.id / "q1-1.png").write_bytes(b"png")
    with pytest.raises(APIError) as e:
        FinalExamService(db).figure_path("u1", exam.id, "q1-1.png")
    assert e.value.code == "FIGURE_NOT_FOUND"


# ---- chapter drills are a random sample -----------------------------------
def test_chapter_drill_samples_from_every_eligible_question(db, monkeypatch):
    monkeypatch.setattr(settings, "FINAL_EXAM_CHAPTER_MAX_QUESTIONS", 2)
    eligible = set()
    for y in (1401, 1402, 1403):
        eligible |= {q.id for q in _exam(db, is_free=True, year=y, n=2).questions}
    eligible_n = len(eligible)
    assert eligible_n == 6
    view = FinalExamService(db).start_chapter("paid", "chemistry", 1)
    ids = [q["id"] for q in view["questions"]]
    assert len(ids) == 2 and set(ids) <= eligible


def test_chapter_drill_uses_random_sample_and_keeps_list_order(db, monkeypatch):
    import backend.app.services.final_exam_service as mod
    monkeypatch.setattr(settings, "FINAL_EXAM_CHAPTER_MAX_QUESTIONS", 2)
    _exam(db, is_free=True, year=1403, n=5)
    seen = {}

    def fake_sample(population, k):
        seen["n"], seen["k"] = len(population), k
        return [population[3], population[1]]      # deliberately out of order
    monkeypatch.setattr(mod.random, "sample", fake_sample)
    view = FinalExamService(db).start_chapter("paid", "chemistry", 1)
    assert seen == {"n": 5, "k": 2}
    assert [q["label"] for q in view["questions"]] == ["2", "4"]


# ---- free pick (one exam per subject, learner's choice) -------------------
def test_free_user_without_pick_gets_free_pick_available(db):
    exam = _exam(db)
    with pytest.raises(APIError) as e:
        FinalExamService(db).start_exam("u1", exam.id)
    assert e.value.status_code == 409 and e.value.code == "FREE_PICK_AVAILABLE"
    assert e.value.details == {"examId": exam.id, "subject": "chemistry"}


def test_pick_then_open_without_charging(db):
    exam = _exam(db)
    svc = FinalExamService(db)
    assert svc.pick_free("u1", exam.id) == {"subject": "chemistry", "examId": exam.id}
    view = svc.start_exam("u1", exam.id)
    assert len(view["questions"]) == 2
    assert _used(db, "u1") == 0


def test_second_exam_of_same_subject_is_plan_required_after_pick(db):
    a, b = _exam(db, year=1402), _exam(db, year=1403)
    svc = FinalExamService(db)
    svc.pick_free("u1", a.id)
    with pytest.raises(APIError) as e:
        svc.start_exam("u1", b.id)
    assert e.value.status_code == 402 and e.value.code == "PLAN_REQUIRED"


def test_pick_is_per_subject(db):
    chem, phys = _exam(db), _exam(db, subject="physics")
    svc = FinalExamService(db)
    svc.pick_free("u1", chem.id)
    svc.pick_free("u1", phys.id)
    assert svc.start_exam("u1", phys.id)["examId"] == phys.id


def test_picking_twice_same_exam_is_idempotent_other_exam_is_refused(db):
    a, b = _exam(db, year=1402), _exam(db, year=1403)
    svc = FinalExamService(db)
    svc.pick_free("u1", a.id)
    assert svc.pick_free("u1", a.id) == {"subject": "chemistry", "examId": a.id}
    with pytest.raises(APIError) as e:
        svc.pick_free("u1", b.id)
    assert e.value.code == "FREE_PICK_USED" and e.value.details == {"examId": a.id}


# Review Focus 1: a double tap must not create two picks or a 500
def test_concurrent_pick_loser_gets_free_pick_used(db):
    a, b = _exam(db, year=1402), _exam(db, year=1403)
    db.add(FinalExamFreePick(user_id="u1", subject="chemistry", exam_id=a.id))
    db.commit()
    svc = FinalExamService(db)
    svc.repo.free_picks = lambda user_id: {}          # the race: the read saw no pick
    with pytest.raises(APIError) as e:
        svc.pick_free("u1", b.id)
    assert e.value.code == "FREE_PICK_USED"
    assert db.query(FinalExamFreePick).count() == 1


# Review Focus 5
def test_entitled_learner_cannot_free_pick(db):
    exam = _exam(db)
    with pytest.raises(APIError) as e:
        FinalExamService(db).pick_free("paid", exam.id)
    assert e.value.code == "ALREADY_SUBSCRIBED"
    assert db.query(FinalExamFreePick).count() == 0


def test_pick_of_unpublished_exam_is_404(db):
    exam = _exam(db, status="draft")
    with pytest.raises(APIError) as e:
        FinalExamService(db).pick_free("u1", exam.id)
    assert e.value.code == "EXAM_NOT_FOUND"


def test_catalog_shows_pick_state(db):
    a, b = _exam(db, year=1402), _exam(db, year=1403)
    svc = FinalExamService(db)
    s = svc.catalog("u1", None)["subjects"][0]
    assert s["canPickFree"] is True and s["freePickExamId"] is None
    svc.pick_free("u1", a.id)
    s = svc.catalog("u1", None)["subjects"][0]
    assert s["canPickFree"] is False and s["freePickExamId"] == a.id
    by_id = {e["id"]: e for e in s["exams"]}
    assert by_id[a.id]["isFreePick"] is True and by_id[a.id]["locked"] is False
    assert by_id[b.id]["isFreePick"] is False and by_id[b.id]["locked"] is True


def test_catalog_entitled_learner_cannot_pick(db):
    _exam(db)
    s = FinalExamService(db).catalog("paid", None)["subjects"][0]
    assert s["canPickFree"] is False and s["freePickExamId"] is None


# ---- report a mistake --------------------------------------------------------
def _three_learners_on(db, exam):
    svc = FinalExamService(db)
    return svc, [svc.start_exam(u, exam.id) for u in ("u1", "u2", "u3")]


def test_report_is_recorded_once_per_user(db):
    exam = _exam(db, is_free=True)
    svc, (a, *_rest) = _three_learners_on(db, exam)
    qid = a["questions"][0]["id"]
    assert svc.report("u1", a["id"], qid, "text", "  غلط تایپی  ") == {"reported": True, "alreadyReported": False}
    # Review Focus 2: the same learner reporting again is a no-op, not a second vote
    assert svc.report("u1", a["id"], qid, "answer", "") == {"reported": True, "alreadyReported": True}
    assert db.query(FinalExamQuestionReport).count() == 1
    assert db.query(FinalExamQuestionReport).one().note == "غلط تایپی"


def test_three_reports_hide_the_question(db, monkeypatch):
    monkeypatch.setattr(settings, "FINAL_EXAM_REPORT_HIDE_THRESHOLD", 3)
    exam = _exam(db, is_free=True)
    svc, attempts = _three_learners_on(db, exam)
    qid = attempts[0]["questions"][0]["id"]
    for user, a in zip(("u1", "u2"), attempts):
        svc.report(user, a["id"], qid, "text", "")
    assert db.get(FinalExamQuestion, qid).hidden_at is None
    svc.report("u3", attempts[2]["id"], qid, "text", "")
    assert db.get(FinalExamQuestion, qid).hidden_at is not None


def test_report_of_a_question_outside_the_attempt_is_404(db):
    exam, other = _exam(db, is_free=True), _exam(db, is_free=True, year=1402)
    svc = FinalExamService(db)
    a = svc.start_exam("u1", exam.id)
    with pytest.raises(APIError) as e:
        svc.report("u1", a["id"], other.questions[0].id, "text", "")
    assert e.value.code == "QUESTION_NOT_IN_ATTEMPT"


# Review Focus 3: a question hidden mid-attempt must not break the attempt
def test_hidden_question_mid_attempt(db):
    exam = _exam(db, is_free=True)
    svc = FinalExamService(db)
    a = svc.start_exam("u1", exam.id)
    q1, q2 = (q["id"] for q in a["questions"])
    db.get(FinalExamQuestion, q2).hidden_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    view = svc.finish("u1", a["id"])
    hidden = next(q for q in view["questions"] if q["id"] == q2)
    assert hidden["underReview"] is True and hidden["bodyMd"] == "" and hidden["figures"] == []
    assert view["maxTotal"] == 1.25
    for call in (lambda: svc.reveal("u1", a["id"], q2),
                 lambda: svc.set_scores("u1", a["id"], {q2: 0.25})):
        with pytest.raises(APIError) as e:
            call()
        assert e.value.code == "QUESTION_UNDER_REVIEW"
    svc.reveal("u1", a["id"], q1)
    done = svc.set_scores("u1", a["id"], {q1: 1.0})
    assert done["gradedAt"] is not None and done["totalScore"] == 1.0


def test_hidden_question_is_left_out_of_new_attempts_and_counts(db):
    exam = _exam(db, is_free=True, n=3)
    hidden = exam.questions[0]
    hidden.hidden_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    svc = FinalExamService(db)
    assert hidden.id not in [q["id"] for q in svc.start_exam("u1", exam.id)["questions"]]
    assert hidden.id not in [q["id"] for q in svc.start_chapter("paid", "chemistry", 1)["questions"]]
    assert svc.catalog("u1", None)["subjects"][0]["exams"][0]["questionCount"] == 2


# ---- a pick on an archived exam is void -----------------------------------------
def _archive(db, exam):
    exam.status = "archived"
    db.commit()


def test_archived_pick_is_void_for_pick_and_start(db):
    a, b = _exam(db, year=1402), _exam(db, year=1403)
    svc = FinalExamService(db)
    svc.pick_free("u1", a.id)
    _archive(db, a)
    with pytest.raises(APIError) as e:
        svc.start_exam("u1", b.id)
    assert e.value.status_code == 409 and e.value.code == "FREE_PICK_AVAILABLE"
    assert svc.pick_free("u1", b.id) == {"subject": "chemistry", "examId": b.id}
    assert db.query(FinalExamFreePick).count() == 1
    assert svc.start_exam("u1", b.id)["examId"] == b.id
    assert _used(db, "u1") == 0


def test_catalog_treats_an_archived_pick_as_unpicked(db):
    a, b = _exam(db, year=1402), _exam(db, year=1403)
    svc = FinalExamService(db)
    svc.pick_free("u1", a.id)
    _archive(db, a)
    s = svc.catalog("u1", None)["subjects"][0]
    assert s["canPickFree"] is True and s["freePickExamId"] is None
    assert [x["id"] for x in s["exams"]] == [b.id]
    assert s["exams"][0]["isFreePick"] is False and s["exams"][0]["locked"] is True


def test_pick_on_published_exam_of_another_track_is_still_respected(db):
    a = _exam(db, year=1402, tracks=("ensani",))
    _exam(db, year=1403)
    svc = FinalExamService(db)
    svc.pick_free("u1", a.id)
    s = svc.catalog("u1", "riazi")["subjects"][0]
    assert s["canPickFree"] is False and s["freePickExamId"] == a.id


def test_restored_pick_works_again_and_is_idempotent(db):
    a = _exam(db, year=1402)
    svc = FinalExamService(db)
    svc.pick_free("u1", a.id)
    _archive(db, a)
    a.status = "published"
    db.commit()
    assert svc.pick_free("u1", a.id) == {"subject": "chemistry", "examId": a.id}
    assert svc.start_exam("u1", a.id)["examId"] == a.id
    s = svc.catalog("u1", None)["subjects"][0]
    assert s["freePickExamId"] == a.id and s["canPickFree"] is False


def test_learner_can_report_again_after_staff_resolve_the_earlier_report(db):
    from backend.app.services.final_exam_publish import resolve_question_reports
    exam = _exam(db, is_free=True)
    svc, (a, *_rest) = _three_learners_on(db, exam)
    qid = a["questions"][0]["id"]
    assert svc.report("u1", a["id"], qid, "text", "اول")["alreadyReported"] is False
    resolve_question_reports(db, db.get(FinalExamQuestion, qid))
    assert svc.repo.unresolved_report_count(qid) == 0
    assert svc.report("u1", a["id"], qid, "answer", "دوباره") == {"reported": True, "alreadyReported": False}
    assert svc.repo.unresolved_report_count(qid) == 1
    row = db.query(FinalExamQuestionReport).one()
    assert row.reason == "answer" and row.note == "دوباره" and row.resolved_at is None
    # an unresolved report still blocks a duplicate
    assert svc.report("u1", a["id"], qid, "text", "")["alreadyReported"] is True
