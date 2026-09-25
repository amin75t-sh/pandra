#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RAG-005: a stream that did not finish properly is a failure, not a short answer.

Before this, `chat_stream` treated three different breakages as success: the
connection closing before `data: [DONE]`, a frame that is not valid JSON (skipped
silently, so words vanished from the middle of an answer), and the model hitting
its token budget (`finish_reason: "length"`, which the comment on
`_answer_max_tokens` records actually happening in production). Each produced a
half answer that was saved — usually still labelled `grounded`, because the
citation had already been emitted before the cut.
"""
import http.client
import json

import pytest

import ai.rag.clients as clients
from ai.rag.clients import StreamIncomplete


class _Stream:
    """A urlopen() result that yields canned SSE lines, then optionally breaks."""

    def __init__(self, lines, explode=None):
        self._lines = [(l + "\n").encode("utf-8") for l in lines]
        self._explode = explode

    def __iter__(self):
        yield from self._lines
        if self._explode is not None:
            raise self._explode

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _serve(monkeypatch, lines, explode=None):
    monkeypatch.setattr(clients.urllib.request, "urlopen",
                        lambda req, timeout=None: _Stream(lines, explode))


def _chunk(content, finish=None):
    return "data: " + json.dumps(
        {"choices": [{"index": 0, "delta": {"content": content},
                      "finish_reason": finish}]}, ensure_ascii=False)


def _collect(**kw):
    return "".join(clients.chat_stream([{"role": "user", "content": "x"}], **kw))


# ---- the happy paths stay happy -------------------------------------------
def test_a_stream_ending_in_done_is_complete(monkeypatch):
    _serve(monkeypatch, [_chunk("سلام "), _chunk("دنیا", "stop"), "data: [DONE]"])
    assert _collect() == "سلام دنیا"


def test_done_without_any_finish_reason_is_complete(monkeypatch):
    """Some gateways never send finish_reason; [DONE] is then the terminal marker."""
    _serve(monkeypatch, [_chunk("سلام"), "data: [DONE]"])
    assert _collect() == "سلام"


def test_stop_without_done_is_complete(monkeypatch):
    """...and some omit [DONE] but do say `stop`."""
    _serve(monkeypatch, [_chunk("سلام", "stop")])
    assert _collect() == "سلام"


def test_keepalive_comments_and_empty_data_are_ignored(monkeypatch):
    _serve(monkeypatch, [": OPENROUTER PROCESSING", "data: ", _chunk("سلام", "stop"),
                         "data: [DONE]"])
    assert _collect() == "سلام"


# ---- the three breakages ---------------------------------------------------
def test_a_connection_closed_before_the_end_is_incomplete(monkeypatch):
    _serve(monkeypatch, [_chunk("نصف "), _chunk("پاسخ")])
    with pytest.raises(StreamIncomplete) as err:
        _collect()
    assert err.value.reason == "no_terminal_marker"


def test_a_transport_level_cut_is_incomplete(monkeypatch):
    """A chunked body cut mid-frame surfaces from http.client, not as a clean end."""
    _serve(monkeypatch, [_chunk("نصف")], explode=http.client.IncompleteRead(b""))
    with pytest.raises(StreamIncomplete) as err:
        _collect()
    assert err.value.reason == "transport_cut"


def test_hitting_the_token_budget_is_incomplete(monkeypatch):
    _serve(monkeypatch, [_chunk("جملهٔ نیمه‌", "length"), "data: [DONE]"])
    with pytest.raises(StreamIncomplete) as err:
        _collect()
    assert err.value.reason == "length"


def test_a_content_filter_stop_is_incomplete(monkeypatch):
    _serve(monkeypatch, [_chunk("...", "content_filter"), "data: [DONE]"])
    with pytest.raises(StreamIncomplete):
        _collect()


def test_a_malformed_frame_is_incomplete_not_skipped(monkeypatch):
    """Skipping it silently deleted words from the middle of the answer."""
    _serve(monkeypatch, [_chunk("اول "), "data: {not json", _chunk("آخر", "stop"),
                         "data: [DONE]"])
    with pytest.raises(StreamIncomplete) as err:
        _collect()
    assert err.value.reason == "malformed_frame"


def test_an_error_object_on_http_200_is_incomplete(monkeypatch):
    _serve(monkeypatch, ['data: {"error": {"message": "upstream exploded"}}'])
    with pytest.raises(StreamIncomplete) as err:
        _collect()
    assert err.value.reason == "provider_error"


def test_an_empty_answer_is_incomplete(monkeypatch):
    _serve(monkeypatch, ["data: [DONE]"])
    with pytest.raises(StreamIncomplete) as err:
        _collect()
    assert err.value.reason == "empty"


def test_the_raw_provider_text_is_not_in_the_user_facing_message(monkeypatch):
    """The exception message may be logged; `user_message` is what a learner sees."""
    _serve(monkeypatch, ['data: {"error": {"message": "sk-live-secret upstream"}}'])
    with pytest.raises(StreamIncomplete) as err:
        _collect()
    assert "sk-live" not in err.value.user_message
    assert "upstream" not in err.value.user_message


# ---- opt-out for callers that salvage partial output ----------------------
def test_non_strict_callers_keep_the_old_tolerant_behaviour(monkeypatch):
    """The roadmap planner reconstructs a roadmap from whatever nodes closed, so it
    opts out; the breakage is still logged."""
    _serve(monkeypatch, [_chunk("نصف "), "data: {not json", _chunk("پاسخ")])
    assert _collect(strict=False) == "نصف پاسخ"
