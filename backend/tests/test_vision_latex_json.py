"""LaTeX backslashes in the vision model's JSON reply: repair before parsing.
No network: the gateway call is patched."""
import json

import pytest

from ai.rag import vision
from ai.rag.vision import _latex_safe_json


def _b(raw):
    return json.loads(_latex_safe_json(raw))["b"]


def test_times_is_not_turned_into_tab():
    out = _b(r'{"b": "$4 \times 10^{-2}$"}')
    assert out == r"$4 \times 10^{-2}$"
    assert "\t" not in out


def test_frac_mathrm_and_percent_preserved():
    out = _b(r'{"b": "$\frac{1}{2}$ و $\mathrm{H_2O}$ و 5\%"}')
    assert out == r"$\frac{1}{2}$ و $\mathrm{H_2O}$ و 5\%"
    assert "\f" not in out


def test_real_newline_before_persian_letter_kept():
    assert _b(r'{"b": "خط اول\nخط دوم"}') == "خط اول\nخط دوم"


def test_already_doubled_unchanged():
    assert _b(r'{"b": "$\\times$"}') == r"$\times$"


def test_plain_and_quotes():
    assert _b('{"b": "ا"}') == "ا"
    assert _b(r'{"b": "say \"hi\""}') == 'say "hi"'


def test_unicode_and_slash_escapes_kept():
    assert _b(r'{"b": "ا a\/b"}') == "ا a/b"


def test_other_escapes_doubled():
    assert _b(r'{"b": "\alpha \~ \, \{ \cdot"}') == r"\alpha \~ \, \{ \cdot"


def test_json_escape_before_non_letter_kept():
    assert _b(r'{"b": "x\n1\t2 \r."}') == "x\n1\t2 \r."


def test_read_page_json_repairs_single_backslash(monkeypatch):
    content = r'{"page_kind": "questions", "questions": [{"label": "1", "body_md": "$4 \times 10$", "max_score": 1}], "answers": []}'
    monkeypatch.setattr(vision, "_post_chat", lambda payload: {
        "choices": [{"finish_reason": "stop", "message": {"content": content}}]})
    data = vision.read_page_json(b"png", "prompt")
    body = data["questions"][0]["body_md"]
    assert r"\times" in body
    assert "\t" not in body
