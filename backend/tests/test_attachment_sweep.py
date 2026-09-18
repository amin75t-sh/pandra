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
