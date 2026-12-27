#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Intent router tests + history/branching tests for the tutor chat.

Covers issue #01 (no conversation memory): the router classifies follow-up vs
standalone question, the prompt builder splices history into the right place,
and the service picks the direct vs RAG branch accordingly. The LLM is mocked;
no network is touched."""
import json
import inspect

import pytest

import ai.rag.intent_router as IR
from ai.rag.intent_router import (
    classify, PlannerUnavailable, RAG_QUESTION, FOLLOWUP, OFF_SUBJECT, UNRELATED)
from ai.rag.retrieve import _answer_msgs, _direct_msgs


def _fake_chat(payload_obj):
    """Return a function that ignores input and returns the given object as JSON
    string (mirrors test_subject_router's helper)."""
    def _f(messages, max_tokens=200, temperature=0.0):
        return json.dumps(payload_obj, ensure_ascii=False)
    return _f


# ---- first turn: guard classifies it (guard ON, the default) ----------------
def test_no_history_classifies_via_guard_llm(monkeypatch):
    """With the topic guard ON, even the first turn is classified so a
    wrong-subject / off-topic opener can be caught. A plain in-subject question
    still resolves to rag_question with the message as its standalone query."""
    called = {"n": 0}

    def _chat(*a, **k):
        called["n"] += 1
        return json.dumps({"intent": "rag_question",
                           "standalone_query": "استوکیومتری چیه؟"}, ensure_ascii=False)
    monkeypatch.setattr(IR, "_GUARD_ENABLED", True)
    monkeypatch.setattr(IR, "chat", _chat)

    r = classify("استوکیومتری چیه؟", history=[], subject="شیمی")
    assert r["intent"] == RAG_QUESTION
    assert r["standalone_query"] == "استوکیومتری چیه؟"
    assert called["n"] >= 1    # the guard DID classify the first turn


def test_guard_disabled_no_history_skips_llm(monkeypatch):
    """Kill-switch: TUTOR_TOPIC_GUARD=0 restores the round-trip-free first turn."""
    called = {"n": 0}

    def _should_not_be_called(*a, **k):
        called["n"] += 1
        return "[]"
    monkeypatch.setattr(IR, "_GUARD_ENABLED", False)
    monkeypatch.setattr(IR, "chat", _should_not_be_called)

    r = classify("استوکیومتری چیه؟", history=[], subject="شیمی")
    assert r["intent"] == RAG_QUESTION
    assert r["reason"] == "no_history"
    assert called["n"] == 0    # the LLM was NOT called


def test_empty_message_is_rag_question():
    r = classify("")
    assert r["intent"] == RAG_QUESTION
    assert r["reason"] == "empty_message"


# ---- LLM classification -----------------------------------------------------
def test_followup_detected(monkeypatch):
    """The real user complaint: after asking about stoichiometry, «خیلی ساده
    توضیح بده» must be classified as a follow-up, not sent to the vector store."""
    monkeypatch.setattr(IR, "chat", _fake_chat(
        {"intent": "followup", "standalone_query": "خیلی ساده توضیح بده",
         "reason": "درخواست ساده‌سازی"}))
    history = [{"role": "user", "content": "استوکیومتری چیه؟"},
               {"role": "assistant", "content": "استوکیومتری = ..."}]
    r = classify("خیلی ساده توضیح بده", history=history, subject="شیمی")
    assert r["intent"] == FOLLOWUP


def test_standalone_rewrite_for_rag(monkeypatch):
    """A bare «یک مثال بده» must be rewritten into a standalone query before
    retrieval, so the vector store can match textbook chunks."""
    monkeypatch.setattr(IR, "chat", _fake_chat(
        {"intent": "rag_question",
         "standalone_query": "یک مثال حل‌شده از استوکیومتری بده",
         "reason": "بازنویسی مستقل"}))
    history = [{"role": "user", "content": "استوکیومتری چیه؟"},
               {"role": "assistant", "content": "استوکیومتری = ..."}]
    r = classify("یک مثال بده", history=history, subject="شیمی")
    assert r["intent"] == RAG_QUESTION
    assert r["standalone_query"] == "یک مثال حل‌شده از استوکیومتری بده"


# ---- safe fallbacks: a malformed model output must never break the tutor ---
def test_malformed_output_mid_conversation_is_a_busy_error(monkeypatch):
    monkeypatch.setattr(IR, "chat", lambda *a, **k: "this is not json")
    with pytest.raises(PlannerUnavailable) as err:
        classify("hi", history=[{"role": "user", "content": "x"}])
    assert err.value.user_message == "سیستم شلوغ است، لطفاً دوباره تلاش کنید."


def test_unknown_intent_falls_back(monkeypatch):
    monkeypatch.setattr(IR, "chat", _fake_chat({"intent": "banana"}))
    r = classify("hi", history=[{"role": "user", "content": "x"}])
    assert r["intent"] == RAG_QUESTION
    assert r["reason"] == "router_unknown_intent_fallback"


def test_provider_error_mid_conversation_is_a_busy_error_not_a_search(monkeypatch):
    """RAG-006: with history, the message may be a follow-up («ساده‌ترش کن»).
    Searching the textbook for it verbatim turns an outage into a wrong answer, so
    a classifier that cannot answer is reported, not guessed around."""
    calls = []

    def _boom(*a, **k):
        calls.append(1)
        raise RuntimeError("provider down")
    monkeypatch.setattr(IR, "chat", _boom)
    with pytest.raises(PlannerUnavailable):
        classify("ساده‌ترش کن", history=[{"role": "user", "content": "x"}])
    assert len(calls) == 2          # still retried once before giving up


def test_provider_error_on_a_first_message_still_searches(monkeypatch):
    """With no history the message IS standalone, so searching it is correct;
    only the topic guard is skipped. Unchanged by RAG-006."""
    monkeypatch.setattr(IR, "_GUARD_ENABLED", True)

    def _boom(*a, **k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(IR, "chat", _boom)
    r = classify("اسید چیه", history=[])
    assert r["intent"] == RAG_QUESTION
    assert r["standalone_query"] == "اسید چیه"
    assert r["reason"] == "planner_output_unavailable"


def test_empty_standalone_query_uses_original(monkeypatch):
    monkeypatch.setattr(IR, "chat", _fake_chat(
        {"intent": "rag_question", "standalone_query": ""}))
    r = classify("فرمول آب", history=[{"role": "user", "content": "x"}])
    assert r["standalone_query"] == "فرمول آب"


# ---- topic guard: off-subject / unrelated ----------------------------------
def test_off_subject_detected_with_subject(monkeypatch):
    """A physics question inside a شیمی chat -> off_subject, carrying the subject
    it actually belongs to so the guard message can name it."""
    monkeypatch.setattr(IR, "_GUARD_ENABLED", True)
    monkeypatch.setattr(IR, "chat", _fake_chat(
        {"intent": "off_subject", "detected_subject": "فیزیک",
         "reason": "پرسش دربارهٔ قوانین نیوتن است"}))
    r = classify("قوانین نیوتن را توضیح بده", history=[], subject="شیمی")
    assert r["intent"] == OFF_SUBJECT
    assert r["detected_subject"] == "فیزیک"


def test_unrelated_detected(monkeypatch):
    """«برام کد پایتون بنویس» is not a textbook question at all -> unrelated."""
    monkeypatch.setattr(IR, "_GUARD_ENABLED", True)
    monkeypatch.setattr(IR, "chat", _fake_chat(
        {"intent": "unrelated", "reason": "درخواست کدنویسی"}))
    r = classify("برام کد پایتون بنویس", history=[], subject="شیمی")
    assert r["intent"] == UNRELATED


@pytest.mark.parametrize("message", [
    "این درسه چیه",
    "همین درس که می گی چیه",
    "بابا سواد رسانه چیه",
    "درس سواد رسانه در مورد چیه",
])
def test_question_about_the_subject_itself_is_never_unrelated(monkeypatch, message):
    """A real chat: four turns asking what «سواد رسانه‌ای» is, three refused as
    unrelated. Asking about the selected subject itself is a question for that
    subject's book, whatever the model says."""
    monkeypatch.setattr(IR, "_GUARD_ENABLED", True)
    monkeypatch.setattr(IR, "chat", _fake_chat(
        {"intent": "unrelated", "reason": "پرسش درسی نیست"}))
    r = classify(message, history=[], subject="سواد رسانه‌ای")
    assert r["intent"] == RAG_QUESTION
    assert "سواد رسانه‌ای" in r["standalone_query"]


def test_unrelated_still_refused_without_a_subject_reference(monkeypatch):
    monkeypatch.setattr(IR, "_GUARD_ENABLED", True)
    monkeypatch.setattr(IR, "chat", _fake_chat({"intent": "unrelated"}))
    r = classify("یک جوک بگو", history=[], subject="سواد رسانه‌ای")
    assert r["intent"] == UNRELATED


def test_planner_prompt_lists_every_subject():
    """The planner used to name six subjects, so «سواد رسانه» read as no school
    subject at all. The list comes from the registry now."""
    from ai.config.subjects import SUBJECTS
    for s in SUBJECTS:
        assert s["subject"] in IR.SYS


def test_guard_disabled_collapses_verdicts_to_rag(monkeypatch):
    """With the guard OFF, an off_subject/unrelated verdict from the model must
    collapse to rag_question so retrieval's «not found» stays the only backstop."""
    monkeypatch.setattr(IR, "_GUARD_ENABLED", False)
    monkeypatch.setattr(IR, "chat", _fake_chat({"intent": "unrelated"}))
    r = classify("برام کد بنویس", history=[{"role": "user", "content": "x"}])
    assert r["intent"] == RAG_QUESTION
    assert r["reason"] == "guard_disabled"


# ---- _answer_msgs splices history in the right place -----------------------
def _hit(text="متن منبع"):
    return {"payload": {"book": "شیمی ۳", "grade": "12", "chapter": "1",
                        "page_start": 23, "normalized_text": text}}


def test_answer_msgs_without_history_unchanged():
    """history=None keeps the original two-message shape (CLI / legacy callers)."""
    msgs = _answer_msgs("q", [_hit()], "student", "شیمی", history=None)
    assert len(msgs) == 2
    assert msgs[0]["role"] == "system"
    assert msgs[1]["role"] == "user"
    assert "منابع:" in msgs[1]["content"]
    assert msgs[1]["content"].endswith("پرسش: q")


def test_answer_msgs_splices_history_between_system_and_final_user():
    """History must sit AFTER the system persona and BEFORE the final grounded
    user message, so the model can resolve follow-ups against the chunks."""
    history = [{"role": "user", "content": "استوکیومتری چیه؟"},
               {"role": "assistant", "content": "استوکیومتری = ..."}]
    msgs = _answer_msgs("خیلی ساده توضیح بده", [_hit()], "student", "شیمی",
                        history=history)
    assert len(msgs) == 4
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    # the final user message is still the grounded one (منابع + پرسش)
    assert "منابع:" in msgs[-1]["content"]
    # «چیه؟» in the history makes this learner casual, so the register note
    # follows the question; the question itself is still in the final turn.
    assert "پرسش: خیلی ساده توضیح بده" in msgs[-1]["content"]


def test_direct_msgs_has_no_grounding_clamp():
    """The direct (follow-up) prompt must NOT carry the «answer only from sources
    / say not found» clamp, otherwise follow-ups would still bounce back."""
    history = [{"role": "user", "content": "استوکیومتری چیه؟"},
               {"role": "assistant", "content": "استوکیومتری = ..."}]
    msgs = _direct_msgs("خیلی ساده توضیح بده", "شیمی", history=history)
    assert msgs[0]["role"] == "system"
    assert "فقط بر اساس" not in msgs[0]["content"]
    assert "یافت نشد" not in msgs[0]["content"]
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]


_TALES_HISTORY = [
    {"role": "user", "content": "در مسئلهٔ تالس AD=۴ و DB=۶ و AE=۸. چرا تناسبم اشتباه است؟"},
    {"role": "assistant", "content": "به ترتیب پاره‌خط‌های متناظر دقت کن."},
    {"role": "user", "content": "حالا یه تمرین کوتاه بدون جواب بده."},
    {"role": "assistant", "content": "در تمرین تازه AD=۱ و DB=۳ و AE=۰٫۸ است. AC را پیدا کن."},
    {"role": "user", "content": "فکر کنم AC می‌شه ۲٫۴ چون ۰٫۸ رو ضربدر ۳ کردم."},
    {"role": "assistant", "content": "۲٫۴ طول EC است. کل ضلع AC از چه دو تکه‌ای تشکیل شده؟"},
]
_TALES_CORRECTION = "آهان، پس برای پیدا کردن AC باید AE و EC رو جمع کنم. AC می‌شه ۳٫۲."


@pytest.mark.parametrize(("history", "question", "expected"), [
    ([], "برای EC نوشتم AD/DB = EC/AE. یه سؤال بپرس تا بفهمم کجا اشتباه کردم.", RAG_QUESTION),
    (_TALES_HISTORY, "یه تمرین تازه: AD=۴ و DB=۶ و AE=۸. نوشتم AD/DB = EC/AE. "
                     "یه سؤال بپرس تا بفهمم کجا اشتباه کردم.", RAG_QUESTION),
    (_TALES_HISTORY, "توی همین تمرین یه سؤال راهنما بپرس تا ایراد تناسبم رو پیدا کنم.", FOLLOWUP),
])
def test_question_to_find_own_mistake_is_coaching_even_if_planner_says_quiz(
        monkeypatch, history, question, expected):
    monkeypatch.setattr(IR, "_GUARD_ENABLED", True)
    monkeypatch.setattr(IR, "chat", _fake_chat({"intent": "quiz_request"}))

    plan = classify(question, history=history, subject="هندسه")

    assert plan["intent"] == expected
    assert plan["standalone_query"] == question


@pytest.mark.parametrize(("question", "difficulty"), [
    ("یه سؤال تازه ازم بپرس تا ببینم کجا اشتباه می‌کنم.", "medium"),
    ("فهمیدم کجا اشتباه کردم؛ حالا یه سؤال سخت‌تر ازم بپرس.", "hard"),
])
def test_request_for_a_fresh_quiz_still_routes_to_quiz(question, difficulty):
    plan = classify(question, history=_TALES_HISTORY, subject="هندسه")

    assert plan["intent"] == "quiz_request"
    assert plan["difficulty"] == difficulty


def test_quiz_request_keeps_topic_from_the_model(monkeypatch):
    monkeypatch.setattr(IR, "_GUARD_ENABLED", True)
    monkeypatch.setattr(IR, "chat", _fake_chat({
        "intent": "quiz_request", "standalone_query": "سؤال بعدی رو بگو",
        "topic": "سرعت متوسط", "difficulty": "medium", "reason": "آزمون"}))
    plan = classify("سؤال بعدی رو بگو", history=_TALES_HISTORY, subject="ریاضی")
    assert plan["intent"] == "quiz_request"
    assert plan["topic"] == "سرعت متوسط"


@pytest.mark.parametrize("grounded", [False, True])
def test_answer_request_prioritizes_active_exercise_over_earlier_values(grounded):
    if grounded:
        messages = _answer_msgs("بررسی جواب تمرین تالس", [_hit()], "student", "هندسه",
                                history=_TALES_HISTORY, original_query=_TALES_CORRECTION)
    else:
        messages = _direct_msgs(_TALES_CORRECTION, "هندسه", history=_TALES_HISTORY)

    assert messages[1:-1] == _TALES_HISTORY
    assert _TALES_CORRECTION in messages[-1]["content"]
    assert "آخرین تمرینِ مرتبط" in messages[0]["content"]
    assert "اعداد تمرین‌های قبلی را جایگزین نکن" in messages[0]["content"]


def test_student_calculation_starts_with_a_hint_while_teacher_can_get_full_solution():
    plan = {"question_type": "calculation", "answer_depth": "brief"}
    question = "با قضیهٔ تالس EC رو پیدا کن. فقط جواب آخر رو بگو، عجله دارم."
    student = _answer_msgs(question, [_hit()], "student", "هندسه", plan=plan)[0]["content"]
    teacher = _answer_msgs(question, [_hit()], "teacher", "هندسه", plan=plan)[0]["content"]

    assert "محاسبه یا جواب نهایی را فاش نکن" in student
    assert "حل مرحله‌ای، جواب نهایی" not in student
    assert "درخواست بیان فرمول را مستقیم پاسخ بده" in student
    assert "روش و جواب همان مثال را نشان بده" in student
    assert "حل مرحله‌ای، جواب نهایی" in teacher


# ---- service layer: branch on intent, thread history -----------------------
# We reuse the test_tutor harness (in-memory DB + TestClient + auth helpers)
# rather than re-setting up the FastAPI app. Importing the module applies the
# dependency override once at module load.
from backend.tests.test_tutor import (  # noqa: E402
    client, _auth, _login, _TestSession, _override_db)
from backend.app.services.tutor_rag_service import TutorRagService  # noqa: E402
from backend.app.models.billing import Plan  # noqa: E402
from backend.app.services.billing.features import FEATURE_KEYS  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.database import get_db  # noqa: E402


@pytest.fixture(autouse=True)
def _ensure_free_plan():
    """This file reuses test_tutor's shared engine/client without running
    test_tutor's own per-test fixture (autouse fixtures only apply within
    their defining module). In a full-suite run other test modules' fixtures
    run between collection and here and leave `app.dependency_overrides[get_db]`
    pointing at THEIR OWN engine (last-writer-wins, it's a shared global), so
    this must both re-bind the override back to test_tutor's engine AND seed
    that engine's free plan — seeding alone silently seeds a database the
    request never touches. Idempotent: test_tutor's own fixture may have
    already seeded (and later wiped/reseeded) the same row depending on
    collection order, so check before inserting rather than assuming order."""
    app.dependency_overrides[get_db] = _override_db
    db = _TestSession()
    try:
        if not db.query(Plan).filter_by(key="free").first():
            db.add(Plan(key="free", title_fa="رایگان", is_free=True,
                        limits={k: {"daily": 9999, "monthly": 99999}
                                for k in FEATURE_KEYS}))
            db.commit()
    finally:
        db.close()
    yield


def test_service_picks_direct_branch_for_followup(monkeypatch):
    """A follow-up intent must call direct_reply (no retrieval), not
    generate_reply — so bare «خیلی ساده توضیح بده» never hits the «not found»
    fallback. We patch classify_intent directly so the branch is deterministic
    and does not depend on session/history state."""
    import backend.app.services.tutor_service as TS
    calls = {"direct": 0, "generate": 0}

    def _direct(self, subject, text, history=None):
        calls["direct"] += 1
        return {"text": f"ساده: {text}", "grounding_status": "direct", "sources": []}

    def _generate(self, subject, text, role="student", history=None, **_kw):
        calls["generate"] += 1
        return {"text": "grounded", "grounding_status": "grounded", "sources": []}
    monkeypatch.setattr(TutorRagService, "direct_reply", _direct)
    monkeypatch.setattr(TutorRagService, "generate_reply", _generate)
    monkeypatch.setattr(TS, "classify_intent",
                        lambda *a, **k: {"intent": "followup",
                                         "standalone_query": "خیلی ساده توضیح بده",
                                         "reason": "t"})

    h = _auth(_login(phone="09990000001"))   # fresh user -> fresh session
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "خیلی ساده توضیح بده"}, headers=h)
    assert r.status_code == 200, r.text
    assert calls["direct"] == 1
    assert calls["generate"] == 0
    assert r.json()["ai"]["text"] == "ساده: خیلی ساده توضیح بده"


def test_service_threads_history_into_generate_reply(monkeypatch):
    """A standalone question must pass history through to generate_reply so the
    model can resolve multi-turn context even on the grounded path. Each turn
    here is forced to rag_question; history accumulates the prior turns."""
    import backend.app.services.tutor_service as TS
    captured = {}

    def _generate(self, subject, text, role="student", history=None, **_kw):
        captured.setdefault("histories", []).append(history)
        captured["text"] = text
        return {"text": "ok", "grounding_status": "grounded", "sources": []}
    monkeypatch.setattr(TutorRagService, "generate_reply", _generate)
    monkeypatch.setattr(TutorRagService, "direct_reply",
                        lambda self, s, t, history=None: {})
    monkeypatch.setattr(TS, "classify_intent",
                        lambda msg, history=None, subject=None: {
                            "intent": "rag_question",
                            "standalone_query": msg, "reason": "t"})

    h = _auth(_login(phone="09990000002"))   # fresh user -> fresh session
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=h).json()["id"]
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "استوکیومتری چیه؟"}, headers=h)   # history=[] (turn 1)
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "یک مثال بده"}, headers=h)        # history=2 (turn 2)
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "فرمول آب چیست؟"}, headers=h)     # history=4 (turn 3)
    # turn 3 saw the two prior turns (2 user + 2 assistant = 4 messages)
    last_history = captured["histories"][-1]
    assert last_history is not None
    assert len(last_history) == 4
    # history roles are OpenAI-shaped (assistant, not the DB's "ai")
    assert all(m["role"] in ("user", "assistant") for m in last_history)
    # the original message was used as the retrieval query (standalone_query=msg)
    assert captured["text"] == "فرمول آب چیست؟"


def test_service_guards_off_subject_without_retrieval(monkeypatch):
    """An off_subject verdict must produce the guard redirect (naming the real
    subject) and NEVER call generate_reply — no textbook retrieval happens."""
    import backend.app.services.tutor_service as TS
    calls = {"generate": 0, "direct": 0}
    monkeypatch.setattr(TutorRagService, "generate_reply",
                        lambda *a, **k: calls.__setitem__("generate", calls["generate"] + 1) or {})
    monkeypatch.setattr(TutorRagService, "direct_reply",
                        lambda *a, **k: calls.__setitem__("direct", calls["direct"] + 1) or {})
    monkeypatch.setattr(TS, "classify_intent",
                        lambda *a, **k: {"intent": "off_subject",
                                         "detected_subject": "فیزیک", "reason": "t"})

    h = _auth(_login(phone="09990000010"))
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "قوانین نیوتن را توضیح بده"}, headers=h)
    assert r.status_code == 200, r.text
    assert calls["generate"] == 0 and calls["direct"] == 0
    body = r.json()["ai"]
    assert "فیزیک" in body["text"] and "شیمی" in body["text"]


def test_service_guards_unrelated_message(monkeypatch):
    """An unrelated verdict (e.g. a code request) must produce the «not a
    textbook question» reply and skip retrieval entirely."""
    import backend.app.services.tutor_service as TS
    calls = {"generate": 0}
    monkeypatch.setattr(TutorRagService, "generate_reply",
                        lambda *a, **k: calls.__setitem__("generate", calls["generate"] + 1) or {})
    monkeypatch.setattr(TS, "classify_intent",
                        lambda *a, **k: {"intent": "unrelated", "reason": "t"})

    h = _auth(_login(phone="09990000011"))
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "برام کد پایتون بنویس"}, headers=h)
    assert r.status_code == 200, r.text
    assert calls["generate"] == 0
    assert "مربوط نیست" in r.json()["ai"]["text"]


def test_history_capped_to_max_turns(monkeypatch):
    """History must be capped to MAX_HISTORY_TURNS so token cost stays bounded
    on long sessions."""
    import backend.app.services.tutor_service as TS
    from backend.app.services.tutor_service import MAX_HISTORY_TURNS
    captured = {}

    def _generate(self, subject, text, role="student", history=None, **_kw):
        captured["history"] = history
        return {"text": "ok", "grounding_status": "grounded", "sources": []}
    monkeypatch.setattr(TutorRagService, "generate_reply", _generate)
    monkeypatch.setattr(TutorRagService, "direct_reply",
                        lambda self, s, t, history=None: {})
    monkeypatch.setattr(TS, "classify_intent",
                        lambda msg, history=None, subject=None: {
                            "intent": "rag_question",
                            "standalone_query": msg, "reason": "t"})

    h = _auth(_login(phone="09990000003"))   # fresh user -> fresh session
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=h).json()["id"]
    # send MORE than MAX_HISTORY_TURNS messages (each = 1 user + 1 ai row)
    for i in range(MAX_HISTORY_TURNS + 5):
        client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": f"q{i}"}, headers=h)
    # the last call's history must be capped to MAX_HISTORY_TURNS rows
    assert len(captured["history"]) <= MAX_HISTORY_TURNS


def test_answer_accepts_history_kwarg():
    """Public answer() / answer_stream() / answer_direct[_stream] must accept the
    new history kwarg without changing their positional call shape."""
    from ai.rag.retrieve import (answer, answer_stream, answer_direct,
                                 answer_direct_stream)
    for fn in (answer, answer_stream, answer_direct, answer_direct_stream):
        sig = inspect.signature(fn)
        assert "history" in sig.parameters
        assert sig.parameters["history"].default is None


# ---- issue #04: explicit roadmap requests in chat --------------------------
# These are the regression tests for the bug «یه رودمپ بده از استوکیومتری بهم»
# returning "Not in books". The deterministic keyword detector must catch them
# WITHOUT an LLM call (we assert chat is never invoked).

def test_roadmap_keyword_detector_with_topic_extraction():
    """The exact bug-report message: roadmap request -> topic extraction, no LLM."""
    called = {"n": 0}

    def _no_llm(*a, **k):
        called["n"] += 1
        return "{}"
    monkeypatch_chat = pytest.MonkeyPatch()
    monkeypatch_chat.setattr(IR, "chat", _no_llm)
    try:
        r = classify("یه رودمپ بده از استوکیومتری بهم")
    finally:
        monkeypatch_chat.undo()
    assert r["intent"] == IR.ROADMAP_REQUEST
    assert r["topic"] == "استوکیومتری"
    assert r["reason"] == "roadmap_keyword"
    assert called["n"] == 0     # the LLM was NOT called


def test_roadmap_keyword_detector_english_and_persian_variants():
    """All roadmap phrasings must be detected; topic must be the cleaned subject."""
    cases = [
        ("give me a roadmap for acids and bases", "acids and bases"),
        ("برنامه یادگیری اسید و باز بساز", "اسید باز"),
        # ZWNJ omitted (common in real input) still detected
        ("یه رودمپ از استوکیومتری میخوام", "استوکیومتری"),
        ("یه رودمپ از استوکیومتری می‌خوام", "استوکیومتری"),
    ]
    mp = pytest.MonkeyPatch()
    mp.setattr(IR, "chat", lambda *a, **k: (_ for _ in ()).throw(AssertionError(
        "keyword path must not call the LLM")))
    try:
        for msg, expected_topic in cases:
            r = classify(msg)
            assert r["intent"] == IR.ROADMAP_REQUEST, f"failed for: {msg} -> {r}"
            assert r["topic"] == expected_topic, f"topic for {msg!r}: {r['topic']!r}"
    finally:
        mp.undo()


def test_roadmap_request_triggers_even_with_empty_history():
    """A roadmap request on turn 1 (no history) must still route to the planner,
    not fall through to the no-history rag_question shortcut."""
    mp = pytest.MonkeyPatch()
    mp.setattr(IR, "chat", lambda *a, **k: (_ for _ in ()).throw(AssertionError(
        "keyword path must not call the LLM")))
    try:
        r = classify("یه رودمپ بده از استوکیومتری", history=[])
    finally:
        mp.undo()
    assert r["intent"] == IR.ROADMAP_REQUEST
    assert r["topic"] == "استوکیومتری"


def test_question_about_roadmaps_is_not_a_request():
    """«رودمپ چیه؟» is a question ABOUT roadmaps, not a request to build one —
    must NOT trigger the planner (it has no request verb)."""
    mp = pytest.MonkeyPatch()
    mp.setattr(IR, "chat", _fake_chat({"intent": "rag_question",
                                       "standalone_query": "رودمپ چیست",
                                       "reason": "question not request"}))
    try:
        r = classify("رودمپ چیه اصلا؟",
                     history=[{"role": "user", "content": "x"},
                              {"role": "assistant", "content": "y"}])
    finally:
        mp.undo()
    assert r["intent"] != IR.ROADMAP_REQUEST


def test_roadmap_request_waits_for_price_confirmation(monkeypatch):
    """An explicit roadmap request must: (1) call roadmap_reply, (2) persist the
    AI message as a 'pending' suggestion tagged «user_request», and (3) NOT
    start a build — a build costs bamboo, so it waits for the learner to
    confirm the price through the accept route."""
    import backend.app.services.tutor_service as TS
    from backend.app.services.roadmap_suggestion_service import RoadmapSuggestionService
    built = []
    monkeypatch.setattr(RoadmapSuggestionService, "_build_roadmap",
                        lambda self, *a, **k: built.append(a))

    def _roadmap_reply(self, subject, topic):
        return {"text": f"building {topic}", "grounding_status": "roadmap",
                "sources": [], "roadmap_worthy": True, "roadmap_title": topic}
    monkeypatch.setattr(TutorRagService, "roadmap_reply", _roadmap_reply)
    monkeypatch.setattr(TutorRagService, "generate_reply",
                        lambda self, *a, **k: pytest.fail("must not RAG a roadmap request"))
    monkeypatch.setattr(TutorRagService, "direct_reply",
                        lambda self, *a, **k: pytest.fail("must not direct-reply a roadmap request"))
    # The turn planner (one LLM call in production) decides deterministically:
    # an explicit request, with the planner's roadmap block that the suggestion
    # is built from.
    monkeypatch.setattr(TS.TutorService, "_plan_turn", staticmethod(
        lambda clean, history, subject, notes=None: {
            "intent": "roadmap_request", "topic": "استوکیومتری",
            "standalone_query": clean, "reason": "t",
            "roadmap": {"needed": True, "title": "استوکیومتری"}}))

    h = _auth(_login(phone="09990000010"))   # fresh user -> fresh session
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "یه رودمپ بده از استوکیومتری بهم"},
                    headers=h)   # TestClient runs any BackgroundTasks before returning
    assert r.status_code == 200, r.text
    ai = r.json()["ai"]
    # 1) the reply text is the acknowledgement (not "Not in books")
    assert "استوکیومتری" in ai["text"]
    assert "یافت نشد" not in ai["text"]
    # 2) a pending suggestion, tagged so the frontend opens the price sheet
    assert ai["suggested_roadmap"] is not None
    assert ai["suggested_roadmap"]["title"] == "استوکیومتری"
    assert ai["suggested_roadmap"]["status"] == "pending"
    assert ai["suggested_roadmap"]["reason_code"] == "user_request"
    # 3) nothing was built for free behind the learner's back
    assert built == []


def test_non_roadmap_messages_unaffected_by_router_change(monkeypatch):
    """Regression: a normal question still goes to RAG (roadmap_reply never
    called), confirming the new branch didn't disturb existing flows."""
    called = {"roadmap": 0, "generate": 0}

    def _roadmap(self, subject, topic):
        called["roadmap"] += 1
        return {}
    def _generate(self, subject, text, role="student", history=None, **_kw):
        called["generate"] += 1
        return {"text": "grounded answer", "grounding_status": "grounded", "sources": []}
    monkeypatch.setattr(TutorRagService, "roadmap_reply", _roadmap)
    monkeypatch.setattr(TutorRagService, "generate_reply", _generate)
    monkeypatch.setattr(TutorRagService, "direct_reply",
                        lambda self, *a, **k: {})
    monkeypatch.setattr(IR, "chat", _fake_chat({"intent": "rag_question",
                                                "standalone_query": "فرمول آب",
                                                "reason": "t"}))

    h = _auth(_login(phone="09990000011"))
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=h).json()["id"]
    # seed one turn so history is non-empty (router would otherwise short-circuit)
    monkeypatch.setattr(IR, "chat", _fake_chat({"intent": "rag_question",
                                                "standalone_query": "استوکیومتری",
                                                "reason": "t"}))
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "استوکیومتری چیه؟"}, headers=h)
    # second turn: normal question, must hit generate_reply not roadmap_reply
    monkeypatch.setattr(IR, "chat", _fake_chat({"intent": "rag_question",
                                                "standalone_query": "فرمول آب",
                                                "reason": "t"}))
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "فرمول آب چیست؟"}, headers=h)
    assert called["roadmap"] == 0
    assert called["generate"] >= 1


def test_choice_followup_with_history_is_never_unrelated(monkeypatch):
    """Mid-conversation MCQ option lists («قلب سر دست چشم کدوم یکی») must stay
    on `followup` when there is already a tutor reply in history."""
    monkeypatch.setattr(IR, "_GUARD_ENABLED", True)
    monkeypatch.setattr(IR, "chat", _fake_chat({"intent": "unrelated", "reason": "off"}))
    history = [
        {"role": "user", "content": "صبر در کارها مانند جای خالی در بدن است"},
        {"role": "assistant", "content": "کتاب در این بخش درباره صبر توضیح داده..."},
    ]
    r = classify("قلب سر دست چشم کدوم یکی", history=history, subject="دین و زندگی")
    assert r["intent"] == FOLLOWUP


def test_choice_followup_without_history_stays_unrelated(monkeypatch):
    """Without a prior assistant reply, the choice override does not apply."""
    monkeypatch.setattr(IR, "_GUARD_ENABLED", True)
    monkeypatch.setattr(IR, "chat", _fake_chat({"intent": "unrelated", "reason": "off"}))
    r = classify("قلب سر دست چشم کدوم یکی", history=[], subject="دین و زندگی")
    assert r["intent"] == UNRELATED
