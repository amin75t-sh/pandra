# backend/tests/test_attachment_sweep.py
import io
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base
import backend.app.models.auth  # noqa: F401  users (FK target)
from backend.app.main import sweep_expired_uploads, sweep_orphan_uploads
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.services import attachment_store


@pytest.fixture(autouse=True)
def _tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ATTACHMENT_DIR", str(tmp_path))
    yield


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool, future=True)
    # No PRAGMA foreign_keys=ON here on purpose: production never sets it
    # either (see TutorRepository.delete_session), so this fixture must not
    # enforce something the real app doesn't.
    Base.metadata.create_all(bind=engine)
    db = Session(bind=engine, future=True)
    yield db
    db.close()


@pytest.fixture
def user_id(db_session) -> str:
    from backend.app.models.auth import User
    u = User(phone="09120000000")
    db_session.add(u)
    db_session.commit()
    return u.id


@pytest.fixture
def linked_message_id(db_session, user_id) -> str:
    s = TutorSession(user_id=user_id, subject="فیزیک")
    db_session.add(s)
    db_session.commit()
    m = TutorMessage(session_id=s.id, author="user", text="این چیه؟")
    db_session.add(m)
    db_session.commit()
    return m.id


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (0, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


def test_sweep_removes_old_unlinked_uploads_and_their_files(db_session, user_id):
    from backend.app.repositories.tutor_repository import TutorRepository
    repo = TutorRepository(db_session)
    meta = attachment_store.save_upload(user_id, _png())
    row = repo.add_attachment(user_id=user_id, meta=meta)
    row.created_at = datetime.now(timezone.utc) - timedelta(hours=48)
    db_session.commit()

    assert sweep_orphan_uploads(db_session) == 1
    assert repo.get_attachment(meta["id"]) is None
    with pytest.raises(FileNotFoundError):
        attachment_store.read_bytes(meta["id"])


def test_sweep_keeps_a_recent_upload(db_session, user_id):
    from backend.app.repositories.tutor_repository import TutorRepository
    repo = TutorRepository(db_session)
    meta = attachment_store.save_upload(user_id, _png())
    repo.add_attachment(user_id=user_id, meta=meta)
    assert sweep_orphan_uploads(db_session) == 0
    assert repo.get_attachment(meta["id"]) is not None


def test_retention_sweep_deletes_a_linked_image_after_30_days(
        db_session, user_id, linked_message_id):
    from backend.app.repositories.tutor_repository import TutorRepository
    repo = TutorRepository(db_session)
    meta = attachment_store.save_upload(user_id, _png())
    row = repo.add_attachment(user_id=user_id, meta=meta)
    repo.link_attachment(meta["id"], linked_message_id)
    row.created_at = datetime.now(timezone.utc) - timedelta(days=31)
    db_session.commit()

    assert sweep_expired_uploads(db_session) == 1
    with pytest.raises(FileNotFoundError):
        attachment_store.read_bytes(meta["id"])
    # The conversation survives its photo.
    assert repo.get_message(linked_message_id) is not None


def test_retention_sweep_keeps_an_image_inside_the_window(
        db_session, user_id, linked_message_id):
    from backend.app.repositories.tutor_repository import TutorRepository
    repo = TutorRepository(db_session)
    meta = attachment_store.save_upload(user_id, _png())
    row = repo.add_attachment(user_id=user_id, meta=meta)
    repo.link_attachment(meta["id"], linked_message_id)
    row.created_at = datetime.now(timezone.utc) - timedelta(days=29)
    db_session.commit()
    assert sweep_expired_uploads(db_session) == 0
    assert repo.get_attachment(meta["id"]) is not None


def test_a_sweep_raising_at_startup_does_not_block_the_app(monkeypatch):
    """`_sweep_uploads_at_startup` must be best-effort, the same as
    `_recover_generation_jobs`: skipping a sweep costs at most a few extra
    days of stale files, but failing to boot costs a total outage.

    This is the first test in the suite to actually fire `lifespan()` (no
    existing test uses TestClient as a context manager), so it runs against a
    throwaway `FastAPI(lifespan=main.lifespan)` probe app rather than the
    shared `backend.app.main.app` singleton: several other test files set
    `app.dependency_overrides[get_db]` on that singleton once at import time
    and rely on it surviving untouched for their whole module's run. Routing
    a real request through the shared app here (even to an unrelated route)
    was observed to perturb shared `app` state and flip an unrelated,
    otherwise always-passing test to failing two files later — the exact
    mechanism wasn't traced, but the shared-vs-probe app was confirmed as the
    variable via a minimal repro. `main.lifespan` only reads `app.state`, so
    a bare probe app exercises the exact same function without that risk.

    Both sweeps are patched — one raises, the other is a harmless stub — so
    nothing touches the real DB beyond `init_db()`'s additive, idempotent
    schema sync, and nothing touches a real directory (the autouse `_tmp`
    fixture above already points ATTACHMENT_DIR at `tmp_path`, and this patch
    means the real sweeps never run at all).
    """
    import backend.app.main as main
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    def _boom(db=None):
        raise RuntimeError("simulated sweep failure")

    monkeypatch.setattr(main, "sweep_orphan_uploads", _boom)
    monkeypatch.setattr(main, "sweep_expired_uploads", lambda db=None: 0)

    probe = FastAPI(lifespan=main.lifespan)
    with TestClient(probe):
        pass  # entering (and exiting) without raising is the point of the test

    # `rq_queue` is only set on the line right after the sweep guard, so its
    # presence proves lifespan ran to completion instead of dying on the raise.
    assert hasattr(probe.state, "rq_queue")
