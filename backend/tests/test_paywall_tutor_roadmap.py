#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The paywall as a learner meets it on the tutor and roadmap surfaces."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.main import app
from backend.app.config import settings
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.billing  # noqa: F401
from backend.app.models.billing import Plan
from backend.app.repositories.billing_repository import BillingRepository
from backend.app.services.billing import windows

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset():
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _Session()
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
                limits={"tutor.message": {"daily": 1, "monthly": 5},
                        "roadmap.generate": {"daily": 1, "monthly": 5},
                        "roadmap.node": {"daily": 1, "monthly": 5}}))
    db.commit()
    db.close()
    yield


def _login(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _session_id(auth) -> str:
    return client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                       headers=auth).json()["id"]


# TutorService.post_message returns Tuple[ChatMessage, ChatMessage] (user, ai),
# not the {"reply": ...} shape the original scaffold guessed — that shape
# unpacks into a ValueError (1 dict key into 2 targets) and every mocked call
# 502s before the paywall gets a chance to run. Two plain dicts satisfy both
# the tuple-unpack in post_message() and PostMessageResponse's ChatMessage
# validation.
_MOCK_REPLY = ({"author": "user", "text": "سلام", "id": "u1"},
              {"author": "ai", "text": "سلام", "id": "m1"})


def test_image_upload_is_402_when_the_plan_has_no_image_key():
    auth = _login()
    res = client.post("/api/app/tutor/uploads",
                      files={"file": ("a.png", b"not-a-real-png", "image/png")},
                      headers=auth)
    assert res.status_code == 402
    assert res.json()["error"]["code"] == "PLAN_REQUIRED"


def test_second_tutor_message_is_402_on_a_cap_of_one():
    auth = _login()
    sid = _session_id(auth)
    with patch("backend.app.services.tutor_service.TutorService.post_message",
               return_value=_MOCK_REPLY):
        first = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                            json={"text": "سلام"}, headers=auth)
        assert first.status_code == 200
        second = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                             json={"text": "باز هم"}, headers=auth)
    assert second.status_code == 402
    body = second.json()["error"]
    assert body["code"] == "QUOTA_EXCEEDED"
    assert body["details"]["scope"] == "daily"
    assert body["details"]["limit"] == 1
    assert body["details"]["resets_at"]


def test_the_402_arrives_before_the_stream_opens():
    """A spent quota must be a plain JSON 402, not an SSE error frame — the
    frontend reads the stream with a manual reader that never sees res.ok."""
    auth = _login()
    sid = _session_id(auth)
    with patch("backend.app.services.tutor_service.TutorService.post_message",
               return_value=_MOCK_REPLY):
        client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "سلام"}, headers=auth)
    res = client.post(f"/api/app/tutor/sessions/{sid}/messages/stream",
                      json={"text": "باز هم"}, headers=auth)
    assert res.status_code == 402
    assert "text/event-stream" not in res.headers.get("content-type", "")
    assert res.json()["error"]["code"] == "QUOTA_EXCEEDED"


def test_a_402_never_reports_itself_as_retryable_429():
    auth = _login()
    sid = _session_id(auth)
    with patch("backend.app.services.tutor_service.TutorService.post_message",
               return_value=_MOCK_REPLY):
        client.post(f"/api/app/tutor/sessions/{sid}/messages",
                    json={"text": "س"}, headers=auth)
        res = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                          json={"text": "س"}, headers=auth)
    assert res.status_code != 429


def test_a_failed_generation_does_not_burn_the_quota():
    """The unit is charged for work done. A provider blowing up is not work."""
    auth = _login()
    sid = _session_id(auth)
    with patch("backend.app.services.tutor_service.TutorService.post_message",
               side_effect=RuntimeError("provider exploded")):
        with pytest.raises(RuntimeError):
            client.post(f"/api/app/tutor/sessions/{sid}/messages",
                        json={"text": "سلام"}, headers=auth)
    with patch("backend.app.services.tutor_service.TutorService.post_message",
               return_value=_MOCK_REPLY):
        again = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                            json={"text": "سلام"}, headers=auth)
    assert again.status_code == 200


def test_streaming_message_reports_the_later_resetting_scope_when_both_are_spent():
    """`/messages/stream` has no `gate()` pre-check dependency ahead of it —
    `EntitlementService.consume()` is the ONLY enforcement on this route (and
    on `/api/roadmaps/generate/stream`, its sibling). `check()` deliberately
    reports whichever scope resets LATEST when both windows are spent (see
    its docstring): reporting daily and "back tomorrow" when the monthly
    window is what actually governs — weeks away — is a lie. A `consume()`
    that tests daily first and raises immediately would tell exactly that
    lie on this route, since there is no earlier `check()` call to catch it
    first."""
    from backend.app.repositories.auth_repository import AuthRepository
    from backend.app.services.auth_service import AuthService

    code = client.post("/api/auth/request-otp", json={"phone": "09123456789"}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": "09123456789", "code": code}).json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    sid = _session_id(auth)

    db = _Session()
    user_id = AuthService(AuthRepository(db)).resolve_token(token).id
    db.close()

    # Fixture plan: tutor.message daily=1, monthly=5. Spend the monthly cap
    # on four OTHER days this Jalali month, then spend today's one daily
    # unit (which is also the fifth monthly unit) — both windows are already
    # fully spent before the call under test below.
    db = _Session()
    repo = BillingRepository(db)
    today = windows.tehran_today()
    start, end = windows.jalali_month_bounds(today)
    other_days = []
    d = start
    while d <= end and len(other_days) < 4:
        if d != today:
            other_days.append(d)
        d += timedelta(days=1)
    assert len(other_days) == 4, "Jalali month too short for this test's fixture"
    for day in other_days:
        repo.bump(user_id, "tutor.message", day, 1)
    repo.bump(user_id, "tutor.message", today, 1)
    db.close()

    res = client.post(f"/api/app/tutor/sessions/{sid}/messages/stream",
                      json={"text": "باز هم"}, headers=auth)
    assert res.status_code == 402
    body = res.json()["error"]
    assert body["code"] == "QUOTA_EXCEEDED"
    assert body["details"]["scope"] == "monthly"
    assert body["details"]["resets_at"] == windows.next_monthly_reset().isoformat()


def test_reading_an_already_generated_lesson_is_free():
    """GET is exempt: re-reading content the learner already paid for must not
    charge again."""
    auth = _login()
    res = client.get("/api/roadmaps/does-not-exist/items/n1/lesson", headers=auth)
    assert res.status_code != 402


_ROADMAP_GENERATE_ROUTES = ["/api/roadmaps/generate", "/api/roadmaps/generate/stream",
                           "/api/roadmaps/generate/structure"]


@pytest.mark.parametrize("path", _ROADMAP_GENERATE_ROUTES)
def test_dropping_the_auth_header_does_not_bypass_the_roadmap_paywall(path):
    """Every one of these three routes takes an optional bearer token, so a
    naive gate that only checks-when-authenticated is a paywall anyone can
    skip by simply omitting the Authorization header — the most expensive
    endpoints in the product would then have no quota at all. This bypass
    class was already found once on this branch (on plain /generate); it is
    parametrized here because that fix was never proven to cover its two
    siblings. With ROADMAP_ALLOW_ANONYMOUS_GENERATION at its default (False),
    an anonymous caller must be rejected outright on all three, not silently
    let through unmetered."""
    assert settings.ROADMAP_ALLOW_ANONYMOUS_GENERATION is False
    res = client.post(path, json={"user_request": "بنزن را توضیح بده", "role": "student"})
    assert res.status_code == 401
    assert res.status_code != 200


@pytest.mark.parametrize("path", _ROADMAP_GENERATE_ROUTES)
def test_the_anonymous_escape_hatch_still_works_when_explicitly_enabled(path):
    """The flag exists for dev/legacy use, not as a hidden bypass: with it
    explicitly turned on, an anonymous caller is still let through (and stays
    unmetered, since there is no account to charge) on all three routes, not
    just plain /generate."""
    original = settings.ROADMAP_ALLOW_ANONYMOUS_GENERATION
    settings.ROADMAP_ALLOW_ANONYMOUS_GENERATION = True
    try:
        res = client.post(path, json={"user_request": "بنزن را توضیح بده", "role": "student"})
        assert res.status_code != 401
    finally:
        settings.ROADMAP_ALLOW_ANONYMOUS_GENERATION = original


# ---- charged before the work (audit 2026-10-27, A1) -----------------------
# A pre-check that saw room is what N concurrent requests all get: SQLite
# cannot race them, so each test below stands one in by turning `check` into
# a no-op, then proves the work never runs once the unit is gone.
def _stale_check():
    """`check` saw room — what every one of N concurrent requests sees."""
    return patch("backend.app.services.billing.entitlement_service."
                 "EntitlementService.check", return_value=None)


def test_a_message_whose_charge_is_refused_is_never_answered():
    auth = _login()
    sid = _session_id(auth)
    with patch("backend.app.services.tutor_service.TutorService.post_message",
               return_value=_MOCK_REPLY):
        assert client.post(f"/api/app/tutor/sessions/{sid}/messages",
                           json={"text": "سلام"}, headers=auth).status_code == 200
    with _stale_check(), patch(
            "backend.app.services.tutor_service.TutorService.post_message",
            return_value=_MOCK_REPLY) as answer:
        res = client.post(f"/api/app/tutor/sessions/{sid}/messages",
                          json={"text": "باز هم"}, headers=auth)
    assert res.status_code == 402
    answer.assert_not_called()


def test_a_roadmap_whose_charge_is_refused_is_never_planned(monkeypatch):
    import backend.app.api.routes.roadmaps as roadmaps_mod
    from unittest.mock import MagicMock
    auth = _login()
    db = _Session()
    user_id = db.execute(text("SELECT id FROM users LIMIT 1")).scalar_one()
    db.close()
    evidence, planner = MagicMock(), MagicMock()
    monkeypatch.setattr(roadmaps_mod, "_evidence_service", lambda _db: evidence)
    monkeypatch.setattr(roadmaps_mod.roadmap_planner_service, "generate", planner)
    db = _Session()
    from backend.app.services.billing.entitlement_service import EntitlementService
    EntitlementService(db).consume(user_id, "roadmap.generate")   # the one unit
    db.close()
    with _stale_check():
        res = client.post("/api/roadmaps/generate",
                          json={"user_request": "بنزن را توضیح بده", "role": "student"},
                          headers=auth)
    assert res.status_code == 402
    evidence.create.assert_not_called()
    planner.assert_not_called()


def test_a_refused_accept_leaves_the_suggestion_acceptable():
    """Charging after the status flip left a refused charge with the message
    stuck in "accepted", which can never be accepted again."""
    from backend.app.repositories.tutor_repository import TutorRepository
    import backend.app.models.tutor_attachment  # noqa: F401
    auth = _login()
    sid = _session_id(auth)
    db = _Session()
    mid = TutorRepository(db).add_message(
        session_id=sid, author="ai", text="جواب",
        roadmap_suggestion={"title": "t", "subject": "شیمی"},
        roadmap_suggestion_status="pending").id
    user_id = db.execute(text("SELECT id FROM users LIMIT 1")).scalar_one()
    from backend.app.services.billing.entitlement_service import EntitlementService
    EntitlementService(db).consume(user_id, "roadmap.generate")   # the one unit
    db.close()
    with _stale_check():
        res = client.post(f"/api/app/tutor/sessions/{sid}/messages/{mid}/accept-roadmap",
                          headers=auth)
    assert res.status_code == 402
    db = _Session()
    assert TutorRepository(db).get_message(mid).roadmap_suggestion_status == "pending"
    db.close()


def test_a_roadmap_stream_that_ends_in_an_error_gives_its_unit_back(monkeypatch):
    """No roadmap was saved, so nothing was delivered: the unit charged before
    the stream opened goes back on its `error` frame."""
    import backend.app.api.routes.roadmaps as roadmaps_mod

    def _failing_stream(req, db):
        yield roadmaps_mod._error_frame("PLANNER_FAILED")

    monkeypatch.setattr(roadmaps_mod, "_stream_roadmap", _failing_stream)
    auth = _login()
    body = {"user_request": "بنزن را توضیح بده", "role": "student"}
    for _ in range(2):            # a cap of one: the second would 402 unrefunded
        res = client.post("/api/roadmaps/generate/stream", json=body, headers=auth)
        assert res.status_code == 200
        assert "event: error" in res.text
