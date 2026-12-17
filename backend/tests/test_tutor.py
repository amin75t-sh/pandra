#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Subject-scoped AI Tutor API tests. The AI/RAG boundary (TutorRagService) is
mocked so there is no embedding/rerank/chat/network dependency."""
import io
from urllib.error import URLError

import pytest
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.config import settings
from backend.app.database import Base, get_db
import backend.app.models.auth   # noqa: F401  register users/otp/tokens
import backend.app.models.tutor  # noqa: F401  register tutor sessions/messages
import backend.app.models.tutor_attachment  # noqa: F401  register tutor attachments
import backend.app.models.billing  # noqa: F401  register plans/subscriptions
import backend.app.models.progress  # noqa: F401  register streak/XP progress
from backend.app.models.billing import Plan
from backend.app.services.billing.features import FEATURE_KEYS
from backend.app.services import tutor_service as tutor_service_mod
from backend.app.services.image_reading_service import ImageReadingService, ImageUnreadable
from backend.app.services.tutor_rag_service import TutorRagService
from ai.rag.clients import RateLimitError
from ai.rag.vision import VisionError

# ---- in-memory DB shared across connections --------------------------------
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


# ---- fake AI/RAG boundary ---------------------------------------------------
CALLS = {"reply": 0}


def fake_reply_grounded(self, subject, text, role="student", history=None,
                        plan=None, original_text=None, **_kw):
    CALLS["reply"] += 1
    return {"text": f"[{subject}] پاسخ مبتنی بر کتاب برای: {text}",
            "grounding_status": "grounded",
            "sources": [{"book": "شیمی ۳", "grade": "12", "chapter": "1",
                         "page_start": 13, "chunk_id": "c1"}]}


def fake_reply_insufficient(self, subject, text, role="student", history=None,
                            plan=None, original_text=None, **_kw):
    CALLS["reply"] += 1
    return {"text": f"در کتاب‌های «{subject}» پاسخی پیدا نکردم.",
            "grounding_status": "insufficient", "sources": []}


@pytest.fixture(autouse=True)
def _setup(monkeypatch, tmp_path):
    # re-bind get_db to this module's engine (see test_auth/test_roadmaps note)
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    # A generous free plan: this module tests tutor behavior, not billing caps,
    # so every gated route needs a plan that never actually locks anything.
    db = _TestSession()
    db.add(Plan(key="free", title_fa="رایگان", is_free=True,
               limits={k: {"daily": 9999, "monthly": 99999} for k in FEATURE_KEYS}))
    db.commit()
    db.close()
    CALLS.update(reply=0)
    # default: grounded AI reply. Individual tests override for other paths.
    monkeypatch.setattr(TutorRagService, "generate_reply", fake_reply_grounded)
    # attachments write to a throwaway dir, never the repo's real upload folder
    monkeypatch.setattr(settings, "ATTACHMENT_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ATTACHMENT_URL_SECRET", "test-secret")
    yield


# ---- auth helpers -----------------------------------------------------------
def _login(phone="09123456789") -> str:
    """Run the real OTP flow and return a bearer token for a fresh user."""
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    return client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()["token"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---- image-attachment helpers ------------------------------------------------
READING = {"kind": "chart", "reading": "نمودار سرعت-زمان", "subject": "شیمی",
          "data": {"x_axis": "زمان"}, "verbatim": ["زمان (s)", "10"],
          "query": "نمودار سرعت زمان", "unclear": []}


def _upload(h: dict) -> str:
    """Upload a throwaway image and return its attachment id."""
    buf = io.BytesIO()
    Image.new("RGB", (200, 150), (10, 20, 30)).save(buf, format="PNG")
    r = client.post("/api/app/tutor/uploads",
                    files={"file": ("x.png", buf.getvalue(), "image/png")},
                    headers=h)
    assert r.status_code == 200, r.text
    return r.json()["attachment_id"]


def _fake_read(reading=None, raises=None):
    """Stand in for ImageReadingService.read without touching vision.py — that
    boundary has its own unit tests (test_vision_reader.py, test_image_reading_
    service.py); here we only need the tutor-service wiring around it."""
    def _read(self, attachment, *, subject, user_text):
        if raises is not None:
            raise raises
        return dict(reading or READING)
    return _read


# ---- subjects ---------------------------------------------------------------
def test_subjects_requires_auth():
    assert client.get("/api/app/tutor/subjects").status_code == 401


def test_subjects_reports_availability():
    r = client.get("/api/app/tutor/subjects", headers=_auth(_login()))
    assert r.status_code == 200, r.text
    subs = {s["subject"]: s for s in r.json()["subjects"]}
    # شیمی + ریاضی have configured books -> available; فیزیک has none -> not
    assert subs["شیمی"]["available"] is True
    assert subs["شیمی"]["subject_en"] == "chemistry"
    assert subs["ریاضی"]["available"] is True
    assert subs["فیزیک"]["available"] is False


def test_subjects_mark_the_learners_own_grade_and_field():
    """The new-chat picker shows only the subjects of the learner's grade and
    رشته: a grade-11 تجربی learner has زیست‌شناسی, not حسابان."""
    from backend.app.models.auth import User
    from backend.app.utils.phone import normalize_phone
    token = _login("09120000011")
    db = _TestSession()
    user = db.query(User).filter(User.phone == normalize_phone("09120000011")).one()
    user.grade, user.field = "یازدهم", "علوم تجربی"
    db.commit()
    db.close()
    subs = {s["subject"]: s for s in client.get(
        "/api/app/tutor/subjects", headers=_auth(token)).json()["subjects"]}
    assert subs["شیمی"]["for_learner"] is True
    assert subs["زیست‌شناسی"]["for_learner"] is True
    assert subs["حسابان"]["for_learner"] is False


def test_subjects_without_a_grade_leave_the_picker_unfiltered():
    subs = client.get("/api/app/tutor/subjects", headers=_auth(_login())).json()["subjects"]
    assert {s["for_learner"] for s in subs} == {None}


# ---- auth guard on every endpoint -------------------------------------------
def test_all_tutor_endpoints_require_auth():
    assert client.get("/api/app/tutor/sessions").status_code == 401
    assert client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}).status_code == 401
    assert client.get("/api/app/tutor/sessions/x/messages").status_code == 401
    assert client.post("/api/app/tutor/sessions/x/messages",
                       json={"text": "سلام"}).status_code == 401


# ---- session creation + idempotency -----------------------------------------
def test_create_session_and_idempotency():
    h = _auth(_login())
    r1 = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h)
    assert r1.status_code == 200, r1.text
    s1 = r1.json()
    assert s1["subject"] == "شیمی" and s1["id"]
    # second create for same user+subject -> same session (idempotent)
    r2 = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h)
    assert r2.json()["id"] == s1["id"]
    # english id normalizes to the same Persian-labelled session
    r3 = client.post("/api/app/tutor/sessions", json={"subject": "chemistry"}, headers=h)
    assert r3.json()["id"] == s1["id"]


def test_unavailable_subject_rejected():
    h = _auth(_login())
    r = client.post("/api/app/tutor/sessions", json={"subject": "فیزیک"}, headers=h)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "SUBJECT_UNAVAILABLE"


def test_invalid_subject_rejected():
    h = _auth(_login())
    r = client.post("/api/app/tutor/sessions", json={"subject": "نامعلوم"}, headers=h)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "BAD_REQUEST"


# ---- ownership isolation ----------------------------------------------------
def test_session_ownership_isolation():
    ha = _auth(_login("09120000001"))
    hb = _auth(_login("09120000002"))
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=ha).json()["id"]
    # user B cannot read user A's session messages
    r = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=hb)
    assert r.status_code == 404 and r.json()["error"]["code"] == "SESSION_NOT_FOUND"
    # nor post into it
    r2 = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                     json={"text": "سلام"}, headers=hb)
    assert r2.status_code == 404


def test_sessions_list_scoped_to_user():
    ha = _auth(_login("09120000001"))
    hb = _auth(_login("09120000002"))
    client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=ha)
    # user B sees none of user A's sessions
    assert client.get("/api/app/tutor/sessions", headers=hb).json()["sessions"] == []
    assert len(client.get("/api/app/tutor/sessions", headers=ha).json()["sessions"]) == 1


# ---- messages: opener seed + persistence ------------------------------------
def test_empty_session_seeds_opener():
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert len(msgs) == 1 and msgs[0]["author"] == "ai"      # ephemeral opener


def test_message_persistence_and_ai_success():
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "استوکیومتری چیست؟"}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["text"] == "استوکیومتری چیست؟"
    assert body["user"]["author"] == "user"
    assert body["ai"]["author"] == "ai" and "پاسخ مبتنی بر کتاب" in body["ai"]["text"]
    assert CALLS["reply"] == 1
    # both persisted and returned in order on reload (opener no longer seeded)
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert [m["author"] for m in msgs] == ["user", "ai"]


def test_insufficient_context_returns_grounded_fallback(monkeypatch):
    monkeypatch.setattr(TutorRagService, "generate_reply", fake_reply_insufficient)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "سوال نامرتبط"}, headers=h)
    assert r.status_code == 200                       # useful reply, not an error
    assert "پیدا نکردم" in r.json()["ai"]["text"]


# ---- provider failure modes -------------------------------------------------
def test_provider_rate_limit_maps_to_429(monkeypatch):
    def boom(self, subject, text, role="student", history=None,
             plan=None, original_text=None, **_kw):
        raise RateLimitError()
    monkeypatch.setattr(TutorRagService, "generate_reply", boom)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "سلام"}, headers=h)
    assert r.status_code == 429 and r.json()["error"]["code"] == "LLM_RATE_LIMITED"
    # nothing persisted on failure -> optimistic rollback stays correct
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert all(m["author"] == "ai" for m in msgs)     # only the opener remains


def test_provider_network_failure_maps_to_503(monkeypatch):
    def boom(self, subject, text, role="student", history=None,
             plan=None, original_text=None, **_kw):
        raise URLError("connection refused")
    monkeypatch.setattr(TutorRagService, "generate_reply", boom)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "سلام"}, headers=h)
    assert r.status_code == 503 and r.json()["error"]["code"] == "RETRIEVER_UNAVAILABLE"


def test_missing_session_is_404():
    h = _auth(_login())
    r = client.post("/api/app/tutor/sessions/does-not-exist/messages",
                    json={"text": "سلام"}, headers=h)
    assert r.status_code == 404 and r.json()["error"]["code"] == "SESSION_NOT_FOUND"


# ---- image attachments -------------------------------------------------------
def test_empty_text_with_no_attachment_is_rejected():
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages", json={"text": ""}, headers=h)
    # request-body validation failures in this app are reported as 400 BAD_REQUEST
    assert r.status_code == 400


def test_image_with_no_caption_produces_a_pending_reading(monkeypatch):
    """The main case («توضیحش بده») — an image with an empty caption must not
    422 before the service runs, and must persist a pending reading card."""
    calls = {"n": 0}

    def counting_read(self, attachment, *, subject, user_text):
        calls["n"] += 1
        return dict(READING)

    monkeypatch.setattr(ImageReadingService, "read", counting_read)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    attachment_id = _upload(h)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "", "attachment_id": attachment_id}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["text"] == ""
    assert body["user"]["attachment_url"] is not None
    ai = body["ai"]
    assert ai["image_reading"]["kind"] == "chart"
    assert ai["image_reading"]["status"] == "pending"
    assert "نمودار سرعت-زمان" in ai["text"]
    assert calls["n"] == 1, "vision must run exactly once per image"


def test_unreadable_image_returns_422_and_persists_nothing(monkeypatch):
    monkeypatch.setattr(ImageReadingService, "read",
                        _fake_read(raises=ImageUnreadable()))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    attachment_id = _upload(h)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "", "attachment_id": attachment_id}, headers=h)
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "IMAGE_UNREADABLE"
    assert "خوانا" in r.json()["detail"]["message"]
    # nothing persisted: only the ephemeral opener is left
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert all(m["author"] == "ai" and m.get("id") is None for m in msgs)


def test_vision_error_maps_to_llm_provider_error_and_persists_nothing(monkeypatch):
    monkeypatch.setattr(ImageReadingService, "read",
                        _fake_read(raises=VisionError("finish_reason='length'")))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    attachment_id = _upload(h)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "", "attachment_id": attachment_id}, headers=h)
    assert r.status_code == 502 and r.json()["error"]["code"] == "LLM_PROVIDER_ERROR"
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert all(m["author"] == "ai" and m.get("id") is None for m in msgs)


def test_image_message_retires_a_pending_quiz_instead_of_grading_it(monkeypatch):
    """An image is never graded as a quiz answer: the open quiz is retired as
    'skipped' and the image is treated as a new question."""
    monkeypatch.setattr(ImageReadingService, "read", _fake_read())
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    # seed an open quiz directly via the repository -- bypassing the (network
    # -dependent) intent classifier, which is not what this test is about
    repo = _repo()
    quiz_msg = repo.add_message(
        session_id=sid, author="ai", text="پایتخت ایران؟",
        quiz={"question": "پایتخت ایران؟", "options": ["تهران", "قم"],
              "correct_index": 0, "explanation": ""},
        quiz_status="asked")
    attachment_id = _upload(h)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "", "attachment_id": attachment_id}, headers=h)
    assert r.status_code == 200, r.text
    # fresh repo/session: `repo`'s own identity map would otherwise still hold
    # the pre-request Python object and never see the other session's commit
    assert _repo().get_message(quiz_msg.id).quiz_status == "skipped"
    # the image turn was NOT graded as an answer -> it produced a reading card
    assert r.json()["ai"]["image_reading"]["status"] == "pending"
    assert r.json()["ai"]["quiz"] is None


def test_failed_image_read_leaves_a_pending_quiz_untouched(monkeypatch):
    """If the read never succeeds (foreign/reused/unreadable/rate-limited
    attachment), nothing may be written -- and that includes the quiz's
    status. Retiring the quiz ahead of the read would silently discard a
    student's still-open quick-check on a request that wrote nothing else."""
    monkeypatch.setattr(ImageReadingService, "read",
                        _fake_read(raises=ImageUnreadable()))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    repo = _repo()
    quiz_msg = repo.add_message(
        session_id=sid, author="ai", text="پایتخت ایران؟",
        quiz={"question": "پایتخت ایران؟", "options": ["تهران", "قم"],
              "correct_index": 0, "explanation": ""},
        quiz_status="asked")
    attachment_id = _upload(h)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "", "attachment_id": attachment_id}, headers=h)
    assert r.status_code == 422
    # fresh session/repo: see the note in the sibling test above
    assert _repo().get_message(quiz_msg.id).quiz_status == "asked"


def test_reusing_an_already_linked_attachment_is_rejected(monkeypatch):
    monkeypatch.setattr(ImageReadingService, "read", _fake_read())
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    attachment_id = _upload(h)
    r1 = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                     json={"text": "", "attachment_id": attachment_id}, headers=h)
    assert r1.status_code == 200, r1.text
    r2 = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                     json={"text": "", "attachment_id": attachment_id}, headers=h)
    assert r2.status_code == 502, r2.text  # ValueError("attachment already used") -> LLM_PROVIDER_ERROR


def test_second_user_cannot_attach_another_users_upload(monkeypatch):
    """Ownership check on the linking path: `link_attachment` itself performs
    no ownership check, so the guard has to live on the path that reaches it
    (`_post_image_message`). A second user must not be able to attach a
    stranger's upload to their own message."""
    monkeypatch.setattr(ImageReadingService, "read", _fake_read())
    ha = _auth(_login("09120000101"))
    hb = _auth(_login("09120000102"))
    attachment_id = _upload(ha)                     # owned by user A
    sid_b = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                        headers=hb).json()["id"]      # user B's own session
    r = client.post(f"/api/app/tutor/sessions/{sid_b}/messages",
                    json={"text": "", "attachment_id": attachment_id}, headers=hb)
    assert r.status_code == 502, r.text   # ValueError("attachment not found") -> LLM_PROVIDER_ERROR
    # the attachment must remain unlinked -- user B's attempt left it untouched
    msgs_b = client.get(f"/api/app/tutor/sessions/{sid_b}/messages", headers=hb).json()["messages"]
    assert all(m.get("attachment_url") is None for m in msgs_b)
    # and user A can still use their own attachment afterwards
    sid_a = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                        headers=ha).json()["id"]
    r2 = client.post(f"/api/app/tutor/sessions/{sid_a}/messages",
                     json={"text": "", "attachment_id": attachment_id}, headers=ha)
    assert r2.status_code == 200, r2.text


# ---- the RAG boundary stays subject-scoped ----------------------------------
def test_reply_uses_session_subject(monkeypatch):
    captured = {}

    def capture(self, subject, text, role="student", history=None,
                plan=None, original_text=None, **_kw):
        captured["subject"] = subject
        return fake_reply_grounded(self, subject, text, role, history=history)

    monkeypatch.setattr(TutorRagService, "generate_reply", capture)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "chemistry"}, headers=h).json()["id"]
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "سوال"}, headers=h)
    # english id was normalized to the Persian label before hitting the boundary
    assert captured["subject"] == "شیمی"


# reference the module so import-time linters don't flag the unused import that
# documents where generate_reply is patched from
assert tutor_service_mod.TutorService is not None


# ---- roadmap suggestion on AI message ---------------------------------------
def fake_reply_worthy(self, subject, text, role="student", history=None,
                      plan=None, original_text=None, **_kw):
    CALLS["reply"] += 1
    return {"text": f"[{subject}] پاسخ", "grounding_status": "grounded", "sources": [],
            "roadmap_worthy": True, "roadmap_title": "موازنهٔ معادله‌ها"}


def test_post_message_includes_roadmap_suggestion(monkeypatch):
    monkeypatch.setattr(TutorRagService, "generate_reply", fake_reply_worthy)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "موازنه رو بهم درس بده"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["ai"]["suggested_roadmap"] == {
        "title": "موازنهٔ معادله‌ها", "subject": "شیمی",
        "closing_line": "", "status": "pending", "roadmap_id": None}


def test_post_message_no_suggestion_when_not_worthy():
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "فرمول آب؟"}, headers=h)
    assert r.json()["ai"]["suggested_roadmap"] is None


# ---- streaming SSE endpoint -------------------------------------------------
import json as _json


def _fake_stream(self, subject, text, role="student", history=None,
                 plan=None, original_text=None, **_kw):
    meta = {"grounding_status": "grounded", "sources": [],
            "roadmap_worthy": True, "roadmap_title": "موازنه"}
    return meta, iter(["سلام ", "دنیا"])


def _as_events(fake):
    """Adapt a (meta, deltas) fake to `generate_reply_events`, the generator the
    stream route drives: no status of its own, the pair as its return value."""
    def _events(self, *a, **k):
        return fake(self, *a, **k)
        yield  # pragma: no cover - makes this a generator function
    return _events


def _parse_sse(body: str):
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


def test_message_stream_emits_tokens_and_done(monkeypatch):
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(_fake_stream))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "موازنه رو درس بده"}, headers=h) as r:
        assert r.status_code == 200
        body = "".join(r.iter_text())
    evs = _parse_sse(body)
    kinds = [e["event"] for e in evs]
    assert kinds[0] == "status"
    assert "token" in kinds
    done = [e for e in evs if e["event"] == "done"][0]
    assert done["data"]["ai"]["text"] == "سلام دنیا"
    assert done["data"]["ai"]["suggested_roadmap"] == {
        "title": "موازنه", "subject": "شیمی",
        "closing_line": "", "status": "pending", "roadmap_id": None}
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert any(m["text"] == "سلام دنیا" for m in msgs)


def test_a_question_to_the_tutor_keeps_the_streak_but_earns_no_xp(monkeypatch):
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(_fake_stream))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "موازنه رو درس بده"}, headers=h) as r:
        "".join(r.iter_text())
    progress = client.get("/api/progress", headers=h).json()
    assert progress["currentStreakDays"] == 1
    assert progress["totalXp"] == 0


def test_message_stream_reports_each_phase_before_the_answer(monkeypatch):
    """«Understanding» covers the turn planner, «searching» the book search (the
    RAG service reports it), «writing» the wait for the first token."""
    def _events(self, *a, **k):
        yield {"event": "status", "phase": "searching"}
        return _fake_stream(self, *a, **k)
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _events)
    monkeypatch.setattr(tutor_service_mod, "classify_intent",
                        lambda *a, **k: {"intent": "rag_question"})
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "موازنه رو درس بده"}, headers=h) as r:
        evs = _parse_sse("".join(r.iter_text()))
    first_token = next(i for i, e in enumerate(evs) if e["event"] == "token")
    phases = [e["data"]["phase"] for e in evs[:first_token] if e["event"] == "status"]
    assert phases == ["understanding", "searching", "writing"]


def test_message_stream_provider_error_persists_nothing(monkeypatch):
    def _boom(self, subject, text, role="student", history=None,
              plan=None, original_text=None, **_kw):
        def _g():
            raise URLError("down")
            yield  # pragma: no cover
        return ({"grounding_status": "grounded", "sources": [],
                 "roadmap_worthy": False, "roadmap_title": ""}, _g())
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(_boom))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "x"}, headers=h) as r:
        body = "".join(r.iter_text())
    assert "event: error" in body
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert all(m["author"] == "ai" for m in msgs)  # only ephemeral opener; nothing persisted


def test_message_stream_cut_midway_is_an_error_and_persists_nothing(monkeypatch):
    """RAG-005: half an answer must not be saved as a whole one. The learner gets
    a clean Persian error (never the provider's text) and their draft back."""
    from ai.rag.clients import StreamIncomplete

    def _half(self, subject, text, role="student", history=None,
              plan=None, original_text=None, **_kw):
        def _g():
            yield "نیمهٔ اول پاسخ [منبع ۱] "
            raise StreamIncomplete("length", "sk-live-secret")
        return ({"grounding_status": "grounded", "sources": [],
                 "evidence": {"sources": [{"content": "x"}]},
                 "roadmap_worthy": False, "roadmap_title": ""}, _g())
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(_half))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "موازنه چیه"}, headers=h) as r:
        body = "".join(r.iter_text())
    evs = _parse_sse(body)
    err = [e for e in evs if e["event"] == "error"]
    assert err and err[0]["data"]["code"] == "INCOMPLETE_ANSWER"
    assert "sk-live" not in err[0]["data"]["message"]
    assert not [e for e in evs if e["event"] == "done"]
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert not any("نیمهٔ اول" in (m["text"] or "") for m in msgs)
    assert not any(m["author"] == "user" for m in msgs)


def _planner_down(monkeypatch):
    import backend.app.services.tutor_service as tutor_service_mod
    from ai.rag.intent_router import PlannerUnavailable

    def _raise(*a, **k):
        raise PlannerUnavailable("test")
    monkeypatch.setattr(tutor_service_mod, "classify_intent", _raise)


def test_planner_outage_streams_a_busy_error_and_persists_nothing(monkeypatch):
    """RAG-006: a technical failure is reported as one, never answered as a search."""
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(_fake_stream))
    _planner_down(monkeypatch)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "ساده‌ترش کن"}, headers=h) as r:
        body = "".join(r.iter_text())
    evs = _parse_sse(body)
    err = [e for e in evs if e["event"] == "error"]
    assert err and err[0]["data"]["code"] == "SERVICE_BUSY"
    assert err[0]["data"]["message"] == "سیستم شلوغ است، لطفاً دوباره تلاش کنید."
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert not any(m["author"] == "user" for m in msgs)


def test_planner_outage_on_the_plain_route_is_a_503(monkeypatch):
    _planner_down(monkeypatch)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "ساده‌ترش کن"}, headers=h)
    assert r.status_code == 503
    assert CALLS["reply"] == 0          # never fell through to a textbook search


def test_an_uncited_streamed_answer_is_kept_as_direct_in_the_done_event(monkeypatch):
    """A non-empty streamed reply without `[منبع N]` stays intact (no mid-chat
    swap to «پیدا نکردم»), degraded to `direct` with its sources cleared."""
    def _uncited(self, subject, text, role="student", history=None,
                 plan=None, original_text=None, **_kw):
        return ({"grounding_status": "grounded", "sources": [{"content": "x"}],
                 "evidence": {"sources": [{"content": "x"}]},
                 "answer_meta": {"grounding_status": "grounded"}},
                iter(["پاسخی آموزشی ", "بدون ارجاع."]))
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(_uncited))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "اسید چیه؟"}, headers=h) as r:
        body = "".join(r.iter_text())
    done = [e for e in _parse_sse(body) if e["event"] == "done"][0]["data"]["ai"]
    assert done["text"] == "پاسخی آموزشی بدون ارجاع."
    assert "پیدا نکردم" not in done["text"]
    assert done["answer_meta"]["grounding_status"] == "direct"
    assert not (done.get("evidence") or {}).get("sources")
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert any("پاسخی آموزشی بدون ارجاع." in (m["text"] or "") for m in msgs)


def test_an_empty_uncited_streamed_answer_falls_back_to_insufficient(monkeypatch):
    """If stripping out-of-range references leaves nothing, the `done` event
    replaces the blank bubble with the standard `insufficient` message."""
    def _empty_uncited(self, subject, text, role="student", history=None,
                       plan=None, original_text=None, **_kw):
        return ({"grounding_status": "grounded", "sources": [{"content": "x"}],
                 "evidence": {"sources": [{"content": "x"}]},
                 "answer_meta": {"grounding_status": "grounded"}},
                iter(["[منبع ۹]"]))
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(_empty_uncited))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "اسید چیه؟"}, headers=h) as r:
        body = "".join(r.iter_text())
    done = [e for e in _parse_sse(body) if e["event"] == "done"][0]["data"]["ai"]
    assert "پیدا نکردم" in done["text"]
    assert done["answer_meta"]["grounding_status"] == "insufficient"
    assert not (done.get("evidence") or {}).get("sources")


def _tutor_messages_used(h) -> int:
    from backend.app.services.billing import features as billing_features
    from backend.app.services.billing.entitlement_service import EntitlementService
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    db = _TestSession()
    try:
        snap = EntitlementService(db).snapshot(uid)
    finally:
        db.close()
    return snap["features"][billing_features.TUTOR_MESSAGE]["daily"]["used"]


def _stream(h, sid, text="موازنه چیه؟"):
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": text}, headers=h) as r:
        return "".join(r.iter_text())


def test_a_failed_stream_gives_the_message_credit_back(monkeypatch):
    """The stream route charges before it opens (a 402 must be plain JSON). Any
    turn that then ends in an `error` frame delivered and saved nothing, so the
    unit is refunded — the rule the plain route already states: a provider
    failure must not burn the learner's quota."""
    from ai.rag.clients import StreamIncomplete

    def _half(self, subject, text, role="student", history=None,
              plan=None, original_text=None, **_kw):
        def _g():
            yield "نیمه "
            raise StreamIncomplete("length")
        return ({"grounding_status": "grounded", "sources": [],
                 "evidence": {"sources": [{"content": "x"}]}}, _g())
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(_half))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    assert "INCOMPLETE_ANSWER" in _stream(h, sid)
    assert _tutor_messages_used(h) == 0


def test_a_failed_stream_paid_with_bamboo_gives_the_bamboo_back(monkeypatch):
    """Same rule as the quota refund above, when bamboo paid: the stream's
    charge ref leads the refund back to bamboo, not to the quota counter."""
    from ai.rag.clients import StreamIncomplete
    from backend.app.models.billing import FeatureCreditPrice
    from backend.app.services.billing.credit_service import CreditService

    def _half(self, subject, text, role="student", history=None,
              plan=None, original_text=None, **_kw):
        def _g():
            yield "نیمه "
            raise StreamIncomplete("length")
        return ({"grounding_status": "grounded", "sources": [],
                 "evidence": {"sources": [{"content": "x"}]}}, _g())
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(_half))
    h = _auth(_login())
    uid = client.get("/api/auth/me", headers=h).json()["id"]
    db = _TestSession()
    free = db.query(Plan).filter_by(key="free").one()
    free.limits = {k: v for k, v in free.limits.items() if k != "tutor.message"}
    db.add(FeatureCreditPrice(feature_key="tutor.message", credits=1))
    db.commit()
    CreditService(db).grant(uid, 3, "test")
    db.close()

    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    assert "INCOMPLETE_ANSWER" in _stream(h, sid)

    db = _TestSession()
    try:
        assert CreditService(db).balance(uid) == 3
    finally:
        db.close()


def test_a_busy_planner_gives_the_message_credit_back(monkeypatch):
    _planner_down(monkeypatch)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    assert "SERVICE_BUSY" in _stream(h, sid)
    assert _tutor_messages_used(h) == 0


def test_a_delivered_stream_is_still_charged(monkeypatch):
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(_fake_stream))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    assert "event: done" in _stream(h, sid)
    assert _tutor_messages_used(h) == 1


_SECRET = "sk-live-9f3 at gpu-node-7.internal"


def _raising_stream(exc):
    def _gen(self, subject, text, role="student", history=None,
             plan=None, original_text=None, **_kw):
        def _g():
            raise exc
            yield  # pragma: no cover
        return ({"grounding_status": "grounded", "sources": []}, _g())
    return _gen


@pytest.mark.parametrize("exc, code", [
    (URLError(_SECRET), "RETRIEVER_UNAVAILABLE"),
    (KeyError(_SECRET), "INTERNAL"),
])
def test_stream_error_frames_never_carry_the_exception_text(monkeypatch, exc, code):
    """PRD I-06: the raw provider/exception text is logged, never shown."""
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(_raising_stream(exc)))
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    err = [e for e in _parse_sse(_stream(h, sid)) if e["event"] == "error"][0]["data"]
    assert err["code"] == code
    assert "gpu-node-7" not in err["message"] and "sk-live" not in err["message"]
    assert err["message"].strip()


@pytest.mark.parametrize("exc, status", [
    (URLError(_SECRET), 503),
    (ValueError(_SECRET), 502),
])
def test_plain_route_errors_never_carry_the_exception_text(monkeypatch, exc, status):
    def _boom(self, *a, **k):
        raise exc
    monkeypatch.setattr(TutorRagService, "generate_reply", _boom)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "اسید چیه؟"}, headers=h)
    assert r.status_code == status
    assert "gpu-node-7" not in r.text and "sk-live" not in r.text


def test_a_cut_answer_on_the_plain_route_is_a_502_uncharged_and_unsaved(monkeypatch):
    """The non-streamed half of RAG-005 (the image flow's transport)."""
    from ai.rag.clients import AnswerIncomplete

    def _cut(self, *a, **k):
        raise AnswerIncomplete("length")
    monkeypatch.setattr(TutorRagService, "generate_reply", _cut)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "اسید چیه؟"}, headers=h)
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "INCOMPLETE_ANSWER"
    assert _tutor_messages_used(h) == 0
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert not any(m["author"] == "user" for m in msgs)


def test_stream_endpoint_rejects_an_attachment_instead_of_answering_it(monkeypatch):
    """Images never go through /messages/stream: a reading is short structured
    JSON, nothing to stream, and the pending card comes from the non-streaming
    endpoint. Posting `{"text": "", "attachment_id": ...}` here must be
    rejected outright, not silently answered from an empty query while the
    image goes unread and unlinked."""
    calls = {"n": 0}

    def counting_read(self, attachment, *, subject, user_text):
        calls["n"] += 1
        return dict(READING)

    monkeypatch.setattr(ImageReadingService, "read", counting_read)
    h = _auth(_login())
    sid = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"}, headers=h).json()["id"]
    attachment_id = _upload(h)
    r = client.post(f"/api/app/tutor/sessions/{sid}/messages/stream",
                    json={"text": "", "attachment_id": attachment_id}, headers=h)
    assert r.status_code == 400 and r.json()["error"]["code"] == "BAD_REQUEST"
    assert calls["n"] == 0, "the image must never be read on the streaming path"
    # nothing persisted, and the attachment stays unlinked
    msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=h).json()["messages"]
    assert all(m["author"] == "ai" and m.get("id") is None for m in msgs)


# ---- quick_check answer handling --------------------------------------------
def test_option_text_beats_ordinal_parsing():
    """«دو اسبه آمدن» is an OPTION that begins with «دو» ("two"). Parsing the
    ordinal first would mark a student who typed the right answer as wrong."""
    from backend.app.services.tutor_service import TutorService
    svc = TutorService.__new__(TutorService)

    class Msg:
        quiz = {"options": ["دو اسبه آمدن", "شتابان رفتن", "سوارکاری", "خستگی"]}

    assert svc._resolve_quiz_answer(Msg(), "دو اسبه آمدن") == 0
    assert svc._resolve_quiz_answer(Msg(), "۲") == 1
    assert svc._resolve_quiz_answer(Msg(), "دوم") == 1
    assert svc._resolve_quiz_answer(Msg(), "خستگی") == 3


def test_option_letter_is_matched_as_a_whole_token():
    """«نهاد» contains «د», which is also the letter for option 4. Substring
    matching would grade a correct answer as the wrong option."""
    from backend.app.services.tutor_service import TutorService
    assert TutorService._parse_option("نهاد", 4) is None
    assert TutorService._parse_option("د", 4) == 3


def test_a_real_question_is_not_treated_as_an_answer():
    """A student may ask something else instead of answering; that message must
    reach the normal pipeline rather than being scored."""
    from backend.app.services.tutor_service import TutorService
    svc = TutorService.__new__(TutorService)

    class Msg:
        quiz = {"options": ["مفعول", "نهاد", "متمم", "مضاف‌الیه"]}

    assert svc._resolve_quiz_answer(Msg(), "تشبیه با استعاره چه فرقی دارد؟") is None
    assert svc._resolve_quiz_answer(Msg(), "نمیدونم") is None


# ---- repository primitives ---------------------------------------------------
def _repo():
    from backend.app.repositories.tutor_repository import TutorRepository
    return TutorRepository(_TestSession())


def test_to_chat_messages_batches_attachment_lookups(monkeypatch):
    """The N+1 fix: `to_chat_messages` must resolve every row's attachment via
    ONE batched query (`attachments_for_messages`), never one query per row
    the way `attachment_for_message` alone would. `_last_texts` above batches
    session previews the same way, for the same reason."""
    from backend.app.repositories.tutor_repository import TutorRepository
    repo = _repo()
    s = repo.create_session(user_id="u1", subject="شیمی")
    m1 = repo.add_message(session_id=s.id, author="user", text="اول")
    m2 = repo.add_message(session_id=s.id, author="ai", text="دوم")

    def boom(self, message_id):
        raise AssertionError(
            "attachment_for_message must not be called per row from to_chat_messages")

    monkeypatch.setattr(TutorRepository, "attachment_for_message", boom)
    out = repo.to_chat_messages([m1, m2])
    assert [o.text for o in out] == ["اول", "دوم"]
    assert all(o.attachment_url is None for o in out)


def test_image_reading_with_a_stray_status_key_still_deserializes():
    """The quiz rehydration two lines up already filters unknown keys so 'a
    malformed quiz must never 500 the thread' -- the image_reading blob needs
    the same defense. `status` lives in its own column
    (`image_reading_status`); if the JSON blob ever also carries a `status`
    key (plausible the moment a correction flow round-trips a dumped
    ImageReading back into storage), deserializing must not blow up with
    'got multiple values for keyword argument status'."""
    repo = _repo()
    s = repo.create_session(user_id="u1", subject="شیمی")
    m = repo.add_message(
        session_id=s.id, author="ai", text="خواندم",
        image_reading={"kind": "chart", "reading": "x", "subject": "",
                       "data": {}, "verbatim": ["a"], "query": "q",
                       "unclear": [], "status": "confirmed"},  # stray key
        image_reading_status="pending")
    out = repo.to_chat_message(m)
    # the column, not the stray blob key, is authoritative
    assert out.image_reading.status == "pending"
    assert out.image_reading.kind == "chart"


def test_two_sessions_can_share_a_subject():
    repo = _repo()
    a = repo.create_session(user_id="u1", subject="شیمی", subject_en="chemistry")
    b = repo.create_session(user_id="u1", subject="شیمی", subject_en="chemistry")
    assert a.id != b.id


def test_adding_a_message_touches_the_session_updated_at():
    repo = _repo()
    s = repo.create_session(user_id="u1", subject="شیمی")
    before = s.updated_at
    repo.add_message(session_id=s.id, author="user", text="سؤال")
    repo.db.refresh(s)
    assert s.updated_at > before


def test_latest_empty_session_ignores_a_session_with_a_user_message():
    repo = _repo()
    used = repo.create_session(user_id="u1", subject="شیمی")
    repo.add_message(session_id=used.id, author="user", text="سؤال")
    assert repo.latest_empty_session("u1", "شیمی") is None

    fresh = repo.create_session(user_id="u1", subject="شیمی")
    assert repo.latest_empty_session("u1", "شیمی").id == fresh.id
    # an AI-only session still counts as empty — the opener is not a user turn
    repo.add_message(session_id=fresh.id, author="ai", text="سلام")
    assert repo.latest_empty_session("u1", "شیمی").id == fresh.id
    # and another user's empty session is never returned
    assert repo.latest_empty_session("u2", "شیمی") is None


def test_delete_session_removes_its_messages():
    from backend.app.models.tutor import TutorMessage
    repo = _repo()
    s = repo.create_session(user_id="u1", subject="شیمی")
    repo.add_message(session_id=s.id, author="user", text="سؤال")
    repo.add_message(session_id=s.id, author="ai", text="پاسخ")
    sid = s.id

    repo.delete_session(s)

    assert repo.get_session(sid) is None
    # FK-level ON DELETE CASCADE is inert (PRAGMA foreign_keys is never on),
    # so this asserts the ORM relationship cascade really ran.
    left = repo.db.query(TutorMessage).filter(TutorMessage.session_id == sid).count()
    assert left == 0


def test_list_sessions_returns_counts_and_last_message():
    repo = _repo()
    s = repo.create_session(user_id="u1", subject="شیمی")
    repo.add_message(session_id=s.id, author="user", text="پیوند هیدروژنی چیست؟")
    repo.add_message(session_id=s.id, author="ai", text="پاسخ کامل")

    rows = repo.list_sessions("u1")

    assert len(rows) == 1
    assert rows[0].session.id == s.id
    assert rows[0].message_count == 2
    assert rows[0].last_text == "پاسخ کامل"


def test_list_sessions_orders_by_last_use_not_creation():
    repo = _repo()
    first = repo.create_session(user_id="u1", subject="شیمی")
    second = repo.create_session(user_id="u1", subject="شیمی")
    repo.add_message(session_id=first.id, author="user", text="سؤال تازه")

    ids = [r.session.id for r in repo.list_sessions("u1")]

    assert ids[0] == first.id and ids[1] == second.id


def test_list_sessions_filters_by_subject_and_owner():
    repo = _repo()
    chem = repo.create_session(user_id="u1", subject="شیمی")
    repo.create_session(user_id="u1", subject="ریاضی")
    repo.create_session(user_id="u2", subject="شیمی")

    rows = repo.list_sessions("u1", subject="شیمی")

    assert [r.session.id for r in rows] == [chem.id]


def test_search_matches_title_or_message_text_without_duplicates():
    repo = _repo()
    a = repo.create_session(user_id="u1", subject="شیمی", title="پیوند هیدروژنی")
    b = repo.create_session(user_id="u1", subject="شیمی", title="بدون ربط")
    # two matching messages in ONE chat must still yield ONE row
    repo.add_message(session_id=b.id, author="user", text="بنزن چیست؟")
    repo.add_message(session_id=b.id, author="ai", text="بنزن یک حلقهٔ آروماتیک است")
    repo.create_session(user_id="u1", subject="ریاضی", title="هیچ")

    by_title = repo.list_sessions("u1", q="هیدروژنی")
    by_text = repo.list_sessions("u1", q="بنزن")

    assert [r.session.id for r in by_title] == [a.id]
    assert [r.session.id for r in by_text] == [b.id]


def test_list_sessions_paginates():
    repo = _repo()
    for _ in range(3):
        repo.create_session(user_id="u1", subject="شیمی")
    assert len(repo.list_sessions("u1", limit=2)) == 2
    assert len(repo.list_sessions("u1", limit=2, offset=2)) == 1


# ---- multi-chat API ----------------------------------------------------------
def _new_chat(h, subject="شیمی") -> str:
    return client.post("/api/app/tutor/sessions", json={"subject": subject},
                       headers=h).json()["id"]


def test_new_chat_reuses_an_empty_one_but_not_a_used_one():
    h = _auth(_login())
    first = _new_chat(h)
    assert _new_chat(h) == first          # still empty -> same chat

    # a DIFFERENT subject must never reuse this subject's empty chat, even
    # though "first" is still empty (latest_empty_session is subject-scoped)
    math = _new_chat(h, "ریاضی")
    assert math != first

    client.post(f"/api/app/tutor/sessions/{first}/messages",
                json={"text": "پیوند هیدروژنی چیست؟"}, headers=h)

    second = _new_chat(h)
    assert second != first                # now used -> a genuinely new chat
    ids = [s["id"] for s in client.get("/api/app/tutor/sessions", headers=h).json()["sessions"]]
    assert set(ids) == {first, second, math}


def test_session_list_carries_the_summary_fields():
    h = _auth(_login())
    sid = _new_chat(h)
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "بنزن چیست؟"}, headers=h)

    s = client.get("/api/app/tutor/sessions", headers=h).json()["sessions"][0]

    assert s["subject"] == "شیمی" and s["subject_en"] == "chemistry"
    assert s["message_count"] == 2          # the question and the answer
    assert "بنزن" in s["last_message_preview"]
    assert s["updated_at"]


def test_session_list_filters_by_subject_and_query():
    h = _auth(_login())
    chem = _new_chat(h, "شیمی")
    client.post(f"/api/app/tutor/sessions/{chem}/messages",
                json={"text": "بنزن چیست؟"}, headers=h)
    math = _new_chat(h, "ریاضی")

    only_math = client.get("/api/app/tutor/sessions?subject=ریاضی", headers=h)
    found = client.get("/api/app/tutor/sessions?q=بنزن", headers=h)

    assert [s["id"] for s in only_math.json()["sessions"]] == [math]
    assert [s["id"] for s in found.json()["sessions"]] == [chem]


def test_session_list_negative_limit_is_clamped_not_unbounded():
    """`?limit=-1` must not bypass the pagination cap. SQLite treats a
    negative SQL LIMIT as unlimited, so the route has to clamp below too, not
    just above (min(limit, 100) alone leaves -1 as -1)."""
    h = _auth(_login())
    for i in range(3):
        sid = _new_chat(h)
        client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": f"سؤال {i}"}, headers=h)

    r = client.get("/api/app/tutor/sessions?limit=-1", headers=h)

    assert r.status_code == 200, r.text
    assert len(r.json()["sessions"]) <= 1


def test_delete_session_is_owner_scoped_and_clears_messages():
    ha, hb = _auth(_login("09120000001")), _auth(_login("09120000002"))
    sid = _new_chat(ha)
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "سؤال"}, headers=ha)

    # another user cannot see it, let alone delete it
    assert client.delete(f"/api/app/tutor/sessions/{sid}", headers=hb).status_code == 404

    assert client.delete(f"/api/app/tutor/sessions/{sid}", headers=ha).status_code == 204
    assert client.get("/api/app/tutor/sessions", headers=ha).json()["sessions"] == []
    assert client.get(f"/api/app/tutor/sessions/{sid}/messages",
                      headers=ha).status_code == 404
    from backend.app.models.tutor import TutorMessage
    db = _TestSession()
    assert db.query(TutorMessage).filter(TutorMessage.session_id == sid).count() == 0


def test_delete_requires_auth():
    assert client.delete("/api/app/tutor/sessions/x").status_code == 401


# ---- titles ------------------------------------------------------------------
def test_fallback_title_truncates_on_a_word_boundary():
    from backend.app.services.tutor_title_service import fallback_title
    assert fallback_title("  بنزن   چیست؟  ") == "بنزن چیست؟"
    long = "چرا پیوند هیدروژنی در آب باعث بالا رفتن نقطهٔ جوش آن می‌شود"
    out = fallback_title(long)
    assert len(out) <= 41 and out.endswith("…") and " " in out
    assert not out.startswith(" ")


def test_first_user_message_titles_the_chat():
    h = _auth(_login())
    sid = _new_chat(h)
    assert client.get("/api/app/tutor/sessions", headers=h).json()["sessions"][0]["title"] is None

    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "بنزن چیست؟"}, headers=h)

    assert client.get("/api/app/tutor/sessions",
                      headers=h).json()["sessions"][0]["title"] == "بنزن چیست؟"


def test_a_later_message_does_not_retitle_the_chat():
    h = _auth(_login())
    sid = _new_chat(h)
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "بنزن چیست؟"}, headers=h)
    client.post(f"/api/app/tutor/sessions/{sid}/messages",
                json={"text": "یک مثال بزن"}, headers=h)

    assert client.get("/api/app/tutor/sessions",
                      headers=h).json()["sessions"][0]["title"] == "بنزن چیست؟"


def test_generate_title_keeps_the_fallback_when_the_model_fails(monkeypatch):
    from backend.app.services import tutor_title_service as tts
    repo = _repo()
    s = repo.create_session(user_id="u1", subject="شیمی", title="بنزن چیست؟")

    def boom(messages, max_tokens=0):
        raise URLError("provider down")
    monkeypatch.setattr(tts.llm_client, "complete", boom)

    tts.generate_title(s.id, "بنزن چیست؟")   # must not raise

    repo.db.refresh(s)
    assert s.title == "بنزن چیست؟"


def test_generate_title_replaces_the_fallback_and_normalizes_the_model_output(monkeypatch):
    from backend.app.services import tutor_title_service as tts
    repo = _repo()
    s = repo.create_session(user_id="u1", subject="شیمی", title="بنزن چیست؟")

    monkeypatch.setattr(tts, "SessionLocal", _TestSession)

    def fake_complete(messages, max_tokens=0):
        return '  "ساختار و خواص بنزن"  '
    monkeypatch.setattr(tts.llm_client, "complete", fake_complete)

    tts.generate_title(s.id, "بنزن چیست؟")

    repo.db.refresh(s)
    assert s.title == "ساختار و خواص بنزن"
