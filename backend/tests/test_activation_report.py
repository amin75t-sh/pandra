#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A1 · reference scenario and edge cases for the activation funnel report."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.tutor_voice  # noqa: F401
import backend.app.models.analytics  # noqa: F401
from backend.app.config import settings
from backend.app.models.analytics import AnalyticsEvent
from backend.app.models.auth import User
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.models.tutor_attachment import TutorAttachment
from backend.app.services.analytics import activation_report as ar
from backend.app.services.analytics import events as ev

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)

CUTOFF = datetime(2026, 12, 20, 0, 0, 0)
START = datetime(2026, 11, 1, 0, 0, 0)
END = datetime(2026, 12, 19, 0, 0, 0)
SIGNUP = datetime(2026, 12, 1, 10, 0, 0)


@pytest.fixture
def db(monkeypatch):
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.setattr(settings, "ANALYTICS_TEST_PHONES", "+989000000009")
    s = _Session()
    try:
        yield s
    finally:
        s.close()


def _user(db, uid, *, created_at=SIGNUP, phone=None, admin=False,
          profile=True):
    user = User(id=uid, phone=phone or f"+98912{abs(hash(uid)) % 10**7:07d}",
                created_at=created_at, is_admin=admin)
    if profile:
        user.display_name = "دانش‌آموز"
        user.grade = "یازدهم"
        user.field = "تجربی"
    db.add(user)
    db.commit()
    return user


def _session(db, sid, user_id, created_at=SIGNUP):
    s = TutorSession(id=sid, user_id=user_id, subject="ادبیات", created_at=created_at)
    db.add(s)
    db.commit()
    return s


def _msg(db, sid, author, text, created_at, **kwargs):
    m = TutorMessage(id=kwargs.pop("id", None) or f"m-{sid}-{created_at.timestamp()}-{author}",
                     session_id=sid, author=author, text=text,
                     created_at=created_at, **kwargs)
    db.add(m)
    db.commit()
    return m


def _q(db, sid, at, text="قرابت معنایی چیه؟"):
    return _msg(db, sid, "user", text, at)


def _answer(db, sid, at, text="قرابت معنایی یعنی..."):
    return _msg(db, sid, "ai", text, at, grounding_status="grounded")


def _follow(db, sid, at, text="یه مثال دیگه بزن"):
    return _msg(db, sid, "user", text, at)


def _seed_reference(db):
    """Seven real full-opportunity signups plus the 8th pending user."""
    u1 = _user(db, "u1", profile=False)
    u2 = _user(db, "u2")
    u3 = _user(db, "u3")
    u4 = _user(db, "u4")
    u5 = _user(db, "u5")
    u6 = _user(db, "u6")
    u7 = _user(db, "u7")
    # 1: no session at all
    _ = u1
    # 2: empty session
    _session(db, "s2", u2.id)
    # 3: question without answer
    _session(db, "s3", u3.id)
    _q(db, "s3", SIGNUP + timedelta(minutes=10))
    # 4: answer without continuation
    _session(db, "s4", u4.id)
    _q(db, "s4", SIGNUP + timedelta(minutes=10))
    _answer(db, "s4", SIGNUP + timedelta(minutes=12))
    # 5: continuation message in ANOTHER session must not stick to s5a
    _session(db, "s5a", u5.id)
    _q(db, "s5a", SIGNUP + timedelta(minutes=10))
    _answer(db, "s5a", SIGNUP + timedelta(minutes=12))
    _session(db, "s5b", u5.id, created_at=SIGNUP + timedelta(minutes=30))
    _follow(db, "s5b", SIGNUP + timedelta(minutes=31))
    # 6 and 7: valid continuation in the same session
    for uid, n in ((u6.id, "6"), (u7.id, "7")):
        _session(db, f"s{n}", uid)
        _q(db, f"s{n}", SIGNUP + timedelta(minutes=10))
        _answer(db, f"s{n}", SIGNUP + timedelta(minutes=12))
        _follow(db, f"s{n}", SIGNUP + timedelta(minutes=20))
    # 8: six days old at cutoff — still pending, outside the denominator
    _user(db, "u8", created_at=CUTOFF - timedelta(days=6))
    return {"u1": u1, "u4": u4, "u5": u5, "u6": u6}


def test_reference_scenario_counts_and_main_rate(db):
    _seed_reference(db)
    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    overall = report["overall"]

    assert overall["denominator"] == 7
    assert overall["continued"] == 2
    assert overall["main_rate_pct"] == round(2 / 7 * 100, 2)
    groups = {name: row["count"] for name, row in overall["groups"].items()}
    assert groups == {
        "no_session": 1,
        "session_no_question": 1,
        "question_no_answer": 1,
        "answered_no_continuation": 2,
        "continued": 2,
        "unknown": 0,
    }
    # The five known groups hold exactly the reference expectation (1,1,1,2,2).
    assert [groups[n] for n in ar.GROUPS[:5]] == [1, 1, 1, 2, 2]
    assert sum(groups.values()) == overall["denominator"]
    assert report["pending"]["denominator"] == 1
    assert report["pending"]["main_rate_pct_preliminary"] == 0.0
    assert report["meta"]["sixty_percent_claim"] == "گزارش‌شده و تأییدنشده"


def test_funnel_rates_and_weekly_groups(db):
    _seed_reference(db)
    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    funnel = {row["step"]: row for row in report["overall"]["funnel"]}
    assert funnel["session_created"]["users"] == 6
    assert funnel["question_sent"]["users"] == 5
    assert funnel["real_answer"]["users"] == 4
    assert funnel["continuation"]["users"] == 2
    assert funnel["session_created"]["drop_from_prev_pp"] is None
    assert funnel["continuation"]["drop_from_prev_pp"] == round(2 / 7 * 100, 2)
    assert sum(w["denominator"] for w in report["weekly"]) == 7
    assert sum(w["continued"] for w in report["weekly"]) == 2


def test_duplicate_retry_does_not_raise_the_rate(db):
    _user(db, "dup")
    _session(db, "sdup", "dup")
    _q(db, "sdup", SIGNUP + timedelta(minutes=1), "قرابت معنایی چیه؟")
    _answer(db, "sdup", SIGNUP + timedelta(minutes=2))
    # A retry with the same text (even after an error event) is a duplicate.
    ev.record_event(db, "dup", "send_error", session_id="sdup",
                    occurred_at=SIGNUP + timedelta(minutes=3), commit=True)
    _q(db, "sdup", SIGNUP + timedelta(minutes=4), "قرابت معنایی چیه؟")
    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    groups = {k: v["count"] for k, v in report["overall"]["groups"].items()}
    assert groups["answered_no_continuation"] == 1
    assert groups["continued"] == 0
    assert report["overall"]["main_rate_pct"] == 0.0


def test_ack_and_satisfaction_are_not_continuation(db):
    _user(db, "ack")
    _session(db, "sack", "ack")
    _q(db, "sack", SIGNUP + timedelta(minutes=1))
    _answer(db, "sack", SIGNUP + timedelta(minutes=2))
    _follow(db, "sack", SIGNUP + timedelta(minutes=3), "جوابم رو گرفتم")
    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    assert report["overall"]["groups"]["continued"]["count"] == 0
    assert report["overall"]["groups"]["answered_no_continuation"]["count"] == 1


def test_image_correction_is_not_a_school_message(db):
    _user(db, "img")
    _session(db, "simg", "img")
    question = _msg(db, "simg", "user", "", SIGNUP + timedelta(minutes=1))
    db.add(TutorAttachment(user_id="img", message_id=question.id, mime="image/jpeg",
                           bytes=100, width=10, height=10, sha256="x" * 64))
    db.commit()
    _msg(db, "simg", "ai", "این عکس را درست خواندم؟", SIGNUP + timedelta(minutes=2),
         image_reading_status="pending")
    # The student corrects the reading — not a school follow-up.
    _follow(db, "simg", SIGNUP + timedelta(minutes=3), "متن درست: قرابت معنایی")
    _answer(db, "simg", SIGNUP + timedelta(minutes=4))
    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    groups = {k: v["count"] for k, v in report["overall"]["groups"].items()}
    assert groups["answered_no_continuation"] == 1
    assert groups["continued"] == 0


def test_boundary_at_168_hours_is_exclusive(db):
    _user(db, "edge")
    _session(db, "sedge", "edge")
    _q(db, "sedge", SIGNUP + timedelta(hours=1))
    _answer(db, "sedge", SIGNUP + timedelta(hours=2))
    _follow(db, "sedge", SIGNUP + ar.OPPORTUNITY)   # exactly 168h → outside
    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    assert report["overall"]["groups"]["continued"]["count"] == 0
    assert report["overall"]["groups"]["answered_no_continuation"]["count"] == 1


def test_just_inside_boundary_counts(db):
    _user(db, "edge2")
    _session(db, "sedge2", "edge2")
    _q(db, "sedge2", SIGNUP + timedelta(hours=1))
    _answer(db, "sedge2", SIGNUP + timedelta(hours=2))
    _follow(db, "sedge2", SIGNUP + ar.OPPORTUNITY - timedelta(seconds=1))
    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    assert report["overall"]["groups"]["continued"]["count"] == 1


def test_unknown_sample_and_test_account_accounting(db):
    _seed_reference(db)
    # Unknown: a session whose messages share the exact same instant, so the
    # question/answer order cannot be established reliably.
    _user(db, "unk")
    _session(db, "sunk", "unk")
    same = SIGNUP + timedelta(minutes=5)
    _q(db, "sunk", same)
    _answer(db, "sunk", same)
    # Documented test account and admin are excluded from the denominator.
    _user(db, "tst", phone="+989000000009")
    _user(db, "adm", admin=True)

    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    overall = report["overall"]
    assert overall["denominator"] == 8
    assert overall["groups"]["unknown"]["count"] == 1
    assert report["meta"]["excluded_test_accounts"] == 1
    assert report["meta"]["excluded_admins"] == 1
    assert sum(row["count"] for row in overall["groups"].values()) == 8
    assert report["meta"]["unknown_count"] == 1
    assert report["meta"]["unknown_share_pct"] == 12.5
    assert overall["unknown_samples"]
    assert all("user_key" in s and "phone" not in s for s in overall["unknown_samples"])


def test_pending_signup_is_reported_separately(db):
    _seed_reference(db)
    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    assert report["overall"]["denominator"] == 7
    assert report["pending"]["denominator"] == 1
    assert report["meta"]["pending_cohort"] == 1


def test_wrong_status_and_empty_ai_do_not_count_as_answer(db):
    _user(db, "noreal")
    _session(db, "snoreal", "noreal")
    _q(db, "snoreal", SIGNUP + timedelta(minutes=1))
    _msg(db, "snoreal", "ai", "در کتاب پیدا نشد", SIGNUP + timedelta(minutes=2),
         grounding_status="insufficient")
    _msg(db, "snoreal", "ai", "  ", SIGNUP + timedelta(minutes=3),
         grounding_status="grounded")
    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    assert report["overall"]["groups"]["question_no_answer"]["count"] == 1


def test_profile_breakdown_and_groups_sum(db):
    _seed_reference(db)
    report = ar.build_activation_report(
        db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    profile = report["overall"]["breakdowns"]["profile"]
    assert profile["incomplete"]["denominator"] == 1   # u1 had no profile
    assert profile["complete"]["denominator"] == 6
    for bucket in profile.values():
        assert sum(bucket["groups"].values()) == bucket["denominator"]


def test_report_is_read_only(db):
    _seed_reference(db)
    before_users = db.query(User).count()
    before_msgs = db.query(TutorMessage).count()
    ar.build_activation_report(db, START, END, data_cutoff=CUTOFF, generated_at=CUTOFF)
    assert db.query(User).count() == before_users
    assert db.query(TutorMessage).count() == before_msgs
    assert db.query(AnalyticsEvent).count() == 0


def test_event_recording_filters_pii_and_dedupes_display_witness(db):
    _user(db, "ev1")
    first = ev.record_event(
        db, "ev1", "answer_completed", session_id="s1", message_id="m1",
        meta={"has_image": True, "question_text": "سؤال کامل",
              "phone": "+989120000001"}, commit=True)
    assert first is not None
    assert first.meta == {"has_image": True}
    # Stored answer without a display witness is NOT "seen".
    assert ev.event_count(db, "ev1", "answer_display_completed") == 0

    a = ev.record_display_witness(db, "ev1", "m1", "completed")
    b = ev.record_display_witness(db, "ev1", "m1", "completed")
    assert a is not None and b is None      # streaming chunks / reload: one row
    assert ev.event_count(db, "ev1", "answer_display_completed") == 1
    row = db.query(AnalyticsEvent).filter_by(event_type="answer_display_completed").one()
    assert row.message_id == "m1"
    assert row.user_key == ev.pseudonym("ev1")
    assert "ev1" not in row.user_key and row.event_id


def test_event_unknown_type_is_rejected(db):
    _user(db, "ev2")
    with pytest.raises(ValueError):
        ev.record_event(db, "ev2", "not_a_real_event", commit=True)
