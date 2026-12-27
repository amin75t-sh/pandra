#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-end behaviour of the confirm / correct fork, with the RAG boundary
and the vision boundary both stubbed.

No shared `client` / `auth_headers` fixtures exist across test modules, so the
app/client/auth wiring below mirrors test_tutor_upload_api.py."""
import io
import json as _json

import pytest
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
from backend.app.config import settings
import backend.app.models.auth              # noqa: F401
import backend.app.models.tutor              # noqa: F401
import backend.app.models.tutor_attachment   # noqa: F401
import backend.app.models.billing            # noqa: F401
from backend.app.models.billing import Plan
from backend.app.services.billing.features import FEATURE_KEYS
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services.tutor_rag_service import TutorRagService
from ai.rag import vision

READING = {"kind": "chart", "reading": "نمودار فنر", "subject": "فیزیک",
          "data": {}, "verbatim": ["زمان (s)", "10"],
          "query": "نمودار نیروی فنر", "unclear": []}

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


@pytest.fixture(autouse=True)
def _reset_db():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    # A generous free plan: this module tests the confirm/correct image flow,
    # not billing caps, so every gated route needs a plan that never locks.
    db = _TestSession()
    db.add(Plan(key="free", title_fa="رایگان", is_free=True,
               limits={k: {"daily": 9999, "monthly": 99999} for k in FEATURE_KEYS}))
    db.commit()
    db.close()
    yield


@pytest.fixture(autouse=True)
def _tmp_upload_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ATTACHMENT_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ATTACHMENT_URL_SECRET", "test-secret")
    yield


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def auth_headers(client):
    code = client.post("/api/auth/request-otp",
                       json={"phone": "09123456789"}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": "09123456789", "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def session_id(client, auth_headers):
    """A fresh «شیمی» conversation. Chosen (not «فیزیک», which the READING
    fixtures name for a different reason — see below) because test_tutor.py's
    test_subjects_reports_availability asserts «شیمی» has configured books and
    «فیزیک» does not; matching that keeps this fixture correct regardless of
    which books happen to be indexed in a given environment."""
    r = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                    headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (200, 150), (10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


class _StubRag:
    """Records the retrieval query it was handed and returns a canned result.
    `hits` toggles grounded vs. insufficient, mirroring what real retrieval
    would return for "found nothing in the corpus"."""

    def __init__(self):
        self.last_query = None
        self.last_image_queries = None
        self.last_focus = None
        self.image_calls = 0
        self.hits = ["hit"]

    def generate_reply(self, subject, text, role="student", history=None,
                       plan=None, original_text=None, **_kw):
        # `text` IS the retrieval query (the second positional arg of
        # TutorRagService.generate_reply) — not `original_text`, which still
        # carries the corrected reading and would hide a stale query.
        self.last_query = text
        if not self.hits:
            return {"text": f"در کتاب‌های «{subject}» پاسخی پیدا نکردم.",
                    "grounding_status": "insufficient", "sources": [],
                    "evidence": {"sources": []}}
        return {"text": f"[{subject}] پاسخ مبتنی بر کتاب برای: {text}",
                "grounding_status": "grounded",
                "sources": [{"book": "فیزیک ۱", "grade": "10", "chapter": "1",
                            "page_start": 5, "chunk_id": "c1"}],
                "evidence": {"sources": [{"book": "فیزیک ۱", "grade": "10",
                                          "chapter": "1", "page_start": 5,
                                          "chunk_id": "c1"}]}}

    def generate_image_teaching_reply(self, subject, reading, *, queries=None,
                                      focus_instruction="", **_kw):
        self.image_calls += 1
        self.last_image_queries = list(queries or [])
        self.last_focus = focus_instruction
        self.last_query = " ".join(self.last_image_queries)
        if not self.hits:
            return {"text": f"در کتاب‌های «{subject}» پاسخی پیدا نکردم.",
                    "grounding_status": "insufficient", "sources": [],
                    "evidence": {"sources": []}}
        return {"text": f"[{subject}] آموزش مبتنی بر کتاب برای: {self.last_query}",
                "grounding_status": "grounded",
                "sources": [{"book": "فیزیک ۱", "grade": "10", "chapter": "1",
                            "page_start": 5, "chunk_id": "c1"}],
                "evidence": {"sources": [{"book": "فیزیک ۱", "grade": "10",
                                          "chapter": "1", "page_start": 5,
                                          "chunk_id": "c1"}]}}


@pytest.fixture
def stub_rag(monkeypatch):
    stub = _StubRag()
    monkeypatch.setattr(TutorRagService, "generate_reply",
                        lambda self, *a, **kw: stub.generate_reply(*a, **kw))
    monkeypatch.setattr(
        TutorRagService, "generate_image_teaching_reply",
        lambda self, *a, **kw: stub.generate_image_teaching_reply(*a, **kw))
    return stub


class _StubVision:
    """Patches the vision boundary so no network call is ever made. `.reading`
    is what `read_image` returns; `.revised` is what `revise_reading` returns
    on a correction. `.png` is a small throwaway upload payload."""

    def __init__(self):
        self.reading = None
        self.revised = None
        self.revise_calls = 0
        self.png = _png()


@pytest.fixture
def stub_vision(monkeypatch):
    stub = _StubVision()

    def _read_image(image_b64, *, mime="image/jpeg", subject="", user_text=""):
        return dict(stub.reading)

    def _revise_reading(previous, correction, *, subject=""):
        stub.revise_calls += 1
        return dict(stub.revised)

    monkeypatch.setattr(vision, "read_image", _read_image)
    monkeypatch.setattr(vision, "revise_reading", _revise_reading)
    return stub


@pytest.fixture
def pending_quiz(session_id):
    """An open quiz on the session, seeded directly via the repository —
    bypassing the (network-dependent) intent classifier, which is not what
    this fixture is about. Returns the quiz message's id."""
    repo = TutorRepository(_TestSession())
    m = repo.add_message(
        session_id=session_id, author="ai", text="پایتخت ایران؟",
        quiz={"question": "پایتخت ایران؟", "options": ["تهران", "قم"],
             "correct_index": 0, "explanation": ""},
        quiz_status="asked")
    return m.id


def test_confirming_answers_from_the_reading_query(client, auth_headers,
                                                   session_id, stub_rag, stub_vision):
    stub_vision.reading = dict(READING)
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "توضیحش بده",
                               "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    assert posted["ai"]["image_reading"]["status"] == "pending"
    assert posted["user"]["attachment_url"], "the image renders in history"

    mid = posted["ai"]["id"]
    res = client.post(
        f"/api/app/tutor/sessions/{session_id}/messages/{mid}/confirm-reading",
        headers=auth_headers)
    assert res.status_code == 200, res.text
    assert "نمودار نیروی فنر" in stub_rag.last_query


def test_correcting_rebuilds_the_query_before_retrieval(
        client, auth_headers, session_id, stub_rag, stub_vision):
    """The load-bearing case: a wrong reading corrected by the student must not
    leave retrieval searching for the wrong thing."""
    stub_vision.reading = dict(READING)
    stub_vision.revised = dict(READING, reading="آونگ ساده",
                               query="آونگ ساده دورهٔ تناوب")
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                json={"text": "", "attachment_id": up["attachment_id"]},
                headers=auth_headers)
    r = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                    json={"text": "این آونگ است نه فنر"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert "آونگ" in stub_rag.last_query
    assert "فنر" not in stub_rag.last_query


def test_model_confirms_a_natural_affirmation_while_pending(
        client, auth_headers, session_id, stub_rag, stub_vision, monkeypatch):
    """«برو جلو» used to fall through the word lists to `correct`, sending a
    confirmation through revise_reading. The model classifies it as confirm."""
    monkeypatch.setattr(
        "backend.app.services.tutor_service.classify_reading_reply_model",
        lambda text, reading=None: "confirm")
    stub_vision.reading = dict(READING)
    stub_vision.revised = dict(READING, reading="آونگ ساده",
                               query="آونگ ساده دورهٔ تناوب")
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]
    r = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                    json={"text": "برو جلو"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    card = next(m for m in msgs if m["id"] == mid)
    assert card["image_reading"]["status"] == "confirmed"
    assert stub_vision.revise_calls == 0
    assert "نمودار نیروی فنر" in stub_rag.last_query


def test_any_text_while_pending_is_a_correction_not_a_new_question(
        client, auth_headers, session_id, stub_rag, stub_vision):
    """A corrective sentence names a topic and would classify as a standalone
    question. The pending card must claim it regardless."""
    stub_vision.reading = dict(READING)
    stub_vision.revised = dict(READING, reading="آونگ ساده",
                               query="آونگ ساده دورهٔ تناوب")
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]
    r = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                    json={"text": "این آونگ است نه فنر"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    card = next(m for m in msgs if m["id"] == mid)
    assert card["image_reading"]["status"] == "corrected"


def test_dismissing_a_card_marks_it_skipped(
        client, auth_headers, session_id, stub_rag, stub_vision):
    stub_vision.reading = dict(READING)
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]
    r = client.post(
        f"/api/app/tutor/sessions/{session_id}/messages/{mid}/skip-reading",
        headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == {"status": "skipped"}
    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    card = next(m for m in msgs if m["id"] == mid)
    assert card["image_reading"]["status"] == "skipped"


def test_an_image_never_grades_a_pending_quiz(
        client, auth_headers, session_id, stub_rag, stub_vision, pending_quiz):
    stub_vision.reading = dict(READING)
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    assert posted["ai"]["image_reading"] is not None, "not graded as a quiz answer"
    # Read the status from the DB rather than guessing the serializer's shape.
    # A fresh session (not a fixture's cached one) is required: a reused repo's
    # identity map would still hold the pre-request object and never see the
    # other session's commit (same reasoning as test_tutor.py's quiz test).
    row = TutorRepository(_TestSession()).get_message(pending_quiz)
    assert row.quiz_status == "skipped"


def test_no_corpus_hit_means_no_explanation(
        client, auth_headers, session_id, stub_rag, stub_vision):
    """A chart with no textbook backing is refused, not explained from the image."""
    stub_vision.reading = dict(READING)
    stub_rag.hits = []
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]
    r = client.post(
        f"/api/app/tutor/sessions/{session_id}/messages/{mid}/confirm-reading",
        headers=auth_headers)
    assert r.status_code == 200, r.text
    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    answer = msgs[-1]
    assert answer["answer_meta"]["grounding_status"] == "insufficient"


# ---- fix round 1: streaming-route correction, skip-reading error mapping, and
# a regression lock for the _caption_for deviation ---------------------------
def _parse_sse(body: str):
    """Copied from test_tutor.py's helper of the same name — this file has no
    shared fixtures with that module, so it's duplicated rather than imported."""
    events = []
    for block in body.strip().split("\n\n"):
        if not block.strip():
            continue
        ev = {}
        for line in block.splitlines():
            if line.startswith("event:"):
                ev["event"] = line[6:].strip()
            elif line.startswith("data:"):
                ev["data"] = _json.loads(line[5:].strip())
        events.append(ev)
    return events


def test_correcting_via_the_streaming_route_still_rebuilds_the_query(
        client, auth_headers, session_id, stub_rag, stub_vision):
    """The pending-card guarantee is not scoped to the non-streaming endpoint:
    the ordinary chat composer sends through /messages/stream, so a correction
    typed there must also rebuild `query` before retrieval and resolve the
    card to 'corrected' — not get intent-classified as a fresh question."""
    stub_vision.reading = dict(READING)
    stub_vision.revised = dict(READING, reading="آونگ ساده",
                               query="آونگ ساده دورهٔ تناوب")
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]

    with client.stream("POST",
                       f"/api/app/tutor/sessions/{session_id}/messages/stream",
                       json={"text": "این آونگ است نه فنر"},
                       headers=auth_headers) as r:
        assert r.status_code == 200
        body = "".join(r.iter_text())
    evs = _parse_sse(body)
    assert any(e["event"] == "done" for e in evs), body
    assert not any(e["event"] == "error" for e in evs), body

    assert "آونگ" in stub_rag.last_query
    assert "فنر" not in stub_rag.last_query

    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    card = next(m for m in msgs if m["id"] == mid)
    assert card["image_reading"]["status"] == "corrected"


def test_skip_reading_rejects_a_missing_message_id(client, auth_headers, session_id):
    """A bad message_id must not 500 — confirm_reading and post_message map the
    identical 'reading not found' ValueError to a controlled error; skip_reading
    needs the same mapping, not an uncaught exception."""
    r = client.post(
        f"/api/app/tutor/sessions/{session_id}/messages/does-not-exist/skip-reading",
        headers=auth_headers)
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "LLM_PROVIDER_ERROR"


def test_skip_reading_rejects_another_users_message_id(
        client, auth_headers, session_id, stub_vision):
    """A foreign message_id (belongs to a card in someone else's session) must
    also fail in a controlled way, not 500."""
    stub_vision.reading = dict(READING)
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]

    other_code = client.post("/api/auth/request-otp",
                             json={"phone": "09120000001"}).json()["dev_code"]
    other_token = client.post("/api/auth/verify-otp",
                              json={"phone": "09120000001", "code": other_code}
                              ).json()["token"]
    other_headers = {"Authorization": f"Bearer {other_token}"}
    other_sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                            headers=other_headers).json()["id"]

    r = client.post(
        f"/api/app/tutor/sessions/{other_sid}/messages/{mid}/skip-reading",
        headers=other_headers)
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "LLM_PROVIDER_ERROR"


def test_confirming_the_older_card_uses_its_own_caption_not_a_later_uploads(
        client, auth_headers, session_id, stub_rag, stub_vision):
    """Regression lock for the _caption_for deviation from the brief: two
    cards can be pending at once, because post_message routes on
    attachment_id BEFORE the pending-reading fork runs (uploading image B
    while card A is still pending is never intercepted as a correction on
    A). Confirming the older card must use ITS OWN caption, not the newest
    upload's."""
    stub_vision.reading = dict(READING)
    up_a = client.post("/api/app/tutor/uploads",
                       files={"file": ("a.png", stub_vision.png, "image/png")},
                       headers=auth_headers).json()
    posted_a = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                           json={"text": "توضیح تصویر اول",
                                 "attachment_id": up_a["attachment_id"]},
                           headers=auth_headers).json()
    mid_a = posted_a["ai"]["id"]
    assert posted_a["ai"]["image_reading"]["status"] == "pending"

    up_b = client.post("/api/app/tutor/uploads",
                       files={"file": ("b.png", stub_vision.png, "image/png")},
                       headers=auth_headers).json()
    posted_b = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                           json={"text": "توضیح تصویر دوم",
                                 "attachment_id": up_b["attachment_id"]},
                           headers=auth_headers).json()
    # both cards pending at once -- the scenario the naive "newest user
    # message" lookup gets wrong.
    assert posted_b["ai"]["image_reading"]["status"] == "pending"

    res = client.post(
        f"/api/app/tutor/sessions/{session_id}/messages/{mid_a}/confirm-reading",
        headers=auth_headers)
    assert res.status_code == 200, res.text
    assert res.json()["user"]["text"] == "توضیح تصویر اول"


# ---- phase 2: text confirmations must not be sent to revise_reading --------
def test_text_confirmation_confirms_the_card_without_revising(
        client, auth_headers, session_id, stub_rag, stub_vision):
    stub_vision.reading = dict(READING, topics=["نیروی فنر", "قانون هوک"])
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]

    r = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                    json={"text": "اره"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert stub_vision.revise_calls == 0, "a confirmation is not an OCR correction"
    assert stub_rag.image_calls == 1
    assert stub_rag.last_focus == "اره"
    assert "نیروی فنر" in stub_rag.last_image_queries

    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    card = next(m for m in msgs if m["id"] == mid)
    assert card["image_reading"]["status"] == "confirmed"


def test_solve_command_focuses_the_teaching_request(
        client, auth_headers, session_id, stub_rag, stub_vision):
    stub_vision.reading = dict(
        READING, questions=[{"num": "۱", "summary": "نیروی فنر", "topic": "قانون هوک"}])
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]

    r = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                    json={"text": "فقط سوال ۱ رو بگو"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert stub_vision.revise_calls == 0
    assert stub_rag.last_focus == "فقط سوال ۱ رو بگو"
    assert "قانون هوک" in stub_rag.last_image_queries

    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    card = next(m for m in msgs if m["id"] == mid)
    assert card["image_reading"]["status"] == "confirmed"


def test_text_ocr_correction_still_revises_the_reading(
        client, auth_headers, session_id, stub_rag, stub_vision):
    stub_vision.reading = dict(READING)
    stub_vision.revised = dict(
        READING, reading="سؤال اول: سه هفتم", query="کسر سه هفتم",
        topics=["کسرها"], questions=[])
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]

    r = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                    json={"text": "نه سوال اول ۳ هفتم هست"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert stub_vision.revise_calls == 1
    assert "سه هفتم" in stub_rag.last_query

    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    card = next(m for m in msgs if m["id"] == mid)
    assert card["image_reading"]["status"] == "corrected"


def test_text_confirmation_via_the_streaming_route_confirms_without_revising(
        client, auth_headers, session_id, stub_rag, stub_vision):
    stub_vision.reading = dict(READING)
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]

    with client.stream("POST",
                       f"/api/app/tutor/sessions/{session_id}/messages/stream",
                       json={"text": "حل کن"}, headers=auth_headers) as r:
        assert r.status_code == 200
        body = "".join(r.iter_text())
    evs = _parse_sse(body)
    assert any(e["event"] == "done" for e in evs), body
    assert stub_vision.revise_calls == 0
    assert stub_rag.image_calls == 1

    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    card = next(m for m in msgs if m["id"] == mid)
    assert card["image_reading"]["status"] == "confirmed"
