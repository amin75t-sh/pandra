"""The tutor's image reader falls back to a second model when the first is down.
No network: the gateway call is patched."""
import json
import urllib.error

import pytest

from ai.rag import vision

GOOD = {"kind": "problem", "reading": "قایق ۴۰۰ کیلوگرمی", "subject": "فیزیک", "data": {},
        "verbatim": ["400 kg"], "query": "قانون دوم نیوتن", "unclear": []}


def _reply(content, finish="stop"):
    return {"choices": [{"finish_reason": finish, "message": {"content": content}}]}


def _gateway(script):
    """Answer each call from `script[model]`, a list of replies or exceptions."""
    calls = []

    def post(payload):
        calls.append(payload["model"])
        r = script[payload["model"]].pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    return post, calls


@pytest.fixture
def models(monkeypatch):
    monkeypatch.setattr(vision, "VISION_MODEL", "cx/primary")
    monkeypatch.setattr(vision, "VISION_FALLBACK_MODEL", "arv/fallback")


def test_primary_answers_and_fallback_is_never_called(monkeypatch, models):
    post, calls = _gateway({"cx/primary": [_reply(json.dumps(GOOD))]})
    monkeypatch.setattr(vision, "_post_chat", post)
    assert vision.read_image("AAAA")["verbatim"] == ["400 kg"]
    assert calls == ["cx/primary"]


def test_a_gateway_error_goes_straight_to_the_fallback(monkeypatch, models):
    down = urllib.error.HTTPError("u", 503, "Service Unavailable", {}, None)
    post, calls = _gateway({"cx/primary": [down], "arv/fallback": [_reply(json.dumps(GOOD))]})
    monkeypatch.setattr(vision, "_post_chat", post)
    assert vision.read_image("AAAA")["kind"] == "problem"
    assert calls == ["cx/primary", "arv/fallback"]


def test_two_bad_replies_from_the_primary_then_the_fallback(monkeypatch, models):
    cut = _reply('{"kind": "pro', finish="length")
    post, calls = _gateway({"cx/primary": [cut, cut], "arv/fallback": [_reply(json.dumps(GOOD))]})
    monkeypatch.setattr(vision, "_post_chat", post)
    assert vision.read_image("AAAA")["kind"] == "problem"
    assert calls == ["cx/primary", "cx/primary", "arv/fallback"]


def test_the_fallback_failing_too_raises(monkeypatch, models):
    down = urllib.error.HTTPError("u", 503, "Service Unavailable", {}, None)
    post, _ = _gateway({"cx/primary": [down], "arv/fallback": [down]})
    monkeypatch.setattr(vision, "_post_chat", post)
    with pytest.raises(urllib.error.HTTPError):
        vision.read_image("AAAA")


def test_no_fallback_configured_keeps_the_old_behaviour(monkeypatch, models):
    monkeypatch.setattr(vision, "VISION_FALLBACK_MODEL", "")
    down = urllib.error.HTTPError("u", 503, "Service Unavailable", {}, None)
    post, calls = _gateway({"cx/primary": [down]})
    monkeypatch.setattr(vision, "_post_chat", post)
    with pytest.raises(urllib.error.HTTPError):
        vision.read_image("AAAA")
    assert calls == ["cx/primary"]
