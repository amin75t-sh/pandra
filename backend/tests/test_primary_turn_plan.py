#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Turn Plan executors: structured slots -> deterministic primary handlers."""
from types import SimpleNamespace

from ai.primary.outline import outline_rows_for_plan
from backend.app.services.primary.tutor import Answer, PrimaryTutor


def _scope():
    return SimpleNamespace(book_id="primary_1405_303", grade="3",
                           subject_id="farsi", release_id="rel")


def _outline():
    return {
        "book_id": "primary_1405_303",
        "chapters": [
            {"chapter_id": "ch1", "title": "فصل ۱: محله‌ی ما",
             "from_pdf": 4, "to_pdf": 20, "from_printed": 2, "to_printed": 18,
             "lessons": [
                 {"lesson_id": "ls1", "title": "درس ۱: محله‌ی ما",
                  "from_pdf": 5, "to_pdf": 10, "from_printed": 3, "to_printed": 8},
                 {"lesson_id": "ls2", "title": "درس ۲: زنگ علوم",
                  "from_pdf": 11, "to_pdf": 16, "from_printed": 9, "to_printed": 14},
             ]},
            {"chapter_id": "ch2", "title": "فصل ۲: دوستان ما",
             "from_pdf": 21, "to_pdf": 40, "from_printed": 19, "to_printed": 38,
             "lessons": [
                 {"lesson_id": "ls3", "title": "درس ۳: ایران من",
                  "from_pdf": 22, "to_pdf": 30, "from_printed": 20, "to_printed": 28},
             ]},
        ],
        "lessons": [
            {"lesson_id": "ls1", "title": "درس ۱: محله‌ی ما",
             "from_pdf": 5, "to_pdf": 10, "from_printed": 3, "to_printed": 8},
            {"lesson_id": "ls2", "title": "درس ۲: زنگ علوم",
             "from_pdf": 11, "to_pdf": 16, "from_printed": 9, "to_printed": 14},
            {"lesson_id": "ls3", "title": "درس ۳: ایران من",
             "from_pdf": 22, "to_pdf": 30, "from_printed": 20, "to_printed": 28},
        ],
    }


def test_outline_rows_for_plan_slices_lessons_chapters_and_ranges():
    outline, scope = _outline(), _scope()

    whole = outline_rows_for_plan(outline, scope, {"source_kind": "book"})
    assert len(whole) == 2 and "فصل ۱" in whole[0]["raw_text"]

    one = outline_rows_for_plan(
        outline, scope, {"source_kind": "lesson", "source_number": 2})
    assert len(one) == 1 and "درس ۲" in one[0]["raw_text"]

    rng = outline_rows_for_plan(
        outline, scope, {"source_kind": "lesson", "range_from": 1, "range_to": 3})
    assert [r["unit_id"] for r in rng] == [
        "outline:primary_1405_303:ls1", "outline:primary_1405_303:ls2",
        "outline:primary_1405_303:ls3"]

    chapter = outline_rows_for_plan(
        outline, scope, {"source_kind": "chapter", "source_number": 1})
    assert len(chapter) == 1 and "درس ۲: زنگ علوم" in chapter[0]["raw_text"]

    assert outline_rows_for_plan(
        outline, scope, {"source_kind": "lesson", "source_number": 9}) == []


def test_book_overview_reply_returns_grounded_outline_text(monkeypatch):
    import ai.primary.outline as outline_mod

    monkeypatch.setattr(outline_mod, "outline_for_book", lambda rel, bid: _outline())
    tutor = PrimaryTutor()
    ans = tutor.book_overview_reply(
        _scope(), {"source_kind": "book"})
    assert isinstance(ans, Answer)
    assert ans.grounding_status == "grounded" and ans.billable
    assert "کتاب «فارسی» پایهٔ سوم" in ans.text
    assert "فصل ۱: محله‌ی ما" in ans.text
    assert ans.evidence["sources"][0]["source_kind"] == "outline"
    assert ans.evidence["sources"][0]["page_start"] == 2

    single = tutor.book_overview_reply(
        _scope(), {"source_kind": "lesson", "range_from": 1, "range_to": 2})
    assert "درس ۱" in single.text and "درس ۲" in single.text
    assert "درس ۳" not in single.text


def test_book_overview_reply_missing_outline_falls_back_to_content(monkeypatch):
    import ai.primary.outline as outline_mod

    monkeypatch.setattr(outline_mod, "outline_for_book", lambda rel, bid: {})
    ans = PrimaryTutor().book_overview_reply(_scope(), {"source_kind": "book"})
    assert ans is None


def test_outline_rows_for_plan_falls_back_across_chapter_and_lesson_kinds():
    lessons_only = {
        "book_id": "primary_1405_306",
        "chapters": [],
        "lessons": [{"lesson_id": "ls1", "title": "درس ۱: زنگ علوم",
                     "from_pdf": 5, "to_pdf": 10,
                     "from_printed": 5, "to_printed": 9}],
    }
    scope = SimpleNamespace(book_id="primary_1405_306", grade="3",
                            subject_id="science", release_id="rel")
    rows = outline_rows_for_plan(
        lessons_only, scope, {"source_kind": "chapter", "source_number": 1})
    assert len(rows) == 1 and "زنگ علوم" in rows[0]["raw_text"]

    chapters_only = {
        "book_id": "primary_1405_305",
        "chapters": [{"chapter_id": "ch1", "title": "فصل ۱: الگوها",
                      "from_pdf": 7, "to_pdf": 24,
                      "from_printed": 7, "to_printed": 24, "lessons": []}],
        "lessons": [],
    }
    rows2 = outline_rows_for_plan(
        chapters_only, scope, {"source_kind": "lesson", "source_number": 1})
    assert len(rows2) == 1 and "الگوها" in rows2[0]["raw_text"]


# ---- Task 3: quiz sources & comprehension questions ------------------------

def test_quiz_sources_uses_canonical_queries_from_plan_slots():
    calls = []

    def fake_search(scope, text):
        calls.append(text)
        return SimpleNamespace(action="answer", hits=[object()], context=[])

    tutor = PrimaryTutor()
    tutor._search = fake_search
    tutor._sources_from_result = (
        lambda result, scope, release=None: [{"chunk_id": f"c:{calls[-1]}"}])
    scope = _scope()

    sources = tutor.quiz_sources(
        scope, {"source_kind": "lesson", "range_from": 1, "range_to": 2})
    assert calls == ["درس 1", "درس 2"]
    assert [s["chunk_id"] for s in sources] == ["c:درس 1", "c:درس 2"]

    calls.clear()
    assert tutor.quiz_sources(scope, {"source_kind": "topic", "topic": "کسر"}) == []
    assert calls == []

    assert tutor.quiz_sources(
        scope, {"source_kind": "chapter", "source_number": 2}
    ) == [{"chunk_id": "c:فصل 2"}]


class _Provider:
    def __init__(self, reply="", exc=None):
        self.reply, self.exc, self.messages = reply, exc, None

    def generate(self, messages):
        self.messages = messages
        if self.exc:
            raise self.exc
        return self.reply


def test_comprehension_questions_reply_is_grounded_and_counted():
    sources = [{"chunk_id": "c1", "page_start": 5, "section_title": "درس ۱",
                "content": "محله‌ی ما متن درس است."}]
    provider = _Provider("۱) امید در کجا زندگی می‌کند؟\n۲) مشکل امید چیست؟")
    ans = PrimaryTutor(provider=provider).comprehension_questions_reply(
        _scope(), sources, 2, topic="درس اول")
    assert isinstance(ans, Answer)
    assert ans.grounding_status == "grounded" and ans.billable
    assert "امید" in ans.text
    assert "دقیقاً 2" in provider.messages[1]["content"]
    assert "درس اول" in provider.messages[0]["content"]
    assert ans.evidence["sources"][0]["chunk_id"] == "c1"

    empty = PrimaryTutor(provider=provider).comprehension_questions_reply(
        _scope(), [], 3)
    assert empty.grounding_status == "quiz_unavailable"
    assert "منبع کافی" in empty.text and not empty.billable

    failing = PrimaryTutor(provider=_Provider(exc=RuntimeError("boom"))
                           ).comprehension_questions_reply(_scope(), sources, 2)
    assert failing.grounding_status == "quiz_unavailable"


def test_dispatch_quiz_reply_uses_plan_slots():
    from backend.app.services import tutor_dispatch as D

    scope = SimpleNamespace(grade="3", book_id="b", subject_id="farsi",
                            release_id="r")
    session = SimpleNamespace(id="s1", subject="فارسی", subject_en="farsi",
                              primary_scope={"grade": "3"})
    user = SimpleNamespace(id="u1", grade="سوم")
    calls = []

    class Tutor:
        def quiz_sources(self, scope, plan):
            calls.append(("sources", plan.get("source_kind")))
            return [{"chunk_id": "c1", "page_start": 5, "content": "x"}]

        def quiz_reply(self, scope, sources, difficulty="medium", topic=""):
            calls.append(("quiz", len(sources), difficulty, topic))
            return Answer(
                text="حاصل ۲+۲ چند است؟", grounding_status="quiz",
                evidence={"sources": sources},
                answer_meta={"grounding_status": "quiz"},
                quiz={"question": "q", "options": ["۱", "۲", "۳", "۴"],
                      "correct_index": 1, "status": "asked",
                      "selected_index": None})

        def comprehension_questions_reply(self, scope, sources, count, topic=""):
            calls.append(("comp", len(sources), count, topic))
            return Answer(text="۱) الف\n۲) ب", grounding_status="grounded",
                          evidence={"sources": sources},
                          answer_meta={"grounding_status": "grounded"})

    tutor = Tutor()

    class Svc:
        def _primary_scope_for_session(self, user, session):
            return scope

        def _make_primary_tutor(self, scope, learning_enabled=False):
            return tutor

        def _quiz_context(self, session_id):
            raise AssertionError("structured sources must not read old context")

    svc = Svc()
    mcq = D._quiz_reply(svc, user, session, {
        "intent": "quiz_request", "source_kind": "lesson",
        "source_number": 1, "topic": "درس اول", "difficulty": "hard"})
    assert mcq["grounding_status"] == "quiz" and mcq["quiz"]["options"]

    comp = D._quiz_reply(svc, user, session, {
        "intent": "quiz_request", "source_kind": "lesson",
        "range_from": 1, "range_to": 3, "count": 3, "topic": "درس اول"})
    assert comp["text"].startswith("۱)") and "quiz" not in comp
    assert calls == [
        ("sources", "lesson"), ("quiz", 1, "hard", "درس اول"),
        ("sources", "lesson"), ("comp", 1, 3, "درس اول")]


def test_dispatch_book_overview_reply_uses_primary_tutor():
    from backend.app.services import tutor_dispatch as D

    scope = SimpleNamespace(grade="3", book_id="b", subject_id="farsi",
                            release_id="r")
    seen = {}

    class Tutor:
        def book_overview_reply(self, scope, plan):
            seen["plan"] = plan
            return Answer(text="فصل ۱: محله‌ی ما", grounding_status="grounded",
                          evidence={"sources": [{"chunk_id": "o1"}]},
                          answer_meta={"grounding_status": "grounded"})

    class Svc:
        def _primary_scope_for_session(self, user, session):
            return scope

        def _make_primary_tutor(self, scope, learning_enabled=False):
            return Tutor()

    session = SimpleNamespace(id="s1", subject="فارسی", subject_en="farsi",
                              primary_scope={"grade": "3"})
    plan = {"intent": "book_overview", "source_kind": "book"}
    reply = D._book_overview_reply(Svc(), SimpleNamespace(id="u1"), session, plan)
    assert reply["text"] == "فصل ۱: محله‌ی ما"
    assert reply["grounding_status"] == "grounded"
    assert seen["plan"] == plan
    assert D._book_overview_reply(
        Svc(), SimpleNamespace(id="u1"),
        SimpleNamespace(id="s2", primary_scope=None), plan) is None


def test_book_overview_reply_returns_none_when_outline_has_no_descriptive_titles(monkeypatch):
    import ai.primary.outline as outline_mod

    bare = {
        "book_id": "primary_1405_305",
        "chapters": [{"chapter_id": "ch1", "title": "فصل 1",
                      "from_pdf": 7, "to_pdf": 24,
                      "from_printed": 7, "to_printed": 24, "lessons": []}],
        "lessons": [],
    }
    monkeypatch.setattr(outline_mod, "outline_for_book", lambda rel, bid: bare)
    scope = SimpleNamespace(book_id="primary_1405_305", grade="3",
                            subject_id="math", release_id="rel")
    ans = PrimaryTutor().book_overview_reply(
        scope, {"source_kind": "chapter", "source_number": 1})
    assert ans is None


def test_dispatch_primary_chat_answer_skips_teaching_card():
    from backend.app.services import tutor_dispatch as D

    scope = SimpleNamespace(grade="3", book_id="b", subject_id="math",
                            release_id="r")
    seen = {}

    class Tutor:
        def answer(self, scope, turn):
            seen["turn"] = turn
            return Answer(text="کسر یعنی چند قسمت از یک چیز مساوی [1].",
                          grounding_status="grounded",
                          evidence={"sources": [{"chunk_id": "c1"}]},
                          answer_meta={"grounding_status": "grounded"},
                          billable=True)

    class Svc:
        def _primary_scope_for_session(self, user, session):
            return scope

        def _make_primary_tutor(self, scope, learning_enabled=False):
            return Tutor()

    session = SimpleNamespace(id="s1", subject="ریاضی", subject_en="math",
                              primary_scope={"grade": "3"})
    plan = {"intent": "rag_question", "answer_style": "chat",
            "standalone_query": "کسر چیست؟"}
    reply = D._primary_chat_answer_reply(
        Svc(), SimpleNamespace(id="u1"), session, plan, "کسر چیه",
        [{"role": "user", "content": "x"}], ["note"])
    assert reply["text"].startswith("کسر یعنی")
    assert reply["grounding_status"] == "grounded"
    assert seen["turn"]["query"] == "کسر چیست؟"
    assert seen["turn"]["history"] == [{"role": "user", "content": "x"}]
    assert seen["turn"]["notes"] == ["note"]


def test_primary_roadmap_request_creates_pending_suggestion_not_guard():
    from backend.app.services import tutor_dispatch as D

    scope = SimpleNamespace(grade="3", book_id="b", subject_id="math",
                            release_id="r")
    session = SimpleNamespace(id="s1", subject="ریاضی", subject_en="math",
                              primary_scope={"grade": "3"})
    session.subject_en = "math"

    class FakeRag:
        def roadmap_reply(self, subject, topic):
            return {"text": f"حتماً درسنامهٔ «{topic}» را می‌سازم. تأیید کن.",
                    "grounding_status": "roadmap",
                    "sources": [], "evidence": {"sources": []},
                    "answer_meta": {"grounding_status": "roadmap"}}

    class Svc:
        rag = FakeRag()

        def _primary_scope_for_session(self, user, session):
            return scope

        def _make_primary_tutor(self, scope, learning_enabled=False):
            raise AssertionError("roadmap must not be a guard reply")

    plan = {"intent": "roadmap_request", "topic": "کسرها", "roadmap": {}}
    reply = D._reply_without_retrieval(
        Svc(), SimpleNamespace(id="u1"), session, plan, "برام درسنامه بساز از کسرها")
    assert reply["grounding_status"] == "roadmap"
    assert "درسنامه" in reply["text"]
    assert reply["roadmap_suggestion"]["title"] == "کسرها"
    assert reply["roadmap_suggestion"]["subject"] == "ریاضی"
    assert reply["roadmap_suggestion"]["reason_code"] == "user_request"
    assert reply["roadmap_suggestion_status"] == "pending"
