#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Delivery: the worker writes the inbox row, pushes best-effort, and refuses a
learner who came back between planning and delivery."""
import itertools
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth      # noqa: F401
import backend.app.models.notification  # noqa: F401
import backend.app.models.push      # noqa: F401
import backend.app.models.billing   # noqa: F401
import backend.app.models.marketing  # noqa: F401
import backend.app.models.final_exam  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.marketing import MarketingFlow, MarketingSend, MarketingStep
from backend.app.models.notification import Notification
from backend.app.models.push import Device
from backend.app.models.final_exam import FinalExamAttempt
from backend.app.models.billing import Subscription
from backend.app.models.tutor import TutorSession
from backend.app.services.push import push_service
from backend.app.workers import winback_jobs

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)

NOW = datetime(2026, 12, 5, 12, 0)
_phones = itertools.count(1)


class _Sender:
    def __init__(self, pushed):
        self.pushed = pushed

    def send(self, *, token, title, body, path=None):
        self.pushed.append({"token": token, "title": title, "body": body, "path": path})

        class Result:
            ok = True
            error = None
            unregistered = False
        return Result()


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    yield


@pytest.fixture
def db(monkeypatch):
    session = _TestSession()
    monkeypatch.setattr(winback_jobs, "SessionLocal", _TestSession)
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db):
    u = User(phone=f"+9891902{next(_phones):05d}")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def queued_send(db, user):
    flow = MarketingFlow(key="lapsed", title_fa="ساکت", mode="live")
    db.add(flow)
    db.flush()
    step = MarketingStep(flow_id=flow.id, step_index=1, delay_days=7,
                         push_title="پوش", push_body="متن پوش",
                         inbox_title="عنوان", inbox_body="متن کامل",
                         path="/app/home")
    db.add(step)
    db.flush()
    send = MarketingSend(user_id=user.id, flow_id=flow.id, step_id=step.id,
                         step_index=1, status="queued", created_at=NOW,
                         scheduled_for=NOW)
    db.add(send)
    db.add(Device(install_id=f"i{next(_phones)}", secret="ab" * 32,
                  fcm_token="token", platform="android", user_id=user.id))
    db.commit()
    db.refresh(send)
    return send


@pytest.fixture
def pushed(monkeypatch):
    calls = []
    monkeypatch.setattr(push_service, "default_sender",
                        lambda: _Sender(calls))
    return calls


def _step(db, send):
    return db.get(MarketingStep, send.step_id)


def test_delivery_writes_inbox_and_pushes(db, queued_send, pushed):
    winback_jobs.deliver_send(queued_send.id)
    db.expire_all()
    send = db.get(MarketingSend, queued_send.id)
    note = db.get(Notification, send.notification_id)
    assert send.status == "sent" and send.sent_at is not None
    assert note.type == "winback"
    assert note.payload["body"] == "متن کامل"
    assert note.payload["path"] == "/app/home"
    assert note.payload["send_id"] == send.id
    assert pushed[0]["title"] == "پوش"
    assert pushed[0]["path"] == f"/app/home?wb={send.id}"


def test_delivery_skips_when_user_returned_since_tick(db, queued_send, pushed):
    user = db.get(User, queued_send.user_id)
    user.last_learning_at = queued_send.created_at + timedelta(minutes=5)
    db.commit()
    winback_jobs.deliver_send(queued_send.id)
    db.expire_all()
    assert db.get(MarketingSend, queued_send.id).status == "skipped"
    assert db.query(Notification).count() == 0
    assert pushed == []


def test_delivery_skips_when_flow_was_turned_off(db, queued_send, pushed):
    flow = db.get(MarketingFlow, queued_send.flow_id)
    flow.mode = "off"
    db.commit()
    winback_jobs.deliver_send(queued_send.id)
    db.expire_all()
    assert db.get(MarketingSend, queued_send.id).status == "skipped"
    assert pushed == []


def test_delivery_is_a_noop_for_an_already_sent_row(db, queued_send, pushed):
    send = db.get(MarketingSend, queued_send.id)
    send.status = "sent"
    db.commit()
    winback_jobs.deliver_send(queued_send.id)
    assert db.query(Notification).count() == 0
    assert pushed == []


def test_delivery_skips_when_a_tutor_session_started_after_planning(db, queued_send, pushed):
    db.add(TutorSession(user_id=queued_send.user_id, subject="ریاضی",
                        created_at=queued_send.created_at + timedelta(minutes=5)))
    db.commit()
    winback_jobs.deliver_send(queued_send.id)
    db.expire_all()
    assert db.get(MarketingSend, queued_send.id).status == "skipped"
    assert pushed == []


def test_delivery_skips_when_an_exam_started_after_planning(db, queued_send, pushed):
    db.add(FinalExamAttempt(user_id=queued_send.user_id, mode="chapter",
                            started_at=queued_send.created_at + timedelta(minutes=5)))
    db.commit()
    winback_jobs.deliver_send(queued_send.id)
    db.expire_all()
    assert db.get(MarketingSend, queued_send.id).status == "skipped"
    assert pushed == []


def test_delivery_skips_when_a_subscription_became_active(db, queued_send, pushed):
    db.add(Subscription(user_id=queued_send.user_id, plan_id="pro",
                        plan_key_snapshot="pro",
                        ends_at=datetime(2027, 1, 5, 12, 0)))
    db.commit()
    winback_jobs.deliver_send(queued_send.id)
    db.expire_all()
    assert db.get(MarketingSend, queued_send.id).status == "skipped"
    assert pushed == []


def test_delivery_is_a_noop_when_another_worker_already_claimed_the_row(db, queued_send, pushed):
    row = db.get(MarketingSend, queued_send.id)
    row.status = "sending"
    db.commit()
    winback_jobs.deliver_send(queued_send.id)
    db.expire_all()
    assert db.get(MarketingSend, queued_send.id).status == "sending"
    assert db.query(Notification).count() == 0
    assert pushed == []


def test_failure_path_rolls_back_and_marks_the_row_failed(db, queued_send, monkeypatch):
    wrappers = []

    class RecordingSession:
        def __init__(self, inner):
            self.inner = inner
            self.rolled_back = False

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def rollback(self):
            self.rolled_back = True
            self.inner.rollback()

        def close(self):
            pass

    def factory():
        wrapper = RecordingSession(_TestSession())
        wrappers.append(wrapper)
        return wrapper

    monkeypatch.setattr(winback_jobs, "SessionLocal", factory)
    monkeypatch.setattr(winback_jobs, "_opted_out",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        winback_jobs.deliver_send(queued_send.id)
    assert wrappers and wrappers[0].rolled_back is True
    db.expire_all()
    row = db.get(MarketingSend, queued_send.id)
    assert row.status == "failed" and "boom" in (row.error or "")


def test_the_rq_entrypoint_imports_its_models_standalone(tmp_path):
    """The RQ worker imports only this module, never the FastAPI app, so the
    module itself must pull in every mapper its queries touch."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{tmp_path / 'worker.db'}"}
    code = (
        "from backend.app.workers import winback_jobs\n"
        "from backend.app.database import Base, engine, SessionLocal\n"
        "Base.metadata.create_all(engine)\n"
        "from backend.app.models.tutor import TutorSession\n"
        "SessionLocal().query(TutorSession).first()\n"
        "print('ok')\n"
    )
    run = subprocess.run([sys.executable, "-c", code], cwd=root, env=env,
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "ok"
