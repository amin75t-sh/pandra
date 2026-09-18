# backend/tests/test_tutor_attachment_model.py
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401  users (FK target)
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.models.tutor_attachment import TutorAttachment
from backend.app.repositories.tutor_repository import TutorRepository


def _db() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool, future=True)
    # No PRAGMA foreign_keys=ON here on purpose: production never sets it
    # either (see TutorRepository.delete_session), so this fixture must not
    # enforce something the real app doesn't. The cascade under test is the
    # ORM relationship's delete-orphan, exercised via the real repository call
    # below — not the FK's ondelete="CASCADE", which is inert in this app.
    Base.metadata.create_all(bind=engine)
    return Session(bind=engine, future=True)


def _user(db) -> str:
    from backend.app.models.auth import User
    u = User(phone="09120000000")
    db.add(u)
    db.commit()
    return u.id


def test_attachment_round_trips():
    db = _db()
    uid = _user(db)
    a = TutorAttachment(user_id=uid, mime="image/jpeg", bytes=1234,
                        width=1600, height=900, sha256="a" * 64)
    db.add(a)
    db.commit()
    got = db.get(TutorAttachment, a.id)
    assert got.message_id is None, "an upload is unlinked until a message uses it"
    assert got.width == 1600
    assert isinstance(got.created_at, datetime)


def test_message_carries_a_reading_and_status():
    db = _db()
    uid = _user(db)
    s = TutorSession(user_id=uid, subject="فیزیک")
    db.add(s)
    db.commit()
    m = TutorMessage(session_id=s.id, author="ai", text="",
                     image_reading={"kind": "chart", "verbatim": ["10"]},
                     image_reading_status="pending")
    db.add(m)
    db.commit()
    got = db.get(TutorMessage, m.id)
    assert got.image_reading["kind"] == "chart"
    assert got.image_reading_status == "pending"


def test_deleting_a_session_cascades_to_its_attachments():
    db = _db()
    uid = _user(db)
    s = TutorSession(user_id=uid, subject="فیزیک")
    db.add(s)
    db.commit()
    m = TutorMessage(session_id=s.id, author="user", text="این چیه؟")
    db.add(m)
    db.commit()
    a = TutorAttachment(user_id=uid, message_id=m.id, mime="image/jpeg",
                        bytes=10, width=10, height=10, sha256="b" * 64)
    db.add(a)
    db.commit()
    aid = a.id
    TutorRepository(db).delete_session(s)
    assert db.get(TutorAttachment, aid) is None
