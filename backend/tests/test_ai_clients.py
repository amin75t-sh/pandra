#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ai.rag.clients is the one door to every AI provider.

Every service is configured the same way (<NAME>_URL / _API_KEY / _PROXY /
_TIMEOUT), and callers that used to hand-roll requests — vision, the book OCR
tools — now go through it, so auth, proxies and completion checks cannot drift
between copies again.
"""
import json

import pytest

import ai.rag.clients as clients


class _Stream:
    """A urlopen() result that yields canned SSE lines."""

    def __init__(self, lines):
        self._lines = [(l + "\n").encode("utf-8") for l in lines]

    def __iter__(self):
        return iter(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _sse(*deltas, finish="stop"):
    lines = [f'data: {json.dumps({"choices": [{"delta": {"content": d}}]})}' for d in deltas]
    lines.append(f'data: {json.dumps({"choices": [{"delta": {}, "finish_reason": finish}]})}')
    lines.append("data: [DONE]")
    return lines


# ---- Service: one config shape for every provider ----------------------------

def test_service_reads_the_same_four_settings(monkeypatch):
    monkeypatch.setenv("FOO_URL", "https://foo.example/v1")
    monkeypatch.setenv("FOO_API_KEY", "k")
    monkeypatch.setenv("FOO_PROXY", "http://proxy:3128")
    monkeypatch.setenv("FOO_TIMEOUT", "7")

    svc = clients._service("FOO")

    assert svc == clients.Service("https://foo.example/v1", "k", "http://proxy:3128", 7)
    assert svc.headers() == {"Authorization": "Bearer k"}


def test_service_without_key_or_proxy_is_plain(monkeypatch):
    monkeypatch.setenv("FOO_URL", "http://local:1")
    for name in ("FOO_API_KEY", "FOO_PROXY", "FOO_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)

    svc = clients._service("FOO", timeout=30)

    assert (svc.api_key, svc.proxy, svc.timeout) == (None, None, 30)
    assert svc.headers() == {}


def test_legacy_key_name_is_honoured_but_loses_to_the_new_one(monkeypatch):
    monkeypatch.setenv("FOO_URL", "u")
    monkeypatch.delenv("FOO_API_KEY", raising=False)
    monkeypatch.setenv("OLD_KEY", "legacy")
    assert clients._service("FOO", legacy_key="OLD_KEY").api_key == "legacy"
    monkeypatch.setenv("FOO_API_KEY", "new")
    assert clients._service("FOO", legacy_key="OLD_KEY").api_key == "new"


def test_a_service_proxy_applies_to_that_service_only(monkeypatch):
    calls = []
    monkeypatch.setattr(clients, "_post",
                        lambda url, payload, **kw: calls.append((url, kw)) or {})
    proxied = clients.Service("https://a.example", "k", "http://proxy:3128", 9)
    direct = clients.Service("https://b.example", None, None, 5)

    clients._call(proxied, {})
    clients._call(direct, {}, timeout=2)

    assert calls[0] == ("https://a.example", {"timeout": 9, "proxy": "http://proxy:3128",
                                              "headers": {"Authorization": "Bearer k"},
                                              "attempts": None})
    assert calls[1] == ("https://b.example", {"timeout": 2, "proxy": None,
                                              "headers": {}, "attempts": None})


# ---- chat: per-call model / reasoning overrides ------------------------------

def test_chat_overrides_model_and_reasoning_for_one_call(monkeypatch):
    sent = {}
    monkeypatch.setattr(clients, "post_chat", lambda payload, timeout=None: sent.update(
        payload) or {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})
    monkeypatch.setattr(clients, "MODEL_NAME", "default-model")
    monkeypatch.setattr(clients, "CHAT_REASONING_EFFORT", None)

    assert clients.chat([], model="vision-model", reasoning_effort="none") == "ok"
    assert (sent["model"], sent["reasoning_effort"]) == ("vision-model", "none")

    sent.clear()
    clients.chat([])
    assert sent["model"] == "default-model" and "reasoning_effort" not in sent


# ---- ocr_image: the shared book-OCR call --------------------------------------

def test_ocr_image_sends_the_page_and_returns_the_text(monkeypatch):
    seen = {}

    def urlopen(req, timeout=None):
        seen["body"] = json.loads(req.data)
        return _Stream(_sse("متن ", "صفحه"))
    monkeypatch.setattr(clients.urllib.request, "urlopen", urlopen)

    assert clients.ocr_image("QUJD", "بخوان", model="ocr-model") == "متن صفحه"
    body = seen["body"]
    assert (body["model"], body["reasoning_effort"], body["temperature"]) == ("ocr-model", "none", 0.0)
    assert body["stream"] is True
    text, image = body["messages"][0]["content"]
    assert text == {"type": "text", "text": "بخوان"}
    assert image["image_url"]["url"] == "data:image/jpeg;base64,QUJD"


def test_ocr_image_retries_a_cut_page_then_succeeds(monkeypatch):
    replies = iter([_sse("نیمه", finish="length"), _sse("صفحهٔ کامل")])
    monkeypatch.setattr(clients.urllib.request, "urlopen",
                        lambda req, timeout=None: _Stream(next(replies)))
    monkeypatch.setattr(clients.time, "sleep", lambda s: None)

    assert clients.ocr_image("x", "p", model="m", attempts=2) == "صفحهٔ کامل"


def test_ocr_image_never_returns_a_partial_page(monkeypatch):
    monkeypatch.setattr(clients.urllib.request, "urlopen",
                        lambda req, timeout=None: _Stream(_sse("نیمه", finish="length")))
    monkeypatch.setattr(clients.time, "sleep", lambda s: None)

    with pytest.raises(clients.StreamIncomplete):
        clients.ocr_image("x", "p", model="m", attempts=2)


# ---- vision goes through the public seam ---------------------------------------

def test_vision_posts_through_post_chat(monkeypatch):
    from ai.rag import vision
    got = {}
    monkeypatch.setattr(vision, "post_chat",
                        lambda payload, timeout=None: got.update(timeout=timeout) or {"ok": 1})

    assert vision._post_chat({"model": "v"}) == {"ok": 1}
    assert got["timeout"] == vision.VISION_TIMEOUT_S
