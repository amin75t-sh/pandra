#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Persistence and state-constraint tests for the AdaptiveLearning module's
models and repository. No FastAPI client needed here — this is pure
SQLAlchemy + repository logic."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth               # noqa: F401
import backend.app.models.adaptive_learning   # noqa: F401
from backend.app.models.auth import User
from backend.app.repositories.adaptive_learning_repository import (
    AdaptiveLearningRepository, VersionConflict)
from backend.app.schemas.adaptive_learning import CreateSessionRequest

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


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
    u = User(phone="+989120000000")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _session_request(**overrides):
    payload = dict(book_id="math-12", chapter_id="c5", topic_id="derivative",
                   goal="learn", time_budget_minutes=60, declared_level="weak")
    payload.update(overrides)
    return CreateSessionRequest(**payload)


def test_session_defaults_to_draft(db, user):
    repo = AdaptiveLearningRepository(db)
    session = repo.create_session(user.id, _session_request())
    assert session.status == "draft"
    assert session.current_roadmap_version_id is None
    assert session.roadmap_version == 0


def test_get_owned_session_scoped_to_user(db, user):
    repo = AdaptiveLearningRepository(db)
    session = repo.create_session(user.id, _session_request())
    assert repo.get_owned_session(session.id, user.id) is not None
    assert repo.get_owned_session(session.id, "someone-else") is None


def _node(key, minutes=15, node_type="learn", prerequisites=None):
    return {"node_key": key, "order": 1, "skill_ids": [key], "learning_objective": "x",
            "node_type": node_type, "estimated_minutes": minutes,
            "prerequisites": prerequisites or [], "mastery_target": 70,
            "source_chunk_ids": ["c1"]}


def test_roadmap_versions_are_monotonic(db, user):
    repo = AdaptiveLearningRepository(db)
    session = repo.create_session(user.id, _session_request())
    first = repo.create_roadmap_version(session.id, nodes=[_node("n1")], source="generated")
    second = repo.create_roadmap_version(session.id, nodes=[_node("n1")], source="adapted")
    assert (first.version, second.version) == (1, 2)


def test_create_roadmap_version_persists_nodes_and_total_minutes(db, user):
    repo = AdaptiveLearningRepository(db)
    session = repo.create_session(user.id, _session_request())
    version = repo.create_roadmap_version(
        session.id, nodes=[_node("n1", 20), _node("n2", 25)], source="generated")
    assert version.total_minutes == 45
    nodes = repo.get_nodes(version.id)
    assert [n.node_key for n in nodes] == ["n1", "n2"]


def test_activate_roadmap_updates_session_pointer(db, user):
    repo = AdaptiveLearningRepository(db)
    session = repo.create_session(user.id, _session_request())
    version = repo.create_roadmap_version(session.id, nodes=[_node("n1")], source="generated")
    activated = repo.activate_roadmap(session.id, version.id, expected_version=0)
    assert activated.status == "active"
    refreshed = repo.get_owned_session(session.id, user.id)
    assert refreshed.current_roadmap_version_id == version.id
    assert refreshed.roadmap_version == 1
    assert refreshed.status == "active"


def test_activate_roadmap_rejects_stale_expected_version(db, user):
    repo = AdaptiveLearningRepository(db)
    session = repo.create_session(user.id, _session_request())
    version = repo.create_roadmap_version(session.id, nodes=[_node("n1")], source="generated")
    with pytest.raises(VersionConflict):
        repo.activate_roadmap(session.id, version.id, expected_version=5)


def test_activate_roadmap_archives_previous_active_version(db, user):
    repo = AdaptiveLearningRepository(db)
    session = repo.create_session(user.id, _session_request())
    v1 = repo.create_roadmap_version(session.id, nodes=[_node("n1")], source="generated")
    repo.activate_roadmap(session.id, v1.id, expected_version=0)
    v2 = repo.create_roadmap_version(session.id, nodes=[_node("n1")], source="adapted")
    repo.activate_roadmap(session.id, v2.id, expected_version=1)
    v1_reloaded = repo.get_owned_roadmap_version(v1.id, user.id)
    v2_reloaded = repo.get_owned_roadmap_version(v2.id, user.id)
    assert v1_reloaded.status == "archived"
    assert v2_reloaded.status == "active"
