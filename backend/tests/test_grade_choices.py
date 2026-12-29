#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Task 01: grade choices (1..12) and idempotent grade-interest registration."""
import types
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.api.routes.auth import get_current_user
from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.errors import APIError
from backend.app.main import app
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.marketing  # noqa: F401
from backend.app.models.auth import User
from backend.app.services.auth_service import profile_complete
from backend.app.services.billing.credit_service import CreditService


class _FakeRelease:
    def __init__(self, books, collections, release_id="rel-1"):
        self._books = list(books)
        self.manifest = {"collections": {k: {} for k in collections}}
        self.release_id = release_id

    def books(self):
        return list(self._books)


def _settings(**overrides):
    defaults = dict(
        PRIMARY_V2_ENABLED=True,
        PRIMARY_V2_RELEASE="rel-1",
        PRIMARY_V2_GRADES="3,4,5,6",
        PRIMARY_V2_USER_IDS="*",
        PRIMARY_V2_OUTPUT_ROOT="",
        PRIMARY_V2_LEARNING_ENABLED=False,
    )
    defaults.update(overrides)
    return types.SimpleNamespace(**defaults)


@pytest.fixture
def file_db(tmp_path):
    db_path = tmp_path / "grades.sqlite3"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 10},
        future=True,
    )
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(engine)
    yield engine, Session
    engine.dispose()


def _make_user(Session, user_id="u-1", phone="+989120000001", **kwargs):
    with Session() as db:
        u = User(id=user_id, phone=phone, **kwargs)
        db.add(u)
        db.commit()
        db.refresh(u)
        return u


def test_double_interest_and_outage(file_db, monkeypatch):
    from backend.app.models.grade_interest import GradeInterest
    from backend.app.services.grade_choices import grade_choices, register_interest

    _, Session = file_db
    user = _make_user(Session, user_id="u-1")

    # Release ready for grade 5 math, but user is NOT allowed.
    denied_settings = _settings(PRIMARY_V2_USER_IDS="other-user")
    ready_release = _FakeRelease(["primary_1405_505"], ["math"])
    denied_grades = grade_choices(
        user, settings_obj=denied_settings, release_loader=lambda *_: ready_release
    )
    denied_5 = next(g for g in denied_grades if g.grade == 5)

    # User allowed, grade 5 configured, but release fails to load -> retry.
    def _boom(*_):
        raise RuntimeError("release disk unavailable")

    broken_grades = grade_choices(
        user, settings_obj=_settings(), release_loader=_boom
    )
    broken_release_5 = next(g for g in broken_grades if g.grade == 5)

    grades = grade_choices(
        user, settings_obj=denied_settings, release_loader=lambda *_: ready_release
    )
    grade_10 = next(g for g in grades if g.grade == 10)

    # Double registration across two independent DB connections -> 1 row.
    with Session() as db1, Session() as db2:
        assert register_interest(
            db1, user, 5, settings_obj=denied_settings, release_loader=lambda *_: ready_release
        ) is True
        assert register_interest(
            db2, user, 5, settings_obj=denied_settings, release_loader=lambda *_: ready_release
        ) is True

    with Session() as db:
        interest_rows = db.query(GradeInterest).filter_by(user_id=user.id, grade=5).count()
        refreshed = db.get(User, user.id)
        assert refreshed.grade is None

    assert (len(grades), interest_rows, profile_complete(refreshed)) == (12, 1, False)
    assert (denied_5.state, broken_release_5.state, grade_10.requires_field) == (
        "interest",
        "retry",
        True,
    )
    assert [g.label for g in grades] == [
        "اول", "دوم", "سوم", "چهارم", "پنجم", "ششم",
        "هفتم", "هشتم", "نهم", "دهم", "یازدهم", "دوازدهم",
    ]


def test_interest_rejects_available_and_retry_and_preserves_state(file_db):
    from backend.app.models.grade_interest import GradeInterest
    from backend.app.services.grade_choices import grade_choices, register_interest

    _, Session = file_db
    user = _make_user(Session, user_id="u-2")
    ready = _FakeRelease(["primary_1405_505"], ["math"])
    s = _settings(PRIMARY_V2_GRADES="5", PRIMARY_V2_USER_IDS="u-2")

    # Grade 5 is available with a ready book.
    choices = grade_choices(user, settings_obj=s, release_loader=lambda *_: ready)
    assert next(g for g in choices if g.grade == 5).state == "available"
    # Grade 4 is not configured -> interest.
    assert next(g for g in choices if g.grade == 4).state == "interest"
    # Release exists with book missing collection -> interest.
    no_col = _FakeRelease(["primary_1405_505"], [])
    choices_no_col = grade_choices(user, settings_obj=s, release_loader=lambda *_: no_col)
    assert next(g for g in choices_no_col if g.grade == 5).state == "interest"

    with Session() as db:
        with pytest.raises(APIError) as exc_avail:
            register_interest(db, user, 10, settings_obj=s, release_loader=lambda *_: ready)
        assert exc_avail.value.status_code == 400

        with pytest.raises(APIError) as exc_prim:
            register_interest(db, user, 5, settings_obj=s, release_loader=lambda *_: ready)
        assert exc_prim.value.status_code == 400

        def _fail(*_):
            raise OSError("missing manifest")

        with pytest.raises(APIError) as exc_retry:
            register_interest(db, user, 5, settings_obj=s, release_loader=_fail)
        assert exc_retry.value.status_code == 409

        # Registering for grade 7 does not mutate profile or credits.
        credits_before = CreditService(db).balance(user.id)
        assert register_interest(db, user, 7, settings_obj=s, release_loader=lambda *_: ready) is True
        assert db.query(GradeInterest).filter_by(user_id=user.id).count() == 1
        assert CreditService(db).balance(user.id) == credits_before
        refreshed = db.get(User, user.id)
        assert refreshed.grade is None
        assert refreshed.field is None


def test_grade_interest_api_auth_and_concurrent_posts(file_db, monkeypatch):
    from backend.app.models.grade_interest import GradeInterest

    _, Session = file_db
    user = _make_user(Session, user_id="u-api")
    monkeypatch.setattr(settings, "PRIMARY_V2_ENABLED", False)

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    try:
        unauth_client = TestClient(app)
        assert unauth_client.get("/api/auth/capabilities").status_code == 401
        assert unauth_client.post("/api/auth/grade-interest", json={"grade": 8}).status_code == 401

        app.dependency_overrides[get_current_user] = lambda: user
        client = TestClient(app)

        caps = client.get("/api/auth/capabilities")
        assert caps.status_code == 200
        body = caps.json()
        assert body["primary_grades"] == []
        assert body["primary_active"] is False
        assert body["primary_learning"] is False
        assert len(body["grades"]) == 12
        assert next(g for g in body["grades"] if g["grade"] == 8)["state"] == "interest"
        assert next(g for g in body["grades"] if g["grade"] == 10)["state"] == "available"
        assert next(g for g in body["grades"] if g["grade"] == 10)["requires_field"] is True

        def _post(_):
            with TestClient(app) as c:
                return c.post("/api/auth/grade-interest", json={"grade": 8})

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(_post, range(2)))

        assert [r.status_code for r in responses] == [200, 200]
        assert [r.json() for r in responses] == [{"registered": True}, {"registered": True}]

        with Session() as db:
            assert db.query(GradeInterest).filter_by(user_id=user.id, grade=8).count() == 1
    finally:
        app.dependency_overrides.clear()
