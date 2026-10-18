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
