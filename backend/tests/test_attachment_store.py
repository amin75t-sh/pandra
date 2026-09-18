# backend/tests/test_attachment_store.py
import io
import time

import pytest
from PIL import Image

from backend.app.config import settings
from backend.app.services import attachment_store as store


@pytest.fixture(autouse=True)
def _tmp_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ATTACHMENT_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ATTACHMENT_URL_SECRET", "test-secret")
    yield


def _png(w=2400, h=1200) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 120, 90)).save(buf, format="PNG")
    return buf.getvalue()


def test_saves_and_normalizes_to_jpeg():
    meta = store.save_upload("u1", _png())
    assert meta["mime"] == "image/jpeg"
    assert len(meta["sha256"]) == 64
    assert store.read_bytes(meta["id"])[:2] == b"\xff\xd8", "stored file is a JPEG"


def test_downscales_the_long_edge():
    meta = store.save_upload("u1", _png(2400, 1200))
    assert meta["width"] == settings.ATTACHMENT_MAX_EDGE
    assert meta["height"] == settings.ATTACHMENT_MAX_EDGE // 2


def test_small_image_is_not_upscaled():
    meta = store.save_upload("u1", _png(400, 300))
    assert (meta["width"], meta["height"]) == (400, 300)


def test_rejects_a_non_image():
    with pytest.raises(store.UploadRejected):
        store.save_upload("u1", b"not an image at all, just bytes")


def test_rejects_oversized_input(monkeypatch):
    monkeypatch.setattr(settings, "ATTACHMENT_MAX_BYTES", 100)
    with pytest.raises(store.UploadRejected):
        store.save_upload("u1", _png())


def test_rejects_a_decompression_bomb(monkeypatch):
    """A highly-compressed image can declare pixel dimensions far past
    Pillow's bomb threshold while staying tiny in bytes — under the 5MB cap.
    That must become a Persian UploadRejected, not an unhandled 500."""
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100 * 100)
    with pytest.raises(store.UploadRejected):
        store.save_upload("u1", _png(2000, 2000))


def test_exif_is_dropped():
    """Re-encoding must not carry EXIF through — student photos can hold GPS."""
    buf = io.BytesIO()
    img = Image.new("RGB", (800, 600), (1, 2, 3))
    exif = img.getexif()
    exif[271] = "TestCamera"
    # GPS lives in the sub-IFD at 0x8825, not in IFD0 — populate it so the
    # assertion actually covers the threat the docstring names.
    exif.get_ifd(0x8825)[2] = (35.0, 41.0, 0.0)
    img.save(buf, format="JPEG", exif=exif)
    meta = store.save_upload("u1", buf.getvalue())
    stored = Image.open(io.BytesIO(store.read_bytes(meta["id"])))
    assert not dict(stored.getexif()), "EXIF must not survive the re-encode"
    assert not dict(stored.getexif().get_ifd(0x8825)), \
        "GPS sub-IFD must not survive the re-encode"


def test_signed_url_round_trips():
    meta = store.save_upload("u1", _png(400, 300))
    url = store.signed_path(meta["id"])
    assert url.startswith(f"/api/app/tutor/attachments/{meta['id']}?exp=")
    qs = dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&"))
    assert store.verify(meta["id"], qs["exp"], qs["sig"]) is True


def test_signature_for_another_attachment_is_rejected():
    a = store.save_upload("u1", _png(400, 300))
    b = store.save_upload("u1", _png(400, 300))
    qs = dict(p.split("=", 1)
              for p in store.signed_path(a["id"]).split("?", 1)[1].split("&"))
    assert store.verify(b["id"], qs["exp"], qs["sig"]) is False


def test_expired_signature_is_rejected():
    meta = store.save_upload("u1", _png(400, 300))
    past = str(int(time.time()) - 5)
    sig = store._sign(meta["id"], past)
    assert store.verify(meta["id"], past, sig) is False


def test_malformed_signature_is_denied_not_raised():
    """hmac.compare_digest raises TypeError on a non-ASCII str; verify() must
    swallow that into a plain False, since it is the access-control decision."""
    meta = store.save_upload("u1", _png(400, 300))
    exp = str(int(time.time()) + 60)
    assert store.verify(meta["id"], exp, "Ω") is False  # "Ω"


def test_delete_removes_the_file():
    meta = store.save_upload("u1", _png(400, 300))
    store.delete_file(meta["id"])
    with pytest.raises(FileNotFoundError):
        store.read_bytes(meta["id"])
