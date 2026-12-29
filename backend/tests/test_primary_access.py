#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T09: primary capabilities, profile rules and server-side scope gating."""
import types

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.main import app
from backend.app.config import settings
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401
from backend.app.models.auth import User
from backend.app.services.auth_service import profile_complete
from backend.app.services.primary.access import (
    PrimaryDomainError, capabilities, normalize_primary_grade,
    normalize_primary_subject, resolve_scope,
)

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

    root = tmp_path_factory.mktemp("v2root")
    units = []
    for code, grade in (("305", "3"), ("405", "4")):
        sp = [{"pdf_page": 10, "printed_page": 10, "order": 0,
               "bbox": [0.1, 0.1, 0.8, 0.2]}]
        units.append(Unit(
            unit_id=f"u-{code}", parent_id=None, book_id=f"primary_1405_{code}",
            education_level="primary", academic_year="1405-1406", grade=grade,
            subject_id="math", chapter_id="1", lesson_id=None, section="تمرین",
            exercise_no="1", part=None, kind="exercise", sequence=0,
            pdf_page=10, printed_page=10,
            bbox=[0.1, 0.1, 0.8, 0.2],
            spans=sp,
            figure_ids=[], requires_visual=False, raw_text="تمرین",
            search_text="ریاضی تمرین", source_sha256="e" * 64,
            content_hash=compute_content_hash(
                raw_text="تمرین", figure_ids=[], parent_id=None,
                kind="exercise", exercise_no="1", part=None, spans=sp),
            method="layout_rules", confidence=0.9,
            review_status="auto",
        ))
    target = root / "staging" / "build"
    from types import SimpleNamespace
    from ai.primary.quality import build_qa
    pages = [{"book_id": b.book_id, "pdf_page": p, "printed_page": p if p == 10 else None,
              "status": "content" if p == 10 else "structural", "reasons": [], "method": "test", "blocks": [],
              "review_status": "auto"} for b in units for p in range(1, 11)]
    books = [SimpleNamespace(book_id=b.book_id, pages=10) for b in units]
    qa = build_qa(books, pages, units, [])
    build_index(units, target, _FakeEmbedder(), pages=pages, qa=qa,
                catalog=[{"book_id": b.book_id, "pages": 10} for b in books],
                cache_dir=root / "cache")
    release_id = seal_build(target, releases_root=root / "releases")
    return root, release_id


@pytest.fixture(autouse=True)
def _clean_db_and_flags(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.setattr(settings, "PRIMARY_V2_ENABLED", False)
    monkeypatch.setattr(settings, "PRIMARY_V2_RELEASE", "")
    monkeypatch.setattr(settings, "PRIMARY_V2_GRADES", "")
    monkeypatch.setattr(settings, "PRIMARY_V2_USER_IDS", "")
    monkeypatch.setattr(settings, "PRIMARY_V2_LEARNING_ENABLED", False)
    monkeypatch.setattr(settings, "PRIMARY_V2_OUTPUT_ROOT", "")
    yield


def _login(phone="09123456789"):
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    body = client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()
    return body["token"], body["user"]["id"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _patch(token, grade, field, name="دانش‌آموز"):
    return client.patch("/api/auth/me", headers=_auth(token),
                        json={"display_name": name, "grade": grade, "field": field})


def _enable(monkeypatch, release_id, root, grades="3,4", users="*", learning=False):
    monkeypatch.setattr(settings, "PRIMARY_V2_ENABLED", True)
    monkeypatch.setattr(settings, "PRIMARY_V2_RELEASE", release_id)
    monkeypatch.setattr(settings, "PRIMARY_V2_GRADES", grades)
    monkeypatch.setattr(settings, "PRIMARY_V2_USER_IDS", users)
    monkeypatch.setattr(settings, "PRIMARY_V2_LEARNING_ENABLED", learning)
    monkeypatch.setattr(settings, "PRIMARY_V2_OUTPUT_ROOT", str(root))


def test_primary_access_contract(monkeypatch, primary_release):
    token, uid = _login()
    # default: capabilities are completely off
    caps = client.get("/api/auth/capabilities", headers=_auth(token))
    assert caps.status_code == 200
    data = caps.json()
    assert {k: data[k] for k in ("primary_grades", "primary_active", "primary_learning")} == {
        "primary_grades": [], "primary_active": False, "primary_learning": False}
    assert len(data["grades"]) == 12

    # primary profile needs no field; stored field is cleared server-side
    r = _patch(token, "سوم", None)
    assert r.status_code == 200, r.text
    assert r.json()["is_complete"] is True
    assert r.json()["field"] is None
    with _TestSession() as db:
        stored = db.get(User, uid)
        assert stored.field is None
        assert stored.grade == "سوم"
        assert profile_complete(stored) is True

    # high-school without a field is rejected with 422
    assert _patch(token, "دهم", None).status_code == 422

    # switching back and forth clears/keeps field correctly
    r = _patch(token, "دهم", "ریاضی و فیزیک")
    assert r.status_code == 200 and r.json()["field"] == "ریاضی و فیزیک"
    r = _patch(token, "چهارم", "علوم تجربی")
    assert r.status_code == 200 and r.json()["field"] is None
    assert r.json()["is_complete"] is True

    # invalid grade rejected
    bad = _patch(token, "هفتم", "x")
    assert bad.status_code == 422

    # V1 auth response keys stay intact
    me = client.get("/api/auth/me", headers=_auth(token)).json()
    assert {"id", "phone", "display_name", "grade", "field", "is_complete"} <= set(me)

    # disabled existing primary user stays complete, capabilities stay inactive
    caps = client.get("/api/auth/capabilities", headers=_auth(token)).json()
    assert caps["primary_active"] is False and caps["primary_grades"] == []

    root, release_id = primary_release
    _enable(monkeypatch, release_id, root, grades="3,4")
    caps = client.get("/api/auth/capabilities", headers=_auth(token)).json()
    assert {k: caps[k] for k in ("primary_grades", "primary_active", "primary_learning")} == {
        "primary_grades": ["3", "4"], "primary_active": True, "primary_learning": False}
    assert len(caps["grades"]) == 12
    monkeypatch.setattr(settings, "PRIMARY_V2_LEARNING_ENABLED", True)
    caps = client.get("/api/auth/capabilities", headers=_auth(token)).json()
    assert caps["primary_learning"] is True

    # user outside the allowlist sees no primary options
    monkeypatch.setattr(settings, "PRIMARY_V2_USER_IDS", "someone-else")
    caps = client.get("/api/auth/capabilities", headers=_auth(token)).json()
    assert {k: caps[k] for k in ("primary_grades", "primary_active", "primary_learning")} == {
        "primary_grades": [], "primary_active": False, "primary_learning": False}
    assert len(caps["grades"]) == 12
    user = types.SimpleNamespace(id=uid, grade="چهارم")
    with pytest.raises(PrimaryDomainError) as exc:
        resolve_scope(user, "ریاضی")
    assert exc.value.code == "PRIMARY_NOT_ALLOWED"


def test_scope_resolution_and_grade_ambiguity(monkeypatch, primary_release):
    root, release_id = primary_release
    _enable(monkeypatch, release_id, root, grades="3,4,5", users="*")
    user3 = types.SimpleNamespace(id="u3", grade="سوم")
    user4 = types.SimpleNamespace(id="u4", grade="پایه چهارم")
    senior = types.SimpleNamespace(id="u12", grade="دوازدهم")
    user5 = types.SimpleNamespace(id="u5", grade="پنجم")

    scope3 = resolve_scope(user3, "ریاضی ۳ دبستان")
    assert scope3 is not None
    assert scope3.grade == "3" and scope3.book_id == "primary_1405_305"
    assert scope3.subject_id == "math" and scope3.release_id == release_id

    scope4 = resolve_scope(user4, "ریاضی ۳ دبستان")
    assert scope4.grade == "4" and scope4.book_id == "primary_1405_405"

    # V1 profile: no V2 scope, no error -> high-school path stays untouched
    assert resolve_scope(senior, "ریاضی ۳") is None

    # configured grade without a ready book -> separate source error
    with pytest.raises(PrimaryDomainError) as exc:
        resolve_scope(user5, "ریاضی")
    assert exc.value.code == "PRIMARY_SOURCE_UNAVAILABLE"

    # unknown primary subject / high-school subject
    with pytest.raises(PrimaryDomainError) as exc:
        resolve_scope(user4, "شیمی")
    assert exc.value.code == "PRIMARY_SUBJECT_UNSUPPORTED"

    # disabled feature and missing release are distinct errors
    monkeypatch.setattr(settings, "PRIMARY_V2_ENABLED", False)
    with pytest.raises(PrimaryDomainError) as exc:
        resolve_scope(user3, "ریاضی")
    assert exc.value.code == "PRIMARY_DISABLED" and exc.value.status_code == 403
    monkeypatch.setattr(settings, "PRIMARY_V2_ENABLED", True)
    monkeypatch.setattr(settings, "PRIMARY_V2_RELEASE", "")
    with pytest.raises(PrimaryDomainError) as exc:
        resolve_scope(user3, "ریاضی")
    assert exc.value.code == "PRIMARY_RELEASE_UNAVAILABLE"

    # grade not enabled at all
    monkeypatch.setattr(settings, "PRIMARY_V2_RELEASE", release_id)
    monkeypatch.setattr(settings, "PRIMARY_V2_GRADES", "3,4")
    with pytest.raises(PrimaryDomainError) as exc:
        resolve_scope(user5, "ریاضی")
    assert exc.value.code == "PRIMARY_GRADE_DISABLED"


def test_normalizers():
    assert normalize_primary_grade("سوم") == "3"
    assert normalize_primary_grade("پایه چهارم") == "4"
    assert normalize_primary_grade("کلاس پنجم") == "5"
    assert normalize_primary_grade("6") == "6"
    assert normalize_primary_grade("ششم دبستان") == "6"
    assert normalize_primary_grade("دهم") is None
    assert normalize_primary_grade("یازدهم") is None
    assert normalize_primary_grade("هفتم") is None
    assert normalize_primary_subject("ریاضی ۳ دبستان") == "math"
    assert normalize_primary_subject("نگارش") == "writing"
    assert normalize_primary_subject("شیمی") is None


def test_disabled_existing_primary_profile_stays_complete():
    user = User(phone="+989000000001", display_name="سارا", grade="چهارم", field=None)
    assert profile_complete(user) is True
    assert capabilities(types.SimpleNamespace(id="u", grade="چهارم")) == {
        "primary_grades": [], "primary_active": False, "primary_learning": False}
