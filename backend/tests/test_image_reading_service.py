import pytest

from ai.rag import vision
from backend.app.services.image_reading_service import (
    ImageReadingService, ImageUnreadable)

READING = {"kind": "chart", "reading": "نمودار سرعت-زمان", "subject": "فیزیک",
           "data": {"x_axis": "زمان"}, "verbatim": ["زمان (s)", "10"],
           "query": "نمودار سرعت زمان", "unclear": []}


class _Attachment:
    id = "abc123"
    mime = "image/jpeg"


def test_read_passes_base64_and_subject_through(monkeypatch):
    seen = {}

    def fake_read_image(b64, *, mime, subject, user_text):
        seen.update(b64=b64, mime=mime, subject=subject, user_text=user_text)
        return dict(READING)

    monkeypatch.setattr("backend.app.services.image_reading_service."
                        "attachment_store.read_bytes", lambda _id: b"ABC")
    monkeypatch.setattr(
        "backend.app.services.image_reading_service.vision.read_image",
        fake_read_image)
    out = ImageReadingService().read(_Attachment(), subject="فیزیک",
                                     user_text="توضیحش بده")
    assert out["kind"] == "chart"
    assert seen["b64"] == "QUJD"           # base64 of b"ABC"
    assert seen["subject"] == "فیزیک"


def test_unreadable_kind_raises_a_persian_error(monkeypatch):
    unreadable = dict(READING, kind="unreadable", verbatim=[],
                      reading="تصویر تار است")
    monkeypatch.setattr("backend.app.services.image_reading_service."
                        "attachment_store.read_bytes", lambda _id: b"ABC")
    monkeypatch.setattr(
        "backend.app.services.image_reading_service.vision.read_image",
        lambda *a, **k: unreadable)
    with pytest.raises(ImageUnreadable) as e:
        ImageReadingService().read(_Attachment(), subject="فیزیک", user_text="")
    assert "خوانا" in e.value.message


def test_vision_error_propagates(monkeypatch):
    monkeypatch.setattr("backend.app.services.image_reading_service."
                        "attachment_store.read_bytes", lambda _id: b"ABC")

    def boom(*a, **k):
        raise vision.VisionError("finish_reason='length'")

    monkeypatch.setattr(
        "backend.app.services.image_reading_service.vision.read_image", boom)
    with pytest.raises(vision.VisionError):
        ImageReadingService().read(_Attachment(), subject="فیزیک", user_text="")


def test_revise_rebuilds_the_query(monkeypatch):
    revised = dict(READING, query="آونگ ساده دورهٔ تناوب", reading="آونگ ساده")
    monkeypatch.setattr(
        "backend.app.services.image_reading_service.vision.revise_reading",
        lambda prev, corr, *, subject: revised)
    out = ImageReadingService().revise(READING, "این آونگ است نه فنر",
                                       subject="فیزیک")
    assert out["query"] == "آونگ ساده دورهٔ تناوب"
