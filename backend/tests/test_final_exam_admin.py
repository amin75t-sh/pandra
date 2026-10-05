# backend/tests/test_final_exam_admin.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What staff can and cannot do to an exam: publish only a fully reviewed one,
never delete one learners took, and only from the CURRICULUM tier."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.admin.final_exam_preview import render_exam_preview
from backend.app.admin.roles import Role, Tier, can_read, can_write
from backend.app.admin.views import FinalExamQuestionView, FinalExamView, build_views
from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
from backend.app.models.final_exam import FinalExam, FinalExamQuestion
from backend.app.services.final_exam_publish import (
    PublishError, archive_exam, ensure_deletable, publish_exam,
    published_exam_edit_errors, published_question_edit_errors)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _exam(db, *, scores=(10.0, 10.0), status="draft", review="approved", answer="پاسخ"):
    exam = FinalExam(subject="chemistry", title_fa="شیمی ۳", tracks=["riazi", "tajrobi"],
                     session_label="خرداد ۱۴۰۳", year=1403, status=status)
    for i, s in enumerate(scores):
        exam.questions.append(FinalExamQuestion(
            position=i + 1, label=str(i + 1), body_md="سؤال", max_score=s,
            official_answer_md=answer, review_status=review))
    db.add(exam)
    db.commit()
    return exam


def test_publish_happy_path(db):
    exam = _exam(db)
    publish_exam(db, exam)
    assert exam.status == "published"


@pytest.mark.parametrize("kwargs,needle", [
    ({"review": "draft"}, "تأیید نشده"),
    ({"scores": (10.0, 9.75)}, "جمع بارم"),
    ({"answer": "  "}, "پاسخ رسمی"),
    ({"scores": ()}, "هیچ سؤالی"),
    ({"status": "published"}, "پیش‌نویس"),
])
def test_publish_refuses_an_incomplete_exam(db, kwargs, needle):
    exam = _exam(db, **kwargs)
    with pytest.raises(PublishError) as e:
        publish_exam(db, exam)
    assert needle in str(e.value)


def test_a_second_published_copy_of_the_same_paper_is_refused(db):
    publish_exam(db, _exam(db))
    with pytest.raises(PublishError) as e:
        publish_exam(db, _exam(db))
    assert "بایگانی" in str(e.value)


def test_archive_only_from_published(db):
    exam = _exam(db)
    with pytest.raises(PublishError):
        archive_exam(db, exam)
    publish_exam(db, exam)
    archive_exam(db, exam)
    assert exam.status == "archived"


def test_only_drafts_are_deletable(db):
    ensure_deletable([_exam(db)])
    with pytest.raises(PublishError):
        ensure_deletable([_exam(db, status="published")])


def test_curriculum_tier_is_owner_and_content_only():
    assert can_write(Role.OWNER, Tier.CURRICULUM) is True
    assert can_write(Role.CONTENT, Tier.CURRICULUM) is True
    assert can_read(Role.CONTENT, Tier.CURRICULUM) is True
    assert can_read(Role.SUPPORT, Tier.CURRICULUM) is False
    assert can_read(Role.QUALITY, Tier.CURRICULUM) is False


def test_views_are_registered_on_the_curriculum_tier():
    def flat(items):
        for v in items:
            yield from (flat(v.views) if hasattr(v, "views") else [v])
    views = list(flat(build_views()))
    exam_views = [v for v in views if isinstance(v, (FinalExamView, FinalExamQuestionView))]
    assert len(exam_views) == 2
    assert all(v.tier == Tier.CURRICULUM for v in exam_views)


def test_preview_embeds_content_safely(db):
    exam = _exam(db)
    exam.questions[0].body_md = "خطر </script><script>alert(1)</script> $x^2$"
    html = render_exam_preview(exam, exam.questions)
    assert "</script><script>alert(1)" not in html
    assert "x^2" in html
    assert "شیمی ۳" in html


def test_preview_escapes_non_markdown_fields(db):
    exam = _exam(db)
    q = exam.questions[0]
    q.label = "<img src=x onerror=alert(1)>"
    q.textbook_refs = [{"book": "<b>x</b>", "page": 1}]
    html = render_exam_preview(exam, exam.questions)
    assert "<img src=x onerror" not in html
    assert "<b>x</b>" not in html
    assert "esc(" in html


def test_preview_json_never_contains_raw_lt(db):
    exam = _exam(db)
    exam.questions[0].body_md = "a <!--<script> b"
    html = render_exam_preview(exam, exam.questions)
    assert "<!--<script>" not in html


def test_draft_exam_edit_is_free(db):
    exam = _exam(db)
    assert published_exam_edit_errors(exam, {"session_label": "x", "total_score": 5}) == {}


def test_published_exam_core_fields_are_frozen(db):
    exam = _exam(db, status="published")
    errs = published_exam_edit_errors(exam, {
        "session_label": "دی", "total_score": "19", "tracks": '["riazi"]', "title_fa": "جدید"})
    assert set(errs) == {"session_label", "total_score", "tracks"}


def test_published_exam_same_values_pass(db):
    exam = _exam(db, status="published")
    data = {"session_label": exam.session_label, "total_score": "20.0",
            "tracks": ["tajrobi", "riazi"], "subject": exam.subject, "grade": exam.grade}
    assert published_exam_edit_errors(exam, data) == {}


def test_published_question_score_and_review_frozen(db):
    exam = _exam(db, status="published")
    q = exam.questions[0]
    assert set(published_question_edit_errors(q, exam, {"max_score": "5"})) == {"max_score"}
    assert set(published_question_edit_errors(q, exam, {"review_status": "draft"})) == {"review_status"}
    assert published_question_edit_errors(q, exam, {"max_score": "10", "review_status": "approved"}) == {}


def test_published_question_text_fix_allowed_and_draft_free(db):
    exam = _exam(db, status="published")
    q = exam.questions[0]
    assert published_question_edit_errors(q, exam, {"body_md": "new"}) == {}
    d = _exam(db)
    assert published_question_edit_errors(d.questions[0], d, {"max_score": "1"}) == {}
