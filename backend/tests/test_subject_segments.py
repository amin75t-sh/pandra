#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Task 04: manual subject switching, revision concurrency, and segment isolation."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.api.routes.auth import get_current_user
from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.errors import APIError
from backend.app.main import app
import backend.app.models.analytics  # noqa: F401
import backend.app.models.auth  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.marketing  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.tutor_attachment  # noqa: F401
import backend.app.models.tutor_turn  # noqa: F401
import backend.app.models.tutor_voice  # noqa: F401
from backend.app.models.auth import User
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services.tutor_memory.legacy import LegacyMemory
from backend.app.services.tutor_memory.mem0_store import Mem0Memory
from backend.app.services.tutor_service import TutorService


class _FakeMemStore:
    """In-memory stand-in for a mem0 collection keyed by run_id."""

    def __init__(self):
        self.items = []
        self._seq = 0

        class _Db:
            import threading
            _lock = threading.Lock()
            connection = type("C", (), {"execute": lambda *a, **k: None})()

        self.db = _Db()

    def add(self, messages, *, run_id, infer=False, metadata=None):
        for m in messages:
            self._seq += 1
            self.items.append({
                "id": f"m-{self._seq}",
                "run_id": run_id,
                "role": m.get("role", "user"),
                "memory": m.get("content", ""),
                "metadata": dict(metadata or {}),
            })

    def get_all(self, *, filters, top_k=10000):
        rid = filters.get("run_id")
        return {"results": [i for i in self.items if i["run_id"] == rid][:top_k]}

    def search(self, query, *, filters, top_k=5):
        rid = filters.get("run_id")
        hits = [i for i in self.items if i["run_id"] == rid]
        return {"results": hits[:top_k]}

    def delete(self, item_id):
        self.items = [i for i in self.items if i["id"] != item_id]


@pytest.fixture
def seg_env(tmp_path):
    db_path = tmp_path / "segments.sqlite3"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 15},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _):
        dbapi_conn.isolation_level = None
        c = dbapi_conn.cursor()
        c.execute("PRAGMA busy_timeout = 15000")
        c.close()

    @event.listens_for(engine, "begin")
    def _on_begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(engine)

    with Session() as db:
        user = User(
            id="u-seg",
            phone="+989120000401",
            display_name="سارا",
            grade="دهم",
            field="ریاضی و فیزیک",
        )
        db.add(user)
        db.commit()
        db.refresh(user)

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield Session, user, TestClient(app)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _mock_subjects(monkeypatch):
    import ai.config as CFG
    monkeypatch.setattr(CFG, "get_available_subjects", lambda: ["ریاضی", "فیزیک", "شیمی"])


def test_manual_switch_never_contaminates_context(seg_env, monkeypatch):
    from backend.app.services.tutor_scope import memory_scope_key, switch_subject

    Session, user, client = seg_env
    _mock_subjects(monkeypatch)

    with Session() as db:
        repo = TutorRepository(db)
        s = repo.create_session(user_id=user.id, subject="ریاضی", subject_en="math")
        # Legacy untagged messages (simulate pre-Task-04 rows with NULL revision/subject_at_send).
        u_msg = TutorMessage(
            id="old-u",
            session_id=s.id,
            author="user",
            text="معادله درجه دو چیست؟",
            created_at=datetime.now(timezone.utc),
        )
        a_msg = TutorMessage(
            id="old-a",
            session_id=s.id,
            author="ai",
            text="معادله درجه دو به صورت ax^2+bx+c=0 است.",
            grounding_status="grounded",
            evidence={"sources": [{"book": "ریاضی ۱", "page_start": 10, "content": "x"}]},
            quiz={"question": "q?", "options": ["الف", "ب"], "correct_index": 0},
            quiz_status="asked",
            created_at=datetime.now(timezone.utc),
        )
        db.add_all([u_msg, a_msg])
        db.commit()
        before = TutorService.session_out(s)

    # Seed Mem0 turns & facts for revision 0, and simulate a late background extract into rev 0.
    turns_store = _FakeMemStore()
    facts_store = _FakeMemStore()
    with Session() as db:
        repo = TutorRepository(db)
        mem = Mem0Memory(repo, turns=turns_store, facts=facts_store, run_async=lambda fn: fn())
        rev0_key = memory_scope_key(before.id, 0)
        mem.remember(rev0_key, "user", "معادله درجه دو چیست؟")
        mem.remember(rev0_key, "assistant", "معادله درجه دو به صورت ax^2+bx+c=0 است.")
        mem.extract(rev0_key, "معادله درجه دو چیست؟", "دلتا برابر b^2-4ac است.")

        # Switch manually to فیزیک.
        after = switch_subject(db, user, before.id, "فیزیک", expected_revision=0)

        # Late extraction from revision 0 arrives AFTER switch.
        mem.extract(rev0_key, "نکته دیررس ریاضی", "فرمول ریشه‌ها")

        rev1_key = memory_scope_key(after.id, after.subject_revision)
        recalled_old_notes = mem.recall(rev1_key, "معادله درجه دو", window=0)
        assert mem.recent(rev1_key, 8) == []

        # LegacyMemory also isolates recent history strictly to rev 1.
        legacy = LegacyMemory(repo)
        assert legacy.recent(before.id, 8) == []
        assert legacy.recent(rev1_key, 8) == []

        # Pending quiz from revision 0 must NOT leak into revision 1.
        svc = TutorService(repo, memory=mem)
        assert svc._pending_quiz(after.id) is None
        assert svc._pending_reading(after.id) is None
        assert svc._quiz_context(after.id) == ([], "")

        old = db.get(TutorMessage, "old-a")
        assert old.evidence["sources"][0]["book"] == "ریاضی ۱"
        assert old.subject_revision == 0

    # Stale expected_revision=0 returns 409 via API.
    stale = client.patch(
        f"/api/app/tutor/sessions/{before.id}/subject",
        json={"subject": "شیمی", "expected_revision": 0},
    )
    assert after.id == before.id and after.subject_revision == 1
    assert (old.subject_at_send, recalled_old_notes, stale.status_code) == ("ریاضی", [], 409)

    # Full history endpoint still returns old messages with original labels & evidence.
    msgs = client.get(f"/api/app/tutor/sessions/{before.id}/messages").json()["messages"]
    assert len(msgs) == 2
    assert msgs[1]["subject_at_send"] == "ریاضی"
    assert msgs[1]["subject_revision"] == 0
    assert msgs[1]["evidence"]["sources"][0]["book"] == "ریاضی ۱"


def test_switch_idempotent_locked_concurrent_and_validation(seg_env, monkeypatch):
    Session, user, client = seg_env
    _mock_subjects(monkeypatch)

    with Session() as db:
        repo = TutorRepository(db)
        s = repo.create_session(user_id=user.id, subject="ریاضی", subject_en="math")
        exam_s = repo.create_session(
            user_id=user.id,
            subject="ریاضی",
            subject_en="math",
            final_exam_attempt_id="att-1",
            final_exam_question_id="q-1",
        )
        sid, exam_sid = s.id, exam_s.id

    # Same subject selected twice -> idempotent no-op (revision stays 0).
    r_same = client.patch(
        f"/api/app/tutor/sessions/{sid}/subject",
        json={"subject": "ریاضی", "expected_revision": 0},
    )
    assert r_same.status_code == 200
    assert r_same.json()["subject_revision"] == 0

    # Invalid/unavailable subject -> 400.
    assert client.patch(
        f"/api/app/tutor/sessions/{sid}/subject",
        json={"subject": "نجوم", "expected_revision": 0},
    ).status_code == 400

    # Final-exam locked session -> 409.
    assert client.patch(
        f"/api/app/tutor/sessions/{exam_sid}/subject",
        json={"subject": "فیزیک", "expected_revision": 0},
    ).status_code == 409

    # Concurrent switches on expected_revision=0 -> one 200 (rev=1), one 409.
    def _race(subj):
        with TestClient(app) as c:
            return c.patch(
                f"/api/app/tutor/sessions/{sid}/subject",
                json={"subject": subj, "expected_revision": 0},
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_race, ["فیزیک", "شیمی"]))
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 409]
    winner = next(r for r in results if r.status_code == 200)
    assert winner.json()["subject_revision"] == 1

    # Unauthenticated request -> 401.
    app.dependency_overrides.pop(get_current_user, None)
    assert TestClient(app).patch(
        f"/api/app/tutor/sessions/{sid}/subject",
        json={"subject": "ریاضی", "expected_revision": 1},
    ).status_code == 401
