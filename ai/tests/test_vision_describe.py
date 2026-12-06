import pytest
from ai.rag import vision
from ai.config.prompts import render_prompt

def _reply(content, finish="stop"):
    return {"choices": [{"finish_reason": finish, "message": {"content": content}}]}

def test_describe_figure_returns_description_and_labels(monkeypatch):
    monkeypatch.setattr(vision, "_post_chat", lambda payload: _reply(
        '{"description": "دو متوازی‌الاضلاع با خطوط d1 و d2", "labels": ["d1", "d2"]}'))
    out = vision.describe_figure("AAAA", prompt="p")
    assert out == {"description": "دو متوازی‌الاضلاع با خطوط d1 و d2", "labels": ["d1", "d2"]}

def test_describe_figure_rejects_truncated_reply(monkeypatch):
    monkeypatch.setattr(vision, "_post_chat", lambda payload: _reply("{}", finish="length"))
    with pytest.raises(vision.VisionError):
        vision.describe_figure("AAAA", prompt="p")

def test_describe_figure_allows_empty_description_for_unreadable(monkeypatch):
    monkeypatch.setattr(vision, "_post_chat", lambda payload: _reply(
        '{"description": "", "labels": []}'))
    assert vision.describe_figure("AAAA", prompt="p")["description"] == ""

def test_figure_describer_prompt_renders_and_forbids_invention():
    text = render_prompt("figure_describer.system")
    assert "description" in text and "حدس" in text
