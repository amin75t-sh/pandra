#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FarazSMS sender + sender selection. No network — urlopen is stubbed."""
import io
import json
from urllib.error import HTTPError, URLError

import pytest

from backend.app.config import settings
from backend.app.services import otp_service
from backend.app.services.otp_service import (DevLogSender, FarazSmsSender, SmsSendError,
                                              to_local_mobile)


class _Response(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *exc): return False


def _sender():
    return FarazSmsSender(api_key="KEY", pattern_code="PAT", line_number="90008361")


def _stub_urlopen(monkeypatch, body=None, exc=None):
    seen = {}

    def fake(request, timeout=None):
        seen["request"] = request
        if exc is not None:
            raise exc
        return _Response(json.dumps(body).encode("utf-8"))

    monkeypatch.setattr(otp_service.urllib.request, "urlopen", fake)
    return seen


def test_to_local_mobile():
    assert to_local_mobile("+989123456789") == "09123456789"


def test_send_posts_pattern_body(monkeypatch):
    seen = _stub_urlopen(monkeypatch, {"status": "success", "data": 42, "messages": None})
    _sender().send("+989123456789", "01234")
    req = seen["request"]
    assert req.full_url == "https://api.iranpayamak.com/ws/v1/sms/pattern"
    assert req.get_header("Api-key") == "KEY"
    assert json.loads(req.data) == {
        "code": "PAT", "recipient": "09123456789", "attributes": {"code": "01234"},
        "line_number": "90008361", "number_format": "english",
    }


def test_status_error_raises(monkeypatch):
    _stub_urlopen(monkeypatch, {"status": "error", "data": None, "message": "اعتبار کافی نیست"})
    with pytest.raises(SmsSendError, match="اعتبار"):
        _sender().send("+989123456789", "01234")


def test_http_error_raises(monkeypatch):
    err = HTTPError("u", 400, "Bad Request", {}, io.BytesIO(b'{"status":"error","message":"bad line"}'))
    _stub_urlopen(monkeypatch, exc=err)
    with pytest.raises(SmsSendError, match="400.*bad line"):
        _sender().send("+989123456789", "01234")


def test_unreachable_raises(monkeypatch):
    _stub_urlopen(monkeypatch, exc=URLError("timed out"))
    with pytest.raises(SmsSendError, match="unreachable"):
        _sender().send("+989123456789", "01234")


def test_selector(monkeypatch):
    monkeypatch.setattr(settings, "OTP_SENDER", "dev_log")
    assert isinstance(otp_service.get_sms_sender(), DevLogSender)

    monkeypatch.setattr(settings, "OTP_SENDER", "farazsms")
    monkeypatch.setattr(settings, "FARAZSMS_API_KEY", "")
    with pytest.raises(SmsSendError, match="FARAZSMS_API_KEY"):
        otp_service.get_sms_sender()

    monkeypatch.setattr(settings, "FARAZSMS_API_KEY", "KEY")
    monkeypatch.setattr(settings, "FARAZSMS_PATTERN_CODE", "PAT")
    monkeypatch.setattr(settings, "FARAZSMS_LINE_NUMBER", "90008361")
    assert isinstance(otp_service.get_sms_sender(), FarazSmsSender)


def test_generated_code_has_no_leading_zero():
    for _ in range(2000):
        code = otp_service.generate_code(5)
        assert len(code) == 5 and code[0] != "0", code
