"""Unit tests for the vision reading boundary. No network: the gateway call is
patched, so every safety gate is proven without credentials."""
import json
import pytest

from ai.rag import vision


def _gateway_reply(content, finish="stop"):
    """Shape of the OpenAI-compatible chat response vision.py consumes."""
    return {"choices": [{"finish_reason": finish,
                         "message": {"content": content}}]}


GOOD = json.dumps({
    "kind": "chart",
    "reading": "نمودار سرعت بر حسب زمان",
    "subject": "فیزیک",
    "data": {"x_axis": "زمان (s)", "y_axis": "سرعت (m/s)", "points": [[0, 0], [2, 10]]},
    "verbatim": ["زمان (s)", "سرعت (m/s)", "10"],
    "query": "نمودار سرعت زمان شتاب ثابت",
    "unclear": [],
}, ensure_ascii=False)


def test_valid_reading_is_returned(monkeypatch):
    monkeypatch.setattr(vision, "_post_chat", lambda payload: _gateway_reply(GOOD))
    out = vision.read_image("Zm9v", subject="فیزیک", user_text="توضیحش بده")
    assert out["kind"] == "chart"
    assert out["verbatim"] == ["زمان (s)", "سرعت (m/s)", "10"]
    assert out["query"] == "نمودار سرعت زمان شتاب ثابت"


def test_truncated_finish_reason_is_rejected(monkeypatch):
    calls = []

    def fake(payload):
        calls.append(payload)
        return _gateway_reply(GOOD, finish="length")

    monkeypatch.setattr(vision, "_post_chat", fake)
    with pytest.raises(vision.VisionError):
        vision.read_image("Zm9v")
    assert len(calls) == 2, "must retry exactly once before giving up"


def test_malformed_json_is_rejected(monkeypatch):
    monkeypatch.setattr(vision, "_post_chat", lambda payload: _gateway_reply("نه JSON"))
    with pytest.raises(vision.VisionError):
        vision.read_image("Zm9v")


def test_code_fenced_json_is_accepted(monkeypatch):
    fenced = f"```json\n{GOOD}\n```"
    monkeypatch.setattr(vision, "_post_chat", lambda payload: _gateway_reply(fenced))
    assert vision.read_image("Zm9v")["kind"] == "chart"


def test_unreadable_is_a_valid_outcome_with_empty_verbatim(monkeypatch):
    body = json.dumps({"kind": "unreadable", "reading": "تصویر تار است",
                       "subject": "", "data": {}, "verbatim": [],
                       "query": "", "unclear": ["کل تصویر"]}, ensure_ascii=False)
    monkeypatch.setattr(vision, "_post_chat", lambda payload: _gateway_reply(body))
    assert vision.read_image("Zm9v")["kind"] == "unreadable"


def test_empty_verbatim_on_a_readable_kind_is_rejected(monkeypatch):
    body = json.loads(GOOD)
    body["verbatim"] = []
    payload = json.dumps(body, ensure_ascii=False)
    monkeypatch.setattr(vision, "_post_chat", lambda p: _gateway_reply(payload))
    with pytest.raises(vision.VisionError):
        vision.read_image("Zm9v")


def test_unknown_kind_is_rejected(monkeypatch):
    body = json.loads(GOOD)
    body["kind"] = "diagram"
    payload = json.dumps(body, ensure_ascii=False)
    monkeypatch.setattr(vision, "_post_chat", lambda p: _gateway_reply(payload))
    with pytest.raises(vision.VisionError):
        vision.read_image("Zm9v")


def test_image_is_sent_as_a_data_url_content_part(monkeypatch):
    seen = {}

    def fake(payload):
        seen.update(payload)
        return _gateway_reply(GOOD)

    monkeypatch.setattr(vision, "_post_chat", fake)
    vision.read_image("QUJD", mime="image/png")
    parts = seen["messages"][0]["content"]
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"] == "data:image/png;base64,QUJD"


def test_revise_reading_sends_no_image(monkeypatch):
    seen = {}
    revised = json.loads(GOOD)
    revised["query"] = "آونگ ساده دورهٔ تناوب"

    def fake(payload):
        seen.update(payload)
        return _gateway_reply(json.dumps(revised, ensure_ascii=False))

    monkeypatch.setattr(vision, "_post_chat", fake)
    out = vision.revise_reading(json.loads(GOOD), "این آونگ است نه فنر",
                                subject="فیزیک")
    content = seen["messages"][0]["content"]
    assert isinstance(content, str), "revision is text-only; no content parts"
    assert out["query"] == "آونگ ساده دورهٔ تناوب"


def test_ingest_and_tutor_use_separate_models(monkeypatch):
    page = json.dumps({"page_kind": "other", "questions": [], "answers": []})
    # The defaults may coincide; each path must still read its own setting.
    monkeypatch.setattr(vision, "INGEST_VISION_MODEL", "ingest-model")
    monkeypatch.setattr(vision, "VISION_MODEL", "tutor-model")
    models = []
    monkeypatch.setattr(vision, "_post_chat", lambda p: (models.append(p["model"]), _gateway_reply(page))[1])
    vision.read_page_json(b"png", "prompt")
    assert models == ["ingest-model"]

    models.clear()
    monkeypatch.setattr(vision, "_post_chat", lambda p: (models.append(p["model"]), _gateway_reply(GOOD))[1])
    vision.read_image("Zm9v", subject="فیزیک")
    assert models == ["tutor-model"]


# ---- structured image teaching fields (topics / questions / grade_hint) -----
STRUCTURED = {
    "kind": "problem",
    "reading": "چند سؤال عربی از نقش کلمات",
    "subject": "عربی",
    "grade_hint": "پایه یازدهم",
    "topics": ["محل اعرابی و نقش کلمات", "  ", "جمع مکسر"],
    "questions": [
        {"num": "۱", "summary": "اعراب‌گذاری جمله", "topic": "نقش کلمات"},
        {"num": "۲", "summary": "ترجمهٔ جمله"},
        "not-a-dict",
    ],
    "data": {},
    "verbatim": ["اکتب", "القلم"],
    "query": "محل اعرابی نقش کلمات",
    "unclear": [],
}


def test_structured_fields_are_normalized(monkeypatch):
    monkeypatch.setattr(
        vision, "_post_chat",
        lambda p: _gateway_reply(json.dumps(STRUCTURED, ensure_ascii=False)))
    out = vision.read_image("Zm9v", subject="عربی")
    assert out["topics"] == ["محل اعرابی و نقش کلمات", "جمع مکسر"]
    assert out["grade_hint"] == "11"
    assert out["questions"] == [
        {"num": "۱", "summary": "اعراب‌گذاری جمله", "topic": "نقش کلمات"},
        {"num": "۲", "summary": "ترجمهٔ جمله", "topic": ""},
    ]


def test_old_payload_without_structured_fields_stays_compatible(monkeypatch):
    monkeypatch.setattr(vision, "_post_chat", lambda p: _gateway_reply(GOOD))
    out = vision.read_image("Zm9v")
    assert out["topics"] == []
    assert out["questions"] == []
    assert out["grade_hint"] == ""


@pytest.mark.parametrize("raw, expected", [
    ("10", "10"), ("۱۰", "10"), ("دهم", "10"), ("پایه دهم", "10"),
    ("11", "11"), ("یازدهم", "11"), ("پایه یازدهم", "11"),
    ("12", "12"), ("۱۲", "12"), ("دوازدهم", "12"), ("پایه دوازدهم", "12"),
    ("other", "other"), ("پنجم", "other"), ("ششم", "other"),
    ("هفتم", "other"), ("هشتم", "other"), ("نهم", "other"),
    ("ابتدایی", "other"), ("متوسطه اول", "other"), ("متوسطهٔ اول", "other"),
    ("", ""), ("نمی‌دانم", ""), (None, ""),
])
def test_grade_hint_is_folded_to_the_supported_values(raw, expected):
    body = dict(STRUCTURED, grade_hint=raw)
    out = vision._validate(body)
    assert out["grade_hint"] == expected


def test_topics_and_questions_are_capped():
    body = dict(STRUCTURED,
                topics=[f"مبحث {i}" for i in range(10)],
                questions=[{"num": str(i), "summary": "s", "topic": "t"}
                           for i in range(25)])
    out = vision._validate(body)
    assert len(out["topics"]) == 6
    assert len(out["questions"]) == 15


def test_read_image_repairs_single_backslash_latex(monkeypatch):
    raw = (r'{"kind": "problem", "reading": "حل $4 \times 10$", '
           r'"subject": "فیزیک", "grade_hint": "10", "topics": ["$\\frac{1}{2}$"], '
           r'"questions": [], "data": {}, "verbatim": ["$\frac{1}{2}$"], '
           r'"query": "$x \times 10$", "unclear": []}')
    monkeypatch.setattr(vision, "_post_chat", lambda p: _gateway_reply(raw))
    out = vision.read_image("Zm9v", subject="فیزیک")
    assert r"\times" in out["reading"]
    assert r"\frac" in out["verbatim"][0]
    assert "\t" not in out["reading"] and "\f" not in out["verbatim"][0]


def test_revise_reading_repairs_single_backslash_latex(monkeypatch):
    raw = (r'{"kind": "problem", "reading": "$4 \times 10$", '
           r'"subject": "فیزیک", "grade_hint": "10", "topics": ["محاسبه"], '
           r'"questions": [], "data": {}, "verbatim": ["$4 \times 10$"], '
           r'"query": "$4 \times 10$", "unclear": []}')
    monkeypatch.setattr(vision, "_post_chat", lambda p: _gateway_reply(raw))
    out = vision.revise_reading(json.loads(GOOD), "عدد ۴ است", subject="فیزیک")
    assert r"\times" in out["query"]
