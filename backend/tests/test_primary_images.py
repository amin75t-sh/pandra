#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T11: primary image reading, correction/confirmation and figure access."""
import io
import types

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.main import app
from backend.app.config import settings
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.progress  # noqa: F401
from backend.app.models.billing import Plan
from backend.app.services import attachment_store
from backend.app.services.billing.features import FEATURE_KEYS
from backend.app.services.image_reading_service import ImageUnreadable
from backend.app.services.primary.vision import PrimaryVisionService
from backend.app.services.tutor_rag_service import TutorRagService
from ai.primary.scope import Scope

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


def _override_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)


class _FakeEmbedder:
    model = "test"
    dimension = 4

    def embed(self, texts):
        return [[0.1, 0.2, 0.3, 0.4] for _ in texts]


def _png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), (200, 100, 50)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture(scope="module")
def primary_release(tmp_path_factory):
    from ai.primary.index import build_index, seal_build
    from ai.primary.units import Unit, compute_content_hash

    root = tmp_path_factory.mktemp("v2root-images")
    units = []
    for code, grade in (("405", "4"), ("505", "5")):
        span = {"pdf_page": 48, "printed_page": 42, "order": 0,
                "bbox": [0.1, 0.1, 0.8, 0.2]}
        fids = ["fig-1"] if code == "405" else []
        units.append(Unit(
            unit_id=f"u-{code}-2", parent_id=None, book_id=f"primary_1405_{code}",
            education_level="primary", academic_year="1405-1406", grade=grade,
            subject_id="math", chapter_id="1", lesson_id=None, section="تمرین",
            exercise_no="2", part=None, kind="exercise", sequence=0,
            pdf_page=48, printed_page=42, bbox=[0.1, 0.1, 0.8, 0.2],
            spans=[span], figure_ids=fids,
            requires_visual=True,
            raw_text="2- کدام شکل از نصف کوچک‌تر است؟", search_text="نصف و کسر شکل",
            source_sha256="e" * 64,
            content_hash=compute_content_hash(
                raw_text="2- کدام شکل از نصف کوچک‌تر است؟", figure_ids=fids,
                parent_id=None, kind="exercise", exercise_no="2", part=None, spans=[span]),
            method="layout_rules", confidence=0.9, review_status="auto",
        ))
    figures = [{
        "figure_id": "fig-1", "book_id": "primary_1405_405", "pdf_page": 48,
        "printed_page": 42, "bbox": [0.5, 0.5, 0.9, 0.7], "unit_ids": ["u-405-2"],
        "review_status": "auto",
    }, {
        "figure_id": "fig-noasset", "book_id": "primary_1405_405", "pdf_page": 48,
        "printed_page": 42, "bbox": [0.5, 0.1, 0.9, 0.2], "unit_ids": [],
        "review_status": "auto",
    }, {
        "figure_id": "fig-review", "book_id": "primary_1405_405", "pdf_page": 48,
        "printed_page": 42, "bbox": [0.1, 0.1, 0.2, 0.2], "unit_ids": [],
        "review_status": "needs_review",
    }]
    target = root / "staging" / "build"
    from types import SimpleNamespace
    from ai.primary.quality import build_qa
    pages = [{"book_id": b.book_id, "pdf_page": p, "printed_page": p if p == 48 else None,
              "status": "content" if p == 48 else "structural", "reasons": [], "method": "test", "blocks": [],
              "review_status": "auto"} for b in units for p in range(1, 49)]
    books = [SimpleNamespace(book_id=b.book_id, pages=48) for b in units]
    qa = build_qa(books, pages, units, figures)
    assets = root / "staging" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "fig-1.png").write_bytes(_png_bytes())
    build_index(units, target, _FakeEmbedder(), figures=figures, pages=pages, qa=qa,
                catalog=[{"book_id": b.book_id, "pages": 48} for b in books],
                figure_assets_dir=assets, cache_dir=root / "cache")
    release_id = seal_build(target, releases_root=root / "releases")
    return root, release_id


class FakeVision:
    def __init__(self, reading=None):
        self.reading = reading or {
            "kind": "problem", "reading": "کدام شکل از نصف کوچک‌تر است؟",
            "subject": "ریاضی", "grade_hint": "چهارم", "topics": ["کسر"],
            "questions": [], "data": {}, "verbatim": ["کدام شکل..."],
            "query": "تمرین ۲ صفحه ۴۲", "unclear": [],
        }
        self.revised = None
        self.calls = []

    def __call__(self, messages):
        self.calls.append(messages)
        text = " ".join(str(m.get("content")) for m in messages
                        if isinstance(m.get("content"), str))
        if "تصحیح دانش‌آموز" in text:
            return dict(self.revised or self.reading)
        return dict(self.reading)


class FakeTutorProvider:
    def __init__(self):
        self.calls = []

    def __call__(self, messages):
        self.calls.append(messages)
        return "نصف کوچک‌تر است [1]."


V1_CALLS = {"count": 0}


def _fake_v1(*a, **kw):
    V1_CALLS["count"] += 1
    return {"text": "v1", "grounding_status": "grounded", "sources": []}


@pytest.fixture(autouse=True)
def _setup(monkeypatch, tmp_path, primary_release):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    db.add(Plan(key="free", title_fa="رایگان", is_free=True,
               limits={k: {"daily": 9999, "monthly": 99999} for k in FEATURE_KEYS}))
    db.commit()
    db.close()
    root, release_id = primary_release
    monkeypatch.setattr(settings, "PRIMARY_V2_ENABLED", True)
    monkeypatch.setattr(settings, "PRIMARY_V2_RELEASE", release_id)
    monkeypatch.setattr(settings, "PRIMARY_V2_GRADES", "4,5")
    monkeypatch.setattr(settings, "PRIMARY_V2_USER_IDS", "*")
    monkeypatch.setattr(settings, "PRIMARY_V2_LEARNING_ENABLED", False)
    monkeypatch.setattr(settings, "PRIMARY_V2_OUTPUT_ROOT", str(root))
    monkeypatch.setattr(settings, "ATTACHMENT_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "ATTACHMENT_URL_SECRET", "test-secret")
    monkeypatch.setattr("ai.primary.retrieve.embed_query",
                        lambda text: [0.1, 0.2, 0.3, 0.4])
    monkeypatch.setattr(TutorRagService, "generate_reply", _fake_v1)
    monkeypatch.setattr(TutorRagService, "generate_image_teaching_reply", _fake_v1)
    V1_CALLS["count"] = 0
    yield


def _login(phone="09123456789"):
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    body = client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()
    return body["token"], body["user"]["id"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _set_profile(token, grade, field=None):
    return client.patch("/api/auth/me", headers=_auth(token),
                        json={"display_name": "سارا", "grade": grade, "field": field})


def _upload(token):
    r = client.post("/api/app/tutor/uploads", headers=_auth(token),
                    files={"file": ("p.png", _png_bytes(), "image/png")})
    assert r.status_code == 200, r.text
    return r.json()["attachment_id"]


def _open_session(token):
    r = client.post("/api/app/tutor/sessions", headers=_auth(token),
                    json={"subject": "ریاضی"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_read_primary_contract(primary_release, monkeypatch, tmp_path):
    root, release_id = primary_release
    meta = attachment_store.save_upload("u1", _png_bytes())
    attachment = types.SimpleNamespace(**meta, user_id="u1")
    scope = Scope("4", "primary_1405_405", "math", release_id)

    vision_provider = FakeVision()
    monkeypatch.setattr("backend.app.services.primary.vision.get_primary_vision_provider",
                        lambda: vision_provider)
    reading = PrimaryVisionService().read_primary(attachment, scope, "این را حل کن")
    assert reading["action"] == "pending"
    assert reading["source"]["book_id"] == "primary_1405_405"
    assert reading["source"]["release_id"] == release_id
    assert reading["scope"]["grade"] == "4"
    prompt = " ".join(str(m.get("content")) for m in vision_provider.calls[0]
                      if isinstance(m.get("content"), str))
    assert "پایه دانش‌آموز: چهارم" in prompt
    assert "زبان خواندن را ساده" in prompt  # 3–4 grade band

    # unreadable photo
    unreadable = FakeVision({"kind": "unreadable"})
    monkeypatch.setattr("backend.app.services.primary.vision.get_primary_vision_provider",
                        lambda: unreadable)
    with pytest.raises(ImageUnreadable):
        PrimaryVisionService().read_primary(attachment, scope, "حل کن")

    # conflicting grade -> clarify, no search of another grade
    conflicting = FakeVision({**vision_provider.reading, "grade_hint": "پنجم"})
    monkeypatch.setattr("backend.app.services.primary.vision.get_primary_vision_provider",
                        lambda: conflicting)
    result = PrimaryVisionService().read_primary(attachment, scope, "حل کن")
    assert result["action"] == "clarify"
    assert result["conflict"].startswith("grade_mismatch")

    conflicting_subject = FakeVision({**vision_provider.reading, "subject": "شیمی"})
    monkeypatch.setattr("backend.app.services.primary.vision.get_primary_vision_provider",
                        lambda: conflicting_subject)
    assert PrimaryVisionService().read_primary(attachment, scope, "حل کن")["action"] == "clarify"

    # correction keeps the same scope and source
    revise_provider = FakeVision()
    revise_provider.revised = {**vision_provider.reading,
                               "reading": "متن اصلاح‌شده سؤال",
                               "query": "تمرین ۲ صفحه ۴۲"}
    monkeypatch.setattr("backend.app.services.primary.vision.get_primary_vision_provider",
                        lambda: revise_provider)
    revised = PrimaryVisionService().revise_primary(reading, "این اشتباه است", scope)
    assert revised["reading"] == "متن اصلاح‌شده سؤال"
    assert revised["status"] == "corrected"
    assert revised["source"]["book_id"] == "primary_1405_405"
    assert V1_CALLS["count"] == 0


def test_primary_model_confirms_natural_affirmation_while_pending(
        primary_release, monkeypatch):
    vision_holder = {"p": FakeVision()}
    monkeypatch.setattr("backend.app.services.primary.vision.get_primary_vision_provider",
                        lambda: vision_holder["p"])
    monkeypatch.setattr("backend.app.services.primary.tutor.get_primary_provider",
                        lambda: FakeTutorProvider())
    monkeypatch.setattr(
        "backend.app.services.tutor_service.classify_reading_reply_model",
        lambda text, reading=None: "confirm")
    token, _ = _login(phone="09123456794")
    assert _set_profile(token, "چهارم", None).status_code == 200
    sid = _open_session(token)
    att = _upload(token)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages", headers=_auth(token),
                    json={"text": "این را حل کن", "attachment_id": att})
    assert r.status_code == 200, r.text
    card_id = r.json()["ai"]["id"]
    assert r.json()["ai"]["image_reading"]["status"] == "pending"
    r2 = client.post(f"/api/app/tutor/sessions/{sid}/messages", headers=_auth(token),
                     json={"text": "برو جلو"})
    assert r2.status_code == 200, r2.text
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages",
                      headers=_auth(token)).json()["messages"]
    card = next(m for m in msgs if m["id"] == card_id)
    assert card["image_reading"]["status"] == "confirmed"
    assert r2.json()["ai"]["answer_meta"]["grounding_status"] == "grounded"


def test_primary_images_contract(primary_release, monkeypatch, tmp_path):
    root, release_id = primary_release
    vision_holder = {"p": FakeVision()}
    monkeypatch.setattr("backend.app.services.primary.vision.get_primary_vision_provider",
                        lambda: vision_holder["p"])
    tutor_provider = FakeTutorProvider()
    monkeypatch.setattr("backend.app.services.primary.tutor.get_primary_provider",
                        lambda: tutor_provider)
    token, uid = _login()
    assert _set_profile(token, "چهارم", None).status_code == 200
    sid = _open_session(token)

    # upload + pending image reading card
    att = _upload(token)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages", headers=_auth(token),
                    json={"text": "این را حل کن", "attachment_id": att})
    assert r.status_code == 200, r.text
    body = r.json()
    card_id = body["ai"]["id"]
    assert body["ai"]["image_reading"]["status"] == "pending"
    assert body["ai"]["image_reading"]["source"]["book_id"] == "primary_1405_405"

    # confirm -> grounded answer with verified primary source book_id
    confirmed_resp = client.post(
        f"/api/app/tutor/sessions/{sid}/messages/{card_id}/confirm-reading",
        headers=_auth(token))
    assert confirmed_resp.status_code == 200, confirmed_resp.text
    sources = confirmed_resp.json()["ai"]["evidence"]["sources"]
    assert sources and sources[0]["book_id"] == "primary_1405_405"
    confirmed = types.SimpleNamespace(
        source=types.SimpleNamespace(**sources[0]))
    assert confirmed.source.book_id == "primary_1405_405"
    assert confirmed_resp.json()["ai"]["answer_meta"]["grounding_status"] == "grounded"

    # duplicate confirmation is rejected and does not add another message/charge
    before = len(client.get(f"/api/app/tutor/sessions/{sid}/messages",
                            headers=_auth(token)).json()["messages"])
    dup = client.post(f"/api/app/tutor/sessions/{sid}/messages/{card_id}/confirm-reading",
                      headers=_auth(token))
    assert dup.status_code == 409
    after = len(client.get(f"/api/app/tutor/sessions/{sid}/messages",
                           headers=_auth(token)).json()["messages"])
    assert after == before

    # skip flow
    att2 = _upload(token)
    r2 = client.post(f"/api/app/tutor/sessions/{sid}/messages", headers=_auth(token),
                     json={"text": "این تصویر", "attachment_id": att2})
    card2 = r2.json()["ai"]["id"]
    assert client.post(
        f"/api/app/tutor/sessions/{sid}/messages/{card2}/skip-reading",
        headers=_auth(token)).status_code == 200
    assert client.post(
        f"/api/app/tutor/sessions/{sid}/messages/{card2}/confirm-reading",
        headers=_auth(token)).status_code == 409

    # correction text revises reading in the same scope and answers
    att3 = _upload(token)
    r3 = client.post(f"/api/app/tutor/sessions/{sid}/messages", headers=_auth(token),
                     json={"text": "حل کن", "attachment_id": att3})
    assert r3.status_code == 200
    vision_holder["p"].revised = {**vision_holder["p"].reading,
                                  "reading": "اصلاح‌شده", "query": "تمرین ۲ صفحه ۴۲"}
    corr = client.post(f"/api/app/tutor/sessions/{sid}/messages", headers=_auth(token),
                       json={"text": "این اشتباه است"})
    assert corr.status_code == 200, corr.text
    assert corr.json()["ai"]["answer_meta"]["grounding_status"] == "grounded"
    assert V1_CALLS["count"] == 0

    # conflicting image (different grade) asks for clarification, not answer
    vision_holder["p"] = FakeVision({**FakeVision().reading, "grade_hint": "پنجم"})
    att4 = _upload(token)
    conflict = client.post(f"/api/app/tutor/sessions/{sid}/messages", headers=_auth(token),
                           json={"text": "حل کن", "attachment_id": att4})
    assert conflict.status_code == 200
    conflicting = conflict.json()["ai"]
    assert conflicting["answer_meta"]["grounding_status"] == "clarify"
    assert conflicting["image_reading"]["action"] == "clarify"

    # unreadable image rejected with 422 and nothing persisted
    vision_holder["p"] = FakeVision({"kind": "unreadable"})
    att5 = _upload(token)
    before_unreadable = len(client.get(f"/api/app/tutor/sessions/{sid}/messages",
                                       headers=_auth(token)).json()["messages"])
    bad = client.post(f"/api/app/tutor/sessions/{sid}/messages", headers=_auth(token),
                      json={"text": "حل کن", "attachment_id": att5})
    assert bad.status_code == 422
    after_unreadable = len(client.get(f"/api/app/tutor/sessions/{sid}/messages",
                                      headers=_auth(token)).json()["messages"])
    assert after_unreadable == before_unreadable

    # another user cannot access the session / attachment / figure
    other_token, _ = _login(phone="09123456781")
    assert _set_profile(other_token, "دوازدهم", "ریاضی و فیزیک").status_code == 200
    other_owner = client.post(
        f"/api/app/tutor/sessions/{sid}/messages/{card_id}/confirm-reading",
        headers=_auth(other_token))
    assert other_owner.status_code == 404
    other_upload = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                               headers=_auth(other_token),
                               json={"text": "x", "attachment_id": att})
    assert other_upload.status_code == 404

    # authenticated figure endpoint
    fig_url = f"/api/app/tutor/primary-figures/{release_id}/fig-1"
    ok = client.get(fig_url, headers=_auth(token))
    assert ok.status_code == 200 and ok.headers["content-type"].startswith("image/png")
    assert client.get(fig_url).status_code == 401
    assert client.get(fig_url, headers=_auth(other_token)).status_code == 404
    assert client.get(f"/api/app/tutor/primary-figures/{release_id}/missing",
                      headers=_auth(token)).status_code == 404
    assert client.get(f"/api/app/tutor/primary-figures/{release_id}/fig-noasset",
                      headers=_auth(token)).status_code == 404
    assert client.get(f"/api/app/tutor/primary-figures/{release_id}/fig-review",
                      headers=_auth(token)).status_code == 404
    assert client.get(f"/api/app/tutor/primary-figures/other-release/fig-1",
                      headers=_auth(token)).status_code == 404
    traversal = client.get(
        f"/api/app/tutor/primary-figures/{release_id}/..%2Fsecret",
        headers=_auth(token))
    assert traversal.status_code in (400, 404)
    # no unscoped V1 retry ever happened for primary image flows
    assert V1_CALLS["count"] == 0
