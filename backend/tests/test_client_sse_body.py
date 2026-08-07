#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A non-streaming POST that comes back as SSE must still parse.

The chat gateway's ag/gemini-* routes answer with `chat.completion.chunk`
frames even when `stream` is not requested. The body then starts with "data:",
so `json.JSONDecoder().raw_decode` failed on character 0 and every chat()
caller — lesson, quiz, query normalizer, subject router — saw
`JSONDecodeError: Expecting value: line 1 column 1 (char 0)` on an HTTP 200.
Observed in production on POST /api/roadmaps/{id}/items/{node}/lesson (502).
"""
import json

import pytest

import ai.rag.clients as clients


class _Resp:
    status = 200

    def __init__(self, text):
        self._body = text.encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _frame(**kw):
    return "data: " + json.dumps(kw, ensure_ascii=False)


def _sse(*frames):
    return "\n".join(list(frames) + ["data: [DONE]", ""])


def _serve(monkeypatch, text):
    monkeypatch.setattr(clients.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp(text))


def _chunk(content, finish=None):
    return _frame(id="c1", object="chat.completion.chunk", model="ag/gemini-3.5-flash-low",
                  choices=[{"index": 0, "delta": {"content": content},
                            "finish_reason": finish}])


def test_sse_deltas_are_folded_into_a_completion(monkeypatch):
    _serve(monkeypatch, _sse(_chunk("سلام "), _chunk("دنیا", finish="stop")))
    resp = clients._post("http://test.invalid/chat", {})
    assert resp["choices"][0]["message"]["content"] == "سلام دنیا"
    assert resp["choices"][0]["finish_reason"] == "stop"
    assert resp["model"] == "ag/gemini-3.5-flash-low"


def test_chat_returns_the_streamed_text(monkeypatch):
    """The real failure was one level up: chat() reads choices[0].message."""
    _serve(monkeypatch, _sse(_chunk('{"title": '), _chunk('"درس"}', finish="stop")))
    assert clients.chat([{"role": "user", "content": "x"}]) == '{"title": "درس"}'


def test_usage_is_carried_over_when_the_gateway_sends_it(monkeypatch):
    _serve(monkeypatch, _sse(_chunk("متن", finish="stop"),
                             _frame(id="c1", choices=[], usage={"total_tokens": 42})))
    assert clients._post("http://test.invalid/chat", {})["usage"]["total_tokens"] == 42


def test_frames_carrying_whole_messages_also_work(monkeypatch):
    """A gateway that streams unasked may send `message` rather than `delta`."""
    _serve(monkeypatch, _sse(_frame(id="c1", choices=[
        {"index": 0, "message": {"role": "assistant", "content": "پاسخ"},
         "finish_reason": "stop"}])))
    assert clients._post("http://test.invalid/chat", {})["choices"][0]["message"]["content"] == "پاسخ"


def test_empty_sse_content_is_reported_not_hidden(monkeypatch, caplog):
    """Gemini routes burn the budget on hidden reasoning; an empty answer must
    be visible in the log instead of arriving as a silent empty string."""
    _serve(monkeypatch, _sse(_frame(id="c1", choices=[
        {"index": 0, "delta": {"reasoning_content": "..."}, "finish_reason": "length"}])))
    with caplog.at_level("WARNING"):
        resp = clients._post("http://test.invalid/chat", {})
    assert resp["choices"][0]["message"]["content"] == ""
    assert "SSE body carried no content" in caplog.text


def test_plain_json_bodies_are_untouched(monkeypatch):
    """oc/* routes return a plain object (plus the gateway's trailing [DONE])."""
    _serve(monkeypatch, json.dumps({
        "id": "x", "choices": [{"message": {"role": "assistant", "content": "سلام"}}],
        "usage": {"total_tokens": 7}}) + "\ndata: [DONE]\n")
    assert clients.chat([{"role": "user", "content": "x"}]) == "سلام"


def test_a_body_that_is_neither_still_raises(monkeypatch):
    """No silent success on genuinely broken output."""
    _serve(monkeypatch, "<html>502 upstream</html>")
    with pytest.raises(json.JSONDecodeError):
        clients._post("http://test.invalid/chat", {})


def test_data_prefixed_body_with_no_usable_frame_raises(monkeypatch):
    _serve(monkeypatch, "data: not-json\ndata: [DONE]\n")
    with pytest.raises(json.JSONDecodeError):
        clients._post("http://test.invalid/chat", {})
