#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T10: primary tutor answers/stream, citation gate and session isolation."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.main import app
from backend.app.config import settings
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.progress  # noqa: F401
from backend.app.models.billing import Plan
from backend.app.services.billing.features import FEATURE_KEYS
from backend.app.services.primary.access import resolve_scope
from backend.app.services.primary.tutor import PrimaryTutor
from backend.app.services.tutor_rag_service import TutorRagService
from backend.app.services.tutor_service import TutorService
from backend.app.repositories.tutor_repository import TutorRepository
from ai.primary.release import open_release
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


@pytest.fixture(scope="module")
def primary_release(tmp_path_factory):
    from ai.primary.index import build_index, seal_build
    from ai.primary.units import Unit, compute_content_hash

    root = tmp_path_factory.mktemp("v2root-tutor")
    units = []
    specs = [("405", "4", "نصف و کسر"), ("505", "5", "نصف و کسر")]
    for code, grade, text in specs:
        span = {"pdf_page": 48, "printed_page": 42, "order": 0,
                "bbox": [0.1, 0.1, 0.8, 0.2]}
        units.append(Unit(
            unit_id=f"u-{code}-2", parent_id=None, book_id=f"primary_1405_{code}",
            education_level="primary", academic_year="1405-1406", grade=grade,
            subject_id="math", chapter_id="1", lesson_id=None, section="تمرین",
            exercise_no="2", part=None, kind="exercise", sequence=0,
            pdf_page=48, printed_page=42, bbox=[0.1, 0.1, 0.8, 0.2],
            spans=[span], figure_ids=[], requires_visual=False,
            raw_text="2- کدام شکل از نصف کوچک‌تر است؟", search_text=text,
            source_sha256="e" * 64,
            content_hash=compute_content_hash(
                raw_text="2- کدام شکل از نصف کوچک‌تر است؟", figure_ids=[],
                parent_id=None, kind="exercise", exercise_no="2", part=None, spans=[span]),
            method="layout_rules", confidence=0.9, review_status="auto",
        ))
    target = root / "staging" / "build"
    from types import SimpleNamespace
    from ai.primary.quality import build_qa
    pages = [{"book_id": b.book_id, "pdf_page": p, "printed_page": p if p == 48 else None,
              "status": "content" if p == 48 else "structural", "reasons": [], "method": "test", "blocks": [],
              "review_status": "auto"} for b in units for p in range(1, 49)]
    books = [SimpleNamespace(book_id=b.book_id, pages=48) for b in units]
    qa = build_qa(books, pages, units, [])
    build_index(units, target, _FakeEmbedder(), pages=pages, qa=qa,
                catalog=[{"book_id": b.book_id, "pages": 48} for b in books],
                cache_dir=root / "cache")
    release_id = seal_build(target, releases_root=root / "releases")
    return root, release_id


class FakeProvider:
    def __init__(self, mode="grounded"):
        self.mode = mode
        self.calls = []

    def __call__(self, messages):
        self.calls.append(messages)
        if self.mode == "raise":
            raise RuntimeError("provider cut")
        if self.mode == "fake_citation":
            return "طبق صفحه کتاب [9] این‌طور است."
        return "نصف کوچک‌تر است [1]."


V1_CALLS = {"count": 0}


def _fake_v1_reply(self, *a, **kw):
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
    monkeypatch.setattr(settings, "ATTACHMENT_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ATTACHMENT_URL_SECRET", "test-secret")
    monkeypatch.setattr("ai.primary.retrieve.embed_query",
                        lambda text: [0.1, 0.2, 0.3, 0.4])
    monkeypatch.setattr(TutorRagService, "generate_reply", _fake_v1_reply)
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


def _open_session(token, subject="ریاضی"):
    return client.post("/api/app/tutor/sessions", headers=_auth(token),
                       json={"subject": subject})


def test_primary_tutor_contract(primary_release, monkeypatch):
    root, release_id = primary_release
    release = open_release(release_id, root=root)
    scope = Scope("4", "primary_1405_405", "math", release_id)
    provider = FakeProvider()
    monkeypatch.setattr("ai.primary.retrieve.embed_query",
                        lambda text: [0.1, 0.2, 0.3, 0.4])
    tutor = PrimaryTutor(release, provider=provider, learning_enabled=False)
    turn = {"text": "تمرین ۲ صفحه ۴۲"}
    sync_result = tutor.answer(scope, turn)
    assert sync_result.grounding_status == "grounded"
    assert sync_result.billable is True
    assert sync_result.evidence["sources"]
    assert sync_result.evidence["sources"][0]["chunk_id"] == "u-405-2"
    assert sync_result.evidence["sources"][0]["page_start"] == 42
    assert len(provider.calls) == 1
    system_prompt = provider.calls[0][0]["content"]
    assert "راهنمای پایه" in system_prompt
    assert "در هر گام فقط یک راهنمایی" in system_prompt  # grade 3–4 band
    assert "منابع:" in system_prompt
    assert V1_CALLS["count"] == 0  # V2 never calls the V1 prompt/answer path

    frames = list(tutor.stream(scope, turn))
    done = [f for f in frames if f["event"] == "done"][-1]
    stream_evidence = done["answer"]["evidence"]
    assert stream_evidence == sync_result.evidence
    assert [f for f in frames if f["event"] == "token"][0]["delta"] == sync_result.text

    # fabricated citation is rejected (buffered, no tokens for bad answer)
    bad_provider = FakeProvider(mode="fake_citation")
    bad = PrimaryTutor(release, provider=bad_provider).answer(scope, turn)
    assert bad.grounding_status == "insufficient"
    assert bad.evidence == {"sources": []}
    assert bad.billable is False and bad.charged == 0
    bad_frames = list(PrimaryTutor(release, provider=FakeProvider(mode="fake_citation")).stream(scope, turn))
    assert "9" not in bad_frames[-2].get("delta", "")  # token is the safe message

    # no sources -> controlled insufficient, zero provider calls, not billable
    no_src_provider = FakeProvider()
    no_sources = PrimaryTutor(release, provider=no_src_provider).answer(
        scope, {"text": "واژه‌ای‌که‌هیچ‌جا‌نیست xyzzy"})
    assert no_sources.grounding_status == "insufficient"
    assert no_sources.charged == 0 and no_sources.billable is False
    assert no_src_provider.calls == []

    # learning suggestion only when flag is enabled
    learning = PrimaryTutor(release, provider=FakeProvider(), learning_enabled=True).answer(scope, turn)
    assert learning.roadmap_suggestion is not None
    assert sync_result.roadmap_suggestion is None


def test_empty_chat_v1_and_v2_are_distinct(primary_release):
    token, uid = _login()
    assert _set_profile(token, "دوازدهم", "ریاضی و فیزیک").status_code == 200
    v1_session = _open_session(token, "ریاضی").json()
    assert v1_session["primary_scope"] is None
    # primary session with the same subject must not reuse the V1 empty chat
    assert _set_profile(token, "چهارم", None).status_code == 200
    v2_session = _open_session(token, "ریاضی").json()
    assert v2_session["id"] != v1_session["id"]
    assert v2_session["primary_scope"]["grade"] == "4"
    assert v2_session["primary_scope"]["book_id"] == "primary_1405_405"
    # reuse only within the same primary scope
    assert _open_session(token, "ریاضی").json()["id"] == v2_session["id"]
    # switching back to high school opens a fresh V1 chat, not the primary one
    assert _set_profile(token, "دوازدهم", "ریاضی و فیزیک").status_code == 200
    back_v1 = _open_session(token, "ریاضی").json()
    assert back_v1["id"] == v1_session["id"]
    assert back_v1["id"] != v2_session["id"]
    assert back_v1["primary_scope"] is None


def test_primary_message_flow_scope_change_stream_and_cut(primary_release, monkeypatch):
    token, uid = _login(phone="09123456780")
    other_token, _ = _login(phone="09123456781")
    assert _set_profile(token, "چهارم", None).status_code == 200
    provider = FakeProvider()
    monkeypatch.setattr("backend.app.services.primary.tutor.get_primary_provider",
                        lambda: provider)
    session = _open_session(token, "ریاضی").json()
    sid = session["id"]

    r = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    headers=_auth(token),
                    json={"text": "تمرین ۲ صفحه ۴۲"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ai"]["answer_meta"]["grounding_status"] == "grounded"
    assert body["ai"]["evidence"]["sources"]
    assert body["ai"]["evidence"]["sources"][0]["page_start"] == 42

    # another user cannot post to this session
    other = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                        headers=_auth(other_token),
                        json={"text": "سلام"})
    assert other.status_code == 404

    # no-sources turn is stored as insufficient and is non-billable
    no_prov = FakeProvider()
    monkeypatch.setattr("backend.app.services.primary.tutor.get_primary_provider",
                        lambda: no_prov)
    r2 = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                     headers=_auth(token),
                     json={"text": "واژه‌ای‌که‌هیچ‌جا‌نیست xyzzy"})
    assert r2.status_code == 200
    assert r2.json()["ai"]["answer_meta"]["grounding_status"] == "insufficient"
    assert no_prov.calls == []

    # stream: sync and stream evidence match for the same deterministic answer
    monkeypatch.setattr("backend.app.services.primary.tutor.get_primary_provider",
                        lambda: FakeProvider())
    sync_session = _open_session(token, "ریاضی").json()["id"]
    # the old session has messages; open_session creates a fresh empty one
    assert sync_session != sid
    sync_resp = client.post(f"/api/app/tutor/sessions/{sync_session}/messages",
                            headers=_auth(token), json={"text": "تمرین ۲ صفحه ۴۲"})
    assert sync_resp.status_code == 200
    sync_evidence = sync_resp.json()["ai"]["evidence"]
    stream_session = _open_session(token, "ریاضی").json()["id"]
    assert stream_session != sync_session
    stream_resp = client.post(f"/api/app/tutor/sessions/{stream_session}/messages/stream",
                              headers=_auth(token), json={"text": "تمرین ۲ صفحه ۴۲"})
    assert stream_resp.status_code == 200
    events = [b for b in stream_resp.text.split("\n\n") if b.strip()]
    done_event = [b for b in events if "event: done" in b]
    assert done_event, stream_resp.text
    done_payload = json.loads(done_event[-1].split("data: ", 1)[1])
    assert done_payload["ai"]["evidence"] == sync_evidence

    # stream cut: provider failure yields SSE error and persists nothing
    cut_provider = FakeProvider(mode="raise")
    monkeypatch.setattr("backend.app.services.primary.tutor.get_primary_provider",
                        lambda: cut_provider)
    cut_session = _open_session(token, "ریاضی").json()["id"]
    cut_resp = client.post(f"/api/app/tutor/sessions/{cut_session}/messages/stream",
                           headers=_auth(token), json={"text": "تمرین ۲ صفحه ۴۲"})
    assert cut_resp.status_code == 200
    assert "event: error" in cut_resp.text
    msgs = client.get(f"/api/app/tutor/sessions/{cut_session}/messages",
                      headers=_auth(token)).json()["messages"]
    assert len(msgs) == 1  # only the ephemeral opener, nothing persisted

    # changing grade makes the old conversation readable but not continuable
    assert _set_profile(token, "پنجم", None).status_code == 200
    old_msgs = client.get(f"/api/app/tutor/sessions/{sid}/messages", headers=_auth(token))
    assert old_msgs.status_code == 200 and old_msgs.json()["messages"]
    blocked = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                          headers=_auth(token), json={"text": "سلام"})
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "PRIMARY_SCOPE_MISMATCH"
    new_session = _open_session(token, "ریاضی").json()
    assert new_session["id"] != sid and new_session["primary_scope"]["grade"] == "5"


def test_legacy_tutor_table_rebuild_keeps_primary_scope():
    from backend.app.database import (
        _drop_legacy_tutor_session_unique, _sync_missing_columns,
    )
    from sqlalchemy import create_engine, inspect, text

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text(
            'CREATE TABLE tutor_sessions ('
            ' "id" VARCHAR(36) NOT NULL PRIMARY KEY,'
            ' "user_id" VARCHAR(36), "subject" VARCHAR(80),'
            ' "subject_en" VARCHAR(40), "title" VARCHAR(120),'
            ' "created_at" DATETIME, "updated_at" DATETIME,'
            ' CONSTRAINT uq_tutor_session_user_subject UNIQUE (user_id, subject))'))
        conn.execute(text(
            "INSERT INTO tutor_sessions (id, user_id, subject, title) "
            "VALUES ('s1', 'u1', 'ریاضی', 't')"))
    import backend.app.models.tutor  # noqa: F401
    _sync_missing_columns(engine)
    _drop_legacy_tutor_session_unique(engine)
    cols = {c["name"] for c in inspect(engine).get_columns("tutor_sessions")}
    assert "primary_scope" in cols
    with engine.connect() as conn:
        row = conn.execute(text("SELECT id, primary_scope FROM tutor_sessions")).fetchone()
    assert row[0] == "s1" and row[1] is None
