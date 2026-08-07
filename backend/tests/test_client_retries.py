#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Retry behaviour of ai.rag.clients._post on transient transport failures.

A real «مثلثات» debug run died mid-embedding with http.client.RemoteDisconnected
when the embedding gateway dropped the socket. That exception is a
ConnectionResetError (an OSError), NOT a urllib URLError, so it escaped the retry
loop and killed the whole request instead of being retried like any other blip.
"""
from http.client import RemoteDisconnected

import pytest

import ai.rag.clients as clients


class _Resp:
    status = 200

    def __init__(self, body=b'{"ok": true}'):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch):
    monkeypatch.setattr(clients.time, "sleep", lambda s: None)
    # conftest pins RAG_HTTP_MAX_ATTEMPTS=1 so a test that escapes its mock fails
    # fast; these tests are about the retry loop itself, so restore the default.
    monkeypatch.setattr(clients, "_MAX_ATTEMPTS", 4)
    yield


def test_post_retries_after_dropped_socket(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RemoteDisconnected("Remote end closed connection")
        return _Resp()

    monkeypatch.setattr(clients.urllib.request, "urlopen", fake_urlopen)
    assert clients._post("http://test.invalid/embed", {}) == {"ok": True}
    assert calls["n"] == 2


def test_post_gives_up_after_max_attempts(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        raise RemoteDisconnected("Remote end closed connection")

    monkeypatch.setattr(clients.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(RemoteDisconnected):
        clients._post("http://test.invalid/embed", {})
    assert calls["n"] == clients._MAX_ATTEMPTS
