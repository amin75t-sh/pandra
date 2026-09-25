#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The non-streamed half of RAG-005: a cut answer is a failure there too.

The image flow (and any plain POST) builds the tutor answer through `chat()`,
which returned whatever text came back and dropped `finish_reason` on the floor.
An answer cut at the token budget was saved as a whole one. Only the two tutor
answer builders opt in (`strict=True`); the other callers of `chat()` — lesson,
quiz, normalizer, routers, planner — keep their behaviour.
"""
import json

import pytest

import ai.rag.clients as clients
import ai.rag.retrieve as retrieve_mod
from ai.rag.clients import AnswerIncomplete, StreamIncomplete


class _Resp:
    status = 200

    def __init__(self, body):
        self._body = json.dumps(body).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _serve(monkeypatch, content, finish="stop"):
    choice = {"message": {"role": "assistant", "content": content}}
    if finish is not None:
        choice["finish_reason"] = finish
    monkeypatch.setattr(clients.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp({"choices": [choice]}))


def _chat(**kw):
    return clients.chat([{"role": "user", "content": "x"}], **kw)


def test_a_finished_answer_is_returned(monkeypatch):
    _serve(monkeypatch, "پاسخ کامل.", "stop")
    assert _chat(strict=True) == "پاسخ کامل."


def test_a_missing_finish_reason_is_accepted(monkeypatch):
    """Some gateways omit it; a non-empty body is then taken as finished."""
    _serve(monkeypatch, "پاسخ.", finish=None)
    assert _chat(strict=True) == "پاسخ."


@pytest.mark.parametrize("finish", ["length", "content_filter"])
def test_a_cut_answer_raises_when_strict(monkeypatch, finish):
    _serve(monkeypatch, "جملهٔ نیمه‌", finish)
    with pytest.raises(AnswerIncomplete) as err:
        _chat(strict=True)
    assert err.value.reason == finish


def test_an_empty_answer_raises_when_strict(monkeypatch):
    _serve(monkeypatch, "", "stop")
    with pytest.raises(AnswerIncomplete) as err:
        _chat(strict=True)
    assert err.value.reason == "empty"


def test_other_callers_keep_the_tolerant_default(monkeypatch):
    _serve(monkeypatch, "جملهٔ نیمه‌", "length")
    assert _chat() == "جملهٔ نیمه‌"


def test_stream_incomplete_is_an_answer_incomplete():
    """So one `except AnswerIncomplete` covers both transports."""
    assert issubclass(StreamIncomplete, AnswerIncomplete)


@pytest.mark.parametrize("fn, args", [
    ("answer", ("q", [{"payload": {"normalized_text": "متن", "book": "ب", "page_start": 1}}])),
    ("answer_direct", ("ساده‌ترش کن",)),
])
def test_the_tutor_answer_builders_opt_in(monkeypatch, fn, args):
    seen = {}
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: seen.update(k) or "پاسخ [منبع ۱]")
    getattr(retrieve_mod, fn)(*args)
    assert seen.get("strict") is True
