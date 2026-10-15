#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The tutor answers in the learner's register.

Measured before this change: every casual message («اسید چیه اصلا؟», «درست
نفهمیدمش», «یه مثالم بزن») got formal textbook prose back — «سبب ایجاد شتاب در
راستا و جهت همان نیرو می‌شود». The register is read from the learner's own
words (this message, else their recent ones) when the prompt is built, so it
holds on every path that builds one.
"""
from backend.app.services.tutor_rag_service import TutorRagService
from backend.tests.test_tutor_rag import FakeStore, _chunk, _mock_providers  # noqa: F401
import ai.rag.retrieve as retrieve_mod
from ai.rag.intent_router import speaks_casually

HITS = [{"payload": {"book": "ش", "grade": "12", "chapter": "1", "page_start": 1,
                     "id": "x", "normalized_text": "متن"}}]
CASUAL_STYLE = "فارسیِ گفتاری"


# ---- reading the register ----------------------------------------------------
def test_colloquial_messages_read_as_casual():
    for msg in ("اسید چیه اصلا؟", "قانون دوم نیوتن یعنی چی؟ درست نفهمیدمش",
                "میتوز با میوز چه فرقی دارن؟", "مشتق رو چجوری حساب کنم؟",
                "چرا یخ رو آب شناور می‌مونه؟", "خب اینو ساده‌تر بگو دیگه، نگرفتم",
                "مرسی، حالا یه مثال دیگه بزن"):
        assert speaks_casually(msg), msg


def test_written_persian_is_not_casual():
    """«را» and «چیست» are ordinary written Persian, so these keep today's voice."""
    for msg in ("نقش آنزیم‌ها در بدن چیست؟", "انرژی جنبشی چگونه محاسبه می‌شود؟",
                "لطفاً تفاوت پیوند یونی و پیوند کووالانسی را توضیح دهید.",
                "تابع", "میوه‌ها چه اسیدی دارند؟", "میانه و میانگین را مقایسه کن",
                "نیروی رو به بالا در سقوط آزاد چیست؟"):
        assert not speaks_casually(msg), msg


def test_a_neutral_message_keeps_the_register_of_the_learners_earlier_ones():
    history = [{"role": "user", "content": "اسید چیه؟"},
               {"role": "assistant", "content": "اسید ماده‌ای است که مزهٔ ترش دارد."}]
    assert speaks_casually("فتوسنتز", history)
    # the assistant's own prose never counts as the learner's voice
    assert not speaks_casually("فتوسنتز", [{"role": "assistant", "content": "یه مثال"}])


def test_a_clearly_formal_message_overrides_casual_history():
    history = [{"role": "user", "content": "اسید چیه؟"}]
    assert not speaks_casually("ممکن است این مطلب را ساده‌تر بیان کنید؟", history)


# ---- the register reaches the prompt ------------------------------------------
def test_casual_learner_gets_the_casual_style_on_the_grounded_path():
    casual = retrieve_mod._answer_msgs("اسید چیست", HITS, "student", "شیمی",
                                       original_query="اسید چیه اصلا؟")[0]["content"]
    plain = retrieve_mod._answer_msgs("اسید چیست", HITS, "student", "شیمی",
                                      original_query="اسید چیست؟")[0]["content"]
    assert CASUAL_STYLE in casual
    assert CASUAL_STYLE not in plain


def test_teacher_style_is_never_replaced():
    sys = retrieve_mod._answer_msgs("اسید چیست", HITS, "teacher", "شیمی",
                                    original_query="اسید چیه؟")[0]["content"]
    assert CASUAL_STYLE not in sys and "مناسب معلم" in sys


def test_casual_learner_gets_the_casual_style_on_the_direct_path():
    history = [{"role": "user", "content": "اسید چیه؟"},
               {"role": "assistant", "content": "اسید ماده‌ای است ترش."}]
    casual = retrieve_mod._direct_msgs("نگرفتم", "شیمی", history, {})[0]["content"]
    plain = retrieve_mod._direct_msgs("ممکن است ساده‌تر بیان کنید؟", "شیمی",
                                      [], {})[0]["content"]
    assert CASUAL_STYLE in casual
    assert CASUAL_STYLE not in plain


def test_voice_rules_reach_both_answer_prompts_and_keep_citations():
    """The rules ban «منابع ارائه‌شده» in prose; they must not read as a ban on
    the [منبع N] markers, which the withhold rule (RAG-001) depends on."""
    grounded = retrieve_mod._answer_msgs("q", HITS, "student", "شیمی")[0]["content"]
    direct = retrieve_mod._direct_msgs("q", "شیمی", [], {})[0]["content"]
    for sys in (grounded, direct):
        assert "منابع ارائه‌شده" in sys          # named as the phrase to avoid
        assert "نفهمیدم" in sys                  # «didn't get it» -> a new angle
    assert "[منبع N] را" in grounded and "نگه دار" in grounded


def _capture_chat(monkeypatch):
    seen = {}

    def fake_stream(messages, *a, **k):
        seen["system"] = messages[0]["content"]
        seen["last"] = messages[-1]["content"]
        yield "پاسخ [منبع ۱]."
    monkeypatch.setattr(retrieve_mod, "chat_stream", fake_stream)
    return seen


def test_stream_path_sends_the_learners_own_words(monkeypatch):
    """answer_stream accepted original_query and dropped it, so on the streamed
    path (the one the app uses) the model never saw «اسید چیه اصلا؟» — neither
    its register nor a false claim in it."""
    seen = _capture_chat(monkeypatch)
    store = FakeStore([_chunk("c1", "شیمی", "اسید ترش‌مزه است.")])
    events = TutorRagService(store=store).generate_reply_events(
        "شیمی", "اسید چیست", original_text="اسید چیه اصلا؟")
    try:
        while True:
            next(events)
    except StopIteration as done:
        _meta, deltas = done.value
    "".join(deltas)
    assert "اسید چیه اصلا؟" in seen["last"]
    assert CASUAL_STYLE in seen["system"]


def test_non_stream_path_gets_the_casual_style_too(monkeypatch):
    seen = {}
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: (seen.update(system=messages[0]["content"]),
                                                   "پاسخ [منبع ۱].")[1])
    store = FakeStore([_chunk("c1", "شیمی", "اسید ترش‌مزه است.")])
    TutorRagService(store=store).generate_reply(
        "شیمی", "اسید چیست", original_text="اسید چیه اصلا؟")
    assert CASUAL_STYLE in seen["system"]


# ---- the register is repeated next to the question ---------------------------
CASUAL_NOTE = "دانش‌آموز محاوره‌ای نوشته"


def test_casual_note_sits_in_the_final_user_turn_on_both_paths():
    """Measured: with the register only at the end of a long system prompt whose
    examples are written Persian, 5 of 8 casual questions still got textbook
    prose. The last user turn is what the model reads right before answering."""
    grounded = retrieve_mod._answer_msgs("اسید چیست", HITS, "student", "شیمی",
                                         original_query="اسید چیه اصلا؟")[-1]["content"]
    history = [{"role": "user", "content": "اسید چیه؟"},
               {"role": "assistant", "content": "اسید ماده‌ای است ترش."}]
    direct = retrieve_mod._direct_msgs("نگرفتم", "شیمی", history, {})[-1]["content"]
    assert CASUAL_NOTE in grounded
    assert CASUAL_NOTE in direct and direct.startswith("نگرفتم")


def test_no_casual_note_for_written_persian_or_a_teacher():
    plain = retrieve_mod._answer_msgs("اسید چیست", HITS, "student", "شیمی",
                                      original_query="اسید چیست؟")[-1]["content"]
    teacher = retrieve_mod._answer_msgs("اسید چیست", HITS, "teacher", "شیمی",
                                        original_query="اسید چیه؟")[-1]["content"]
    direct = retrieve_mod._direct_msgs("ممکن است ساده‌تر بیان کنید؟", "شیمی",
                                       [], {})[-1]["content"]
    assert CASUAL_NOTE not in plain and CASUAL_NOTE not in teacher
    assert direct == "ممکن است ساده‌تر بیان کنید؟"


# ---- decimals ------------------------------------------------------------------
def test_book_decimal_slash_never_becomes_a_division_inside_latex():
    """Iranian textbooks write the decimal point as «/» («54/0km/h», «3/1415»;
    1153 chunks in the corpus). Copied into LaTeX it reads as division: a
    sampled answer wrote $\\frac{54}{3/6}$ for 54 ÷ 3.6 and «9/45 × 10^4»."""
    grounded = retrieve_mod._answer_msgs("q", HITS, "student", "فیزیک")[0]["content"]
    direct = retrieve_mod._direct_msgs("q", "فیزیک", [], {})[0]["content"]
    for sys in (grounded, direct):
        assert "ممیز" in sys and "$3.6$" in sys


def test_rule_11_does_not_teach_written_persian_as_the_only_correct_form():
    """Rule 11's only «درست است» example was written Persian, and a casual answer
    copied it word for word («اسید ماده‌ای است که مزهٔ ترش دارد»)."""
    sys = retrieve_mod._answer_msgs("q", HITS, "student", "شیمی")[0]["content"]
    assert "«اسید ماده‌ایه که مزهٔ ترش داره»" in sys
