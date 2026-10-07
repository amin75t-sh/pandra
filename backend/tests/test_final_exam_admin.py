# backend/tests/test_final_exam_admin.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What staff can and cannot do to an exam: publish only a fully reviewed one,
never delete one learners took, and only from the CURRICULUM tier."""
import json
import random
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.admin.final_exam_preview import render_exam_preview
from backend.app.admin.roles import Role, Tier, can_read, can_write
from backend.app.admin.views import (
    FinalExamQuestionView, FinalExamReportView, FinalExamView, build_views)
from backend.app.database import Base
import backend.app.models.auth  # noqa: F401
from backend.app.models.final_exam import FinalExam, FinalExamQuestion, FinalExamQuestionReport
from backend.app.services.final_exam_publish import (
    FULL_REVIEW_SUBJECTS, PublishError, archive_exam, draw_review_sample, full_review_ids, ensure_deletable, exam_field_errors, publish_exam,
    published_exam_edit_errors, published_question_edit_errors, question_field_errors,
    resolve_question_reports, restore_exam)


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
    exam.review_sample = [q.id for q in exam.questions]   # sample drawn: reach the other rules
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
    exam_views = [v for v in views if isinstance(v, (FinalExamView, FinalExamQuestionView, FinalExamReportView))]
    assert len(exam_views) == 3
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


# ---- field validators ---------------------------------------------------

_GOOD_REF = {"book": "شیمی ۳", "grade": 12, "chapter": 1, "page": 4}


@pytest.mark.parametrize("refs", [
    [{"page": 4}], [{**_GOOD_REF, "page": True}], "not json", {"book": "x"}, [5], "[{\"page\": 4}]",
])
def test_question_validator_rejects_bad_refs(refs):
    assert "textbook_refs" in question_field_errors({"textbook_refs": refs})


@pytest.mark.parametrize("refs", [[], [_GOOD_REF], json.dumps([_GOOD_REF]), "", None])
def test_question_validator_accepts_good_refs(refs):
    assert question_field_errors({"textbook_refs": refs}) == {}


def test_question_validator_keeps_the_score_rule():
    assert "max_score" in question_field_errors({"max_score": 1.1})
    assert question_field_errors({"max_score": 1.25}) == {}


@pytest.mark.parametrize("tracks", [[1], ["Riazi"], [], "[]", "not json", "[1]", None])
def test_exam_validator_rejects_bad_tracks(tracks):
    assert "tracks" in exam_field_errors({"tracks": tracks})


@pytest.mark.parametrize("tracks", [["riazi"], ["riazi", "tajrobi"], '["common"]'])
def test_exam_validator_accepts_good_tracks(tracks):
    assert exam_field_errors({"tracks": tracks}) == {}


@pytest.mark.parametrize("value", [0, -5, True, 1.5, "x", None])
def test_exam_validator_rejects_bad_duration(value):
    assert "duration_minutes" in exam_field_errors({"duration_minutes": value})


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), True, "x", None])
def test_exam_validator_rejects_bad_total_score(value):
    assert "total_score" in exam_field_errors({"total_score": value})


def test_exam_validator_accepts_good_numbers_and_ignores_absent_fields():
    assert exam_field_errors({"duration_minutes": 90, "total_score": 20.0}) == {}
    assert exam_field_errors({}) == {}


def test_publish_refuses_a_question_with_invalid_stored_refs(db):
    exam = _exam(db)
    exam.questions[0].textbook_refs = [{"page": 4}]
    db.commit()
    with pytest.raises(PublishError) as e:
        publish_exam(db, exam)
    assert "ارجاع" in str(e.value)
    assert exam.status == "draft"


@pytest.mark.parametrize("field,value", [
    ("tracks", ["Riazi"]), ("tracks", []), ("duration_minutes", 0), ("total_score", 0.0),
])
def test_publish_refuses_invalid_exam_fields(db, field, value):
    exam = _exam(db)
    setattr(exam, field, value)
    db.commit()
    with pytest.raises(PublishError):
        publish_exam(db, exam)
    assert exam.status == "draft"


# ---- restore ------------------------------------------------------------

def test_restore_brings_an_archived_exam_back(db):
    exam = _exam(db)
    publish_exam(db, exam)
    archive_exam(db, exam)
    restore_exam(db, exam)
    assert exam.status == "published"


@pytest.mark.parametrize("status", ["draft", "published"])
def test_restore_refuses_non_archived(db, status):
    exam = _exam(db, status=status)
    with pytest.raises(PublishError):
        restore_exam(db, exam)
    assert exam.status == status


def test_restore_refused_when_another_published_copy_exists(db):
    old = _exam(db)
    publish_exam(db, old)
    archive_exam(db, old)
    publish_exam(db, _exam(db))
    with pytest.raises(PublishError) as e:
        restore_exam(db, old)
    assert "بایگانی" in str(e.value)
    assert old.status == "archived"


def test_views_call_the_shared_validators():
    import asyncio
    from starlette_admin.exceptions import FormValidationError
    assert "restore" in FinalExamView.actions
    exam_view = FinalExamView(FinalExam)
    q_view = FinalExamQuestionView(FinalExamQuestion)
    with pytest.raises(FormValidationError):
        asyncio.run(exam_view.validate(None, {"tracks": ["Riazi"]}))
    with pytest.raises(FormValidationError):
        asyncio.run(q_view.validate(None, {"textbook_refs": [{"page": 4}]}))


def _embedded(html):
    start = html.index('<script id="data" type="application/json">') + len(
        '<script id="data" type="application/json">')
    return json.loads(html[start:html.index("</script>", start)].replace("\\u003c", "<"))


def test_preview_extracts_math_before_markdown_and_drops_auto_render(db):
    exam = _exam(db)
    html = render_exam_preview(exam, exam.questions)
    assert "renderMathInElement" not in html
    assert "auto-render" not in html
    assert "katex.renderToString" in html
    assert "throwOnError: false" in html
    assert "@@MATH" in html
    assert html.index("katex.renderToString") < html.index("marked.parse(text)")
    assert 'crossorigin="anonymous"' in html and "integrity=\"sha384-" in html
    assert "KaTeX/0.18.4/" in html


def test_preview_keeps_tex_escapes_intact_in_the_embedded_json(db):
    exam = _exam(db)
    body = r"نسبت $a\%b$ و \~ و $$x_1 * y_2$$"
    exam.questions[0].body_md = body
    html = render_exam_preview(exam, exam.questions)
    assert _embedded(html)[0]["body"] == body


def _exam_n(db, n=10, *, subject="chemistry", warnings=(), approved=()):
    exam = FinalExam(subject=subject, title_fa="شیمی ۳", tracks=["riazi"], session_label="دی ۱۴۰۳",
                     year=1403, status="draft", total_score=float(n), ingest_warnings=list(warnings))
    for i in range(n):
        exam.questions.append(FinalExamQuestion(
            position=i + 1, label=str(i + 1), body_md="سؤال", max_score=1.0,
            official_answer_md="پاسخ", review_status="approved" if str(i + 1) in approved else "draft"))
    db.add(exam)
    db.commit()
    return exam


def test_full_review_is_everything_for_language_subjects(db):
    assert FULL_REVIEW_SUBJECTS == {"farsi", "arabic", "english"}
    exam = _exam_n(db, 4, subject="arabic")
    assert full_review_ids(exam) == {q.id for q in exam.questions}


def test_full_review_follows_question_warnings(db):
    exam = _exam_n(db, 4, warnings=["سؤال 2: بارم خوانده نشد.", "پاسخ 3: سؤالی با این شماره پیدا نشد.",
                                    "جمع بارم‌ها 19 است، نه 20."])
    labels = {q.label for q in exam.questions if q.id in full_review_ids(exam)}
    assert labels == {"2", "3"}


# Review Focus 4
def test_page_level_warning_means_full_review_of_everything(db):
    exam = _exam_n(db, 4, warnings=["فایل سؤال صفحهٔ 4: خوانده نشد (vision reply is not JSON)."])
    assert full_review_ids(exam) == {q.id for q in exam.questions}


def test_sample_size_is_20_percent_min_3_of_the_rest(db):
    exam = _exam_n(db, 20, warnings=["سؤال 1: بارم خوانده نشد."])
    sample = draw_review_sample(exam, random.Random(1))
    full = full_review_ids(exam)
    assert len(sample) == 4 and not (set(sample) & full)        # ceil(0.2 * 19) = 4
    small = _exam_n(db, 2)
    assert len(draw_review_sample(small, random.Random(1))) == 2  # capped at what exists


def test_publish_with_light_review(db):
    exam = _exam_n(db, 10, warnings=["سؤال 1: بارم خوانده نشد."])
    with pytest.raises(PublishError) as e:
        publish_exam(db, exam)
    assert "نمونهٔ تصادفی" in str(e.value)
    exam.review_sample = draw_review_sample(exam, random.Random(2))
    db.commit()
    with pytest.raises(PublishError):
        publish_exam(db, exam)                                     # sample + Q1 not approved yet
    for q in exam.questions:
        if q.label == "1" or q.id in exam.review_sample:
            q.review_status = "approved"
    db.commit()
    publish_exam(db, exam)                                         # the other 6 stay draft
    assert exam.status == "published"


def test_fully_approved_exam_needs_no_sample(db):
    exam = _exam_n(db, 4, approved={"1", "2", "3", "4"})
    publish_exam(db, exam)
    assert exam.status == "published"


def test_resolve_question_reports_unhides(db):
    exam = _exam_n(db, 2)
    q = exam.questions[0]
    q.hidden_at = datetime(2026, 10, 7)
    db.add_all([FinalExamQuestionReport(question_id=q.id, user_id=f"u{i}", reason="text")
                for i in range(3)])
    db.commit()
    assert resolve_question_reports(db, q) == 3
    assert q.hidden_at is None
    assert all(r.resolved_at is not None for r in db.query(FinalExamQuestionReport))


def test_question_scoped_page_number_warning_marks_only_that_question(db):
    exam = _exam_n(db, 4, warnings=["سؤال 3: شمارهٔ صفحهٔ چاپی این کتاب معلوم نیست؛ ارجاع صفحه ساخته نشد."])
    assert {q.label for q in exam.questions if q.id in full_review_ids(exam)} == {"3"}


def test_guide_file_page_warning_still_means_full_review(db):
    exam = _exam_n(db, 4, warnings=["فایل راهنما صفحهٔ 2: خوانده نشد (x)."])
    assert full_review_ids(exam) == {q.id for q in exam.questions}


def test_bare_file_page_warning_still_means_full_review(db):
    exam = _exam_n(db, 4, warnings=["فایل صفحهٔ 1: خوانده نشد (x)."])
    assert full_review_ids(exam) == {q.id for q in exam.questions}



def test_report_view_hides_learner_identity():
    names = [f if isinstance(f, str) else f.name for f in FinalExamReportView.fields]
    assert "user_id" not in names and "user" not in names
