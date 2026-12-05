#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The delayed "it's ready" push: one timer per notification, skipped when the
learner got there first, sent to every live install bound to them."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth          # noqa: F401 — Device FK -> users
import backend.app.models.notification  # noqa: F401
import backend.app.models.push          # noqa: F401
from backend.app.models.auth import User
from backend.app.models.notification import Notification
from backend.app.models.push import Device
from backend.app.services import notification_dispatch as dispatch
from backend.app.services.push import push_service as push_mod
from backend.app.services.push.fcm import PushNotConfigured, SendResult
from backend.app.workers import notification_jobs as jobs

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture
def db():
    session = _TestSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db):
    u = User(phone="+989190000001")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def client():
    """A logged-in TestClient sharing this module's DB engine."""
    app.dependency_overrides[get_db] = lambda: _TestSession()
    c = TestClient(app)
    phone = "09120000001"
    code = c.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = c.post("/api/auth/verify-otp",
                   json={"phone": phone, "code": code}).json()["token"]
    c.auth_headers = {"Authorization": f"Bearer {token}"}
    try:
        yield c
    finally:
        app.dependency_overrides.clear()


def _device(db, user, token="fcm-1", install="install-1"):
    d = Device(install_id=install, secret="ab" * 32, fcm_token=token,
               platform="android", user_id=user.id)
    db.add(d)
    db.commit()
    return d


class _FakeQueue:
    def __init__(self):
        self.calls = []

    def enqueue_in(self, delta, func, *args, **kwargs):
        self.calls.append((delta, func, args, kwargs))


class _RecordingSender:
    def __init__(self, *, ok=True, unregistered=False):
        self.sent = []
        self.ok = ok
        self.unregistered = unregistered

    def send(self, *, token=None, topic=None, title, body, path=None):
        self.sent.append({"token": token, "title": title, "body": body, "path": path})
        return SendResult(ok=self.ok, unregistered=self.unregistered)


# ---- arming the timer -------------------------------------------------------
def test_notify_ready_writes_the_row_and_arms_one_timer(db, user):
    queue = _FakeQueue()

    note = dispatch.notify_ready(
        db, queue, user_id=user.id, kind="lesson_ready",
        title="درس «مشتق» آماده شد.",
        payload={"roadmap_id": "rm-1", "node_id": "n-1"})

    assert note.read is False and note.pushed_at is None
    assert note.type == "lesson_ready"
    (delay, func, args, kwargs), = queue.calls
    assert delay == timedelta(minutes=settings.NOTIFICATION_PUSH_DELAY_MINUTES)
    assert func == dispatch.WORKER_PATH
    assert args == (note.id,)
    assert kwargs["job_timeout"] == 60


def test_a_zero_delay_disables_the_push_but_keeps_the_in_app_row(db, user, monkeypatch):
    monkeypatch.setattr(settings, "NOTIFICATION_PUSH_DELAY_MINUTES", 0)
    queue = _FakeQueue()

    note = dispatch.notify_ready(db, queue, user_id=user.id, kind="roadmap_ready",
                                 title="درسنامه‌ات آماده شد.")

    assert db.get(Notification, note.id) is not None
    assert queue.calls == []


def test_a_broker_outage_never_fails_the_generation(db, user):
    class _Down:
        def enqueue_in(self, *a, **k):
            raise ConnectionError("redis down")

    note = dispatch.notify_ready(db, _Down(), user_id=user.id, kind="lesson_ready",
                                 title="درس آماده شد.")
    assert db.get(Notification, note.id) is not None


# ---- the worker -------------------------------------------------------------
def _deliver(db, note, monkeypatch):
    monkeypatch.setattr(jobs, "SessionLocal", _TestSession)
    jobs.deliver_if_unread(note.id)
    db.expire_all()
    return db.get(Notification, note.id)


def test_an_unopened_notification_pushes_to_every_bound_device(db, user, monkeypatch):
    assert _device(db, user, "fcm-1", "i-1") and _device(db, user, "fcm-2", "i-2")
    note = Notification(user_id=user.id, type="lesson_ready",
                        title="درس «مشتق» آماده شد.",
                        payload={"roadmap_id": "rm-1", "node_id": "n-1"})
    db.add(note)
    db.commit()

    sender = _RecordingSender()
    monkeypatch.setattr(push_mod, "default_sender", lambda: sender)
    fresh = _deliver(db, note, monkeypatch)

    assert fresh.pushed_at is not None
    assert {s["token"] for s in sender.sent} == {"fcm-1", "fcm-2"}
    assert sender.sent[0]["title"] == jobs._PUSH_TITLE
    assert sender.sent[0]["body"] == "درس «مشتق» آماده شد."
    assert sender.sent[0]["path"] == "/app/roadmap/rm-1/lesson/n-1"


def test_a_notification_the_learner_already_read_is_not_pushed(db, user, monkeypatch):
    _device(db, user)
    note = Notification(user_id=user.id, type="lesson_ready", title="آماده شد", read=True,
                        payload={"roadmap_id": "rm-1", "node_id": "n-1"})
    db.add(note)
    db.commit()

    sender = _RecordingSender()
    monkeypatch.setattr(push_mod, "default_sender", lambda: sender)
    fresh = _deliver(db, note, monkeypatch)

    assert sender.sent == []
    assert fresh.pushed_at is None


def test_a_redelivered_timer_does_not_push_twice(db, user, monkeypatch):
    _device(db, user)
    note = Notification(user_id=user.id, type="lesson_ready", title="آماده شد",
                        payload={"roadmap_id": "rm-1", "node_id": "n-1"})
    db.add(note)
    db.commit()

    sender = _RecordingSender()
    monkeypatch.setattr(push_mod, "default_sender", lambda: sender)
    _deliver(db, note, monkeypatch)
    _deliver(db, note, monkeypatch)

    assert len(sender.sent) == 1


def test_a_dead_token_is_cleared(db, user, monkeypatch):
    device = _device(db, user)
    note = Notification(user_id=user.id, type="roadmap_ready", title="آماده شد",
                        payload={"roadmap_id": "rm-1"})
    db.add(note)
    db.commit()

    monkeypatch.setattr(push_mod, "default_sender",
                        lambda: _RecordingSender(ok=False, unregistered=True))
    _deliver(db, note, monkeypatch)

    db.expire_all()
    assert db.get(Device, device.id).fcm_token is None


def test_unconfigured_fcm_does_nothing_and_marks_the_attempt(db, user, monkeypatch):
    _device(db, user)
    note = Notification(user_id=user.id, type="roadmap_ready", title="آماده شد",
                        payload={"roadmap_id": "rm-1"})
    db.add(note)
    db.commit()

    def _raise():
        raise PushNotConfigured("no service account")
    monkeypatch.setattr(push_mod, "default_sender", _raise)
    fresh = _deliver(db, note, monkeypatch)

    # No push went out, but the one-shot timer is spent; the row must not be
    # retried forever if the job is redelivered.
    assert fresh.pushed_at is not None


# ---- the "seen" signal ------------------------------------------------------
def test_mark_opened_only_touches_the_matching_kind_and_target(db, user):
    def note(kind, roadmap_id, node_id=None):
        n = Notification(user_id=user.id, type=kind, title="x",
                         payload={"roadmap_id": roadmap_id, "node_id": node_id})
        db.add(n)
        return n

    target = note("lesson_ready", "rm-1", "n-1")
    other_node = note("lesson_ready", "rm-1", "n-2")
    other_roadmap = note("lesson_ready", "rm-2", "n-1")
    roadmap_ready = note("roadmap_ready", "rm-1")
    db.commit()

    changed = dispatch.mark_opened(db, user.id, kind="lesson_ready",
                                   roadmap_id="rm-1", node_id="n-1")

    assert changed == 1
    db.refresh(target)
    assert target.read is True
    for untouched in (other_node, other_roadmap, roadmap_ready):
        db.refresh(untouched)
        assert untouched.read is False


def test_the_seen_endpoint_marks_the_callers_own_row(client, db):
    user = db.query(User).filter_by(phone="+989120000001").one()
    note = Notification(user_id=user.id, type="lesson_ready", title="x",
                        payload={"roadmap_id": "rm-1", "node_id": "n-1"})
    db.add(note)
    db.commit()

    res = client.post("/api/app/notifications/seen", headers=client.auth_headers,
                      json={"roadmap_id": "rm-1", "node_id": "n-1"})

    assert res.status_code == 200 and res.json() == {"read": 1}
    db.expire_all()
    assert db.get(Notification, note.id).read is True


def test_the_seen_endpoint_needs_a_session(client):
    res = client.post("/api/app/notifications/seen", json={"roadmap_id": "rm-1"})
    assert res.status_code == 401


def test_mark_opened_cannot_touch_another_learners_rows(db, user):
    other = User(phone="+989190000002")
    db.add(other)
    db.commit()
    theirs = Notification(user_id=other.id, type="lesson_ready", title="x",
                          payload={"roadmap_id": "rm-1", "node_id": "n-1"})
    db.add(theirs)
    db.commit()

    assert dispatch.mark_opened(db, user.id, kind="lesson_ready",
                                roadmap_id="rm-1", node_id="n-1") == 0
    db.refresh(theirs)
    assert theirs.read is False
