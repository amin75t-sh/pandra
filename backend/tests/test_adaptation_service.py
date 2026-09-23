#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic adaptation proposals: mastery-threshold rules, the pure
operation-application transform, and partial-apply revalidation. No LLM or
RAG calls anywhere in this module."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth               # noqa: F401
import backend.app.models.adaptive_learning   # noqa: F401
import backend.app.models.billing             # noqa: F401
from backend.app.models.auth import User
from backend.app.models.billing import Plan
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.schemas.adaptive_learning import CreateSessionRequest
from backend.app.services.adaptation_service import (
    AdaptationService, InvalidSelection, apply_operations)
from backend.app.services.mastery_service import MasteryState

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    # adaptation-proposals/generate is check-only gated (adaptive.generate)
    # as of Task 7 — a generous free plan keeps the API flow unmetered.
    db.add(Plan(id="free1", key="free", title_fa="رایگان", is_free=True,
               limits={"adaptive.generate": {"daily": 1000, "monthly": 10000}}))
    db.commit()
    db.close()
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
    u = User(phone="+989180000000")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def repo(db):
    return AdaptiveLearningRepository(db)


@pytest.fixture
def service(repo):
    return AdaptationService(repo)


def mastery(score, confidence, evidence_count=2):
    return MasteryState(score, confidence, evidence_count)


def _nodes(*specs):
    """specs: (node_key, node_type, skill_ids, prerequisites, minutes)"""
    return [{"node_key": key, "order": i + 1, "skill_ids": skills,
            "target_skill_id": skills[0], "prerequisite_skill_ids": skills[1:],
            "learning_objective": key, "node_type": ntype, "estimated_minutes": minutes,
            "prerequisites": prereqs, "mastery_target": 70, "source_chunk_ids": ["c1"]}
           for i, (key, ntype, skills, prereqs, minutes) in enumerate(specs)]


@pytest.fixture
def session_with_active_roadmap(repo, user):
    session = repo.create_session(user.id, CreateSessionRequest(
        book_id="math-12", chapter_id="c5", topic_id="derivative",
        goal="learn", time_budget_minutes=90))
    nodes = _nodes(
        ("algebra-review", "review", ["algebra-review-skill"], [], 10),
        ("derivative-rules", "learn", ["derivative-rules", "algebra"],
         ["algebra-review"], 20),
        ("practice", "practice", ["derivative"], ["derivative-rules"], 20),
        ("assessment", "assessment", ["derivative"], ["practice"], 15),
    )
    version = repo.create_roadmap_version(session.id, nodes, source="generated")
    repo.activate_roadmap(session.id, version.id, expected_version=0)
    return repo.get_owned_session(session.id, user.id)


# ---- build_proposal: mastery-threshold rules -------------------------------
def test_low_prerequisite_inserts_remediation_before_dependency(service, session_with_active_roadmap):
    proposal = service.build_proposal(session_with_active_roadmap,
                                      mastery={"algebra": mastery(35, .8)})
    add_ops = [op for op in proposal.operations if op["type"] == "add_node"]
    assert add_ops, proposal.operations
    assert add_ops[0]["before_node_id"] == "derivative-rules"


def test_prerequisite_between_40_and_50_still_gets_remediation(
        service, session_with_active_roadmap):
    """«پیش‌نیاز زیر ۵۰: افزودن مرحله جبرانی» — the adaptation rule in
    02-roadmap-mastery-and-adaptation.md draws its line at 50, which is NOT
    where the classification bands do (`weak` ends at 39). A student who
    passed the diagnostic and then failed the node's question lands in the
    40–49 gap, and must still get the remediation node, not just practice."""
    proposal = service.build_proposal(session_with_active_roadmap,
                                      mastery={"algebra": mastery(42, .8)})
    assert [op for op in proposal.operations if op["type"] == "add_node"], proposal.operations


def test_generated_shape_uses_prerequisite_for_remediation_and_fits_reserved_budget(
        service, repo, user):
    session = repo.create_session(user.id, CreateSessionRequest(
        book_id="math-12", chapter_id="c5", topic_id="derivative",
        goal="learn", time_budget_minutes=60))
    nodes = [
        {"node_key": "basic", "order": 1, "skill_ids": ["basic"],
         "target_skill_id": "basic", "prerequisite_skill_ids": [],
         "learning_objective": "basic", "node_type": "learn", "estimated_minutes": 15,
         "prerequisites": [], "mastery_target": 70, "source_chunk_ids": ["c1"]},
        {"node_key": "rules", "order": 2, "skill_ids": ["rules", "basic"],
         "target_skill_id": "rules", "prerequisite_skill_ids": ["basic"],
         "learning_objective": "rules", "node_type": "practice", "estimated_minutes": 15,
         "prerequisites": ["basic"], "mastery_target": 70, "source_chunk_ids": ["c1"]},
        {"node_key": "assessment", "order": 3, "skill_ids": ["assessment", "rules"],
         "target_skill_id": "assessment", "prerequisite_skill_ids": ["rules"],
         "learning_objective": "assessment", "node_type": "assessment",
         "estimated_minutes": 15, "prerequisites": ["rules"], "mastery_target": 70,
         "source_chunk_ids": ["c1"]},
    ]
    version = repo.create_roadmap_version(session.id, nodes, source="generated")
    repo.activate_roadmap(session.id, version.id, expected_version=0)
    session = repo.get_owned_session(session.id, user.id)

    proposal = service.build_proposal(session, mastery={"basic": mastery(30, .8)})

    add_ops = [op for op in proposal.operations if op["type"] == "add_node"]
    assert len(add_ops) == 1
    assert add_ops[0]["before_node_id"] == "rules"
    adapted = service.apply_proposal(session, proposal, [add_ops[0]["id"]], expected_version=1)
    assert adapted.total_minutes == 60


def test_learning_mastery_proposes_change_duration(service, session_with_active_roadmap):
    proposal = service.build_proposal(
        session_with_active_roadmap,
        mastery={"algebra": mastery(60, .8), "derivative": mastery(60, .8)})
    ops = [op for op in proposal.operations if op["type"] == "change_duration"]
    assert {op["node_id"] for op in ops} == {"derivative-rules", "practice"}
    assert sum(op["time_delta_minutes"] for op in ops) <= 25
    assert all(op["delta_minutes"] > 0 for op in ops)


def test_acceptable_mastery_produces_no_operation(service, session_with_active_roadmap):
    proposal = service.build_proposal(
        session_with_active_roadmap,
        mastery={"algebra": mastery(75, .8), "derivative": mastery(75, .8)})
    assert proposal.operations == []


def test_mastered_review_node_is_proposed_for_removal(service, session_with_active_roadmap):
    proposal = service.build_proposal(
        session_with_active_roadmap,
        mastery={"algebra-review-skill": mastery(90, .9), "algebra": mastery(75, .8),
                "derivative": mastery(75, .8)})
    remove_ops = [op for op in proposal.operations if op["type"] == "remove_node"]
    assert any(op["node_id"] == "algebra-review" for op in remove_ops)


# ---- apply_operations: pure transform --------------------------------------
def test_apply_operations_add_node_inserts_before_target():
    candidate = _nodes(("a", "learn", ["x"], [], 10), ("b", "practice", ["x"], ["a"], 10))
    op = {"type": "add_node", "before_node_id": "b",
         "node": {"node_key": "remedial", "order": 0, "skill_ids": ["x"],
                 "learning_objective": "y", "node_type": "practice",
                 "estimated_minutes": 15, "prerequisites": [], "mastery_target": 70,
                 "source_chunk_ids": ["c1"]}}
    result = apply_operations(candidate, [op])
    assert [n["node_key"] for n in result] == ["a", "remedial", "b"]
    assert [n["order"] for n in result] == [1, 2, 3]


def test_apply_operations_remove_node_drops_it():
    candidate = _nodes(("a", "learn", ["x"], [], 10), ("b", "practice", ["x"], [], 10))
    result = apply_operations(candidate, [{"type": "remove_node", "node_id": "a"}])
    assert [n["node_key"] for n in result] == ["b"]


def test_apply_operations_move_node_reorders():
    candidate = _nodes(("a", "learn", ["x"], [], 10), ("b", "practice", ["x"], [], 10),
                       ("c", "assessment", ["x"], [], 10))
    result = apply_operations(candidate, [{"type": "move_node", "node_id": "a", "new_order": 3}])
    assert [n["node_key"] for n in result] == ["b", "c", "a"]


def test_apply_operations_change_duration_adjusts_minutes_with_floor():
    candidate = _nodes(("a", "learn", ["x"], [], 10))
    result = apply_operations(candidate, [{"type": "change_duration", "node_id": "a",
                                          "delta_minutes": -100}])
    assert result[0]["estimated_minutes"] == 5  # floored, never negative/zero


# ---- apply_proposal: revalidation and version creation ----------------------
def test_partial_apply_revalidates_dependencies(service, repo, session_with_active_roadmap):
    session = session_with_active_roadmap
    proposal = repo.create_adaptation_proposal(
        session.id, session.current_roadmap_version_id,
        operations=[{"id": "remove-prerequisite", "type": "remove_node",
                    "node_id": "algebra-review", "reason": "x", "time_delta_minutes": 0}])
    # "derivative-rules" still lists "algebra-review" as a prerequisite, so
    # removing only that node leaves a dangling reference.
    with pytest.raises(InvalidSelection):
        service.apply_proposal(session, proposal, ["remove-prerequisite"], expected_version=1)


def test_empty_selection_rejects_proposal_without_changing_roadmap(service, repo,
                                                                    session_with_active_roadmap):
    session = session_with_active_roadmap
    original_version_id = session.current_roadmap_version_id
    proposal = repo.create_adaptation_proposal(
        session.id, original_version_id,
        operations=[{"id": "op1", "type": "change_duration", "node_id": "practice",
                    "delta_minutes": 10, "reason": "x", "time_delta_minutes": 10}])
    result = service.apply_proposal(session, proposal, [], expected_version=1)
    assert result is None
    refreshed = repo.get_owned_session(session.id, session.user_id)
    assert refreshed.current_roadmap_version_id == original_version_id
    reloaded_proposal = repo.get_owned_proposal(proposal.id, session.user_id)
    assert reloaded_proposal.status == "rejected"


def test_successful_partial_apply_creates_new_active_version(service, repo,
                                                              session_with_active_roadmap):
    session = session_with_active_roadmap
    original_version_id = session.current_roadmap_version_id
    proposal = repo.create_adaptation_proposal(
        session.id, original_version_id,
        operations=[
            {"id": "keep-this", "type": "change_duration", "node_id": "practice",
             "delta_minutes": 5, "reason": "x", "time_delta_minutes": 5},
            {"id": "skip-this", "type": "remove_node", "node_id": "assessment",
             "reason": "x", "time_delta_minutes": -15},
        ])
    activated = service.apply_proposal(session, proposal, ["keep-this"], expected_version=1)
    assert activated is not None
    assert activated.status == "active"
    assert activated.id != original_version_id
    nodes = {n.node_key: n for n in repo.get_nodes(activated.id)}
    assert nodes["practice"].estimated_minutes == 25         # applied
    assert "assessment" in nodes                              # not selected -> untouched
    reloaded_proposal = repo.get_owned_proposal(proposal.id, session.user_id)
    assert reloaded_proposal.status == "applied"


# ---- API flow ---------------------------------------------------------------
def _override_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)
_PHONE_SEQ = iter(range(9170000000, 9180000000))


def _auth():
    phone = f"0{next(_PHONE_SEQ)}"
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _api_reset(monkeypatch):
    app.dependency_overrides[get_db] = _override_db
    yield


def test_generate_current_and_apply_proposal_via_api(monkeypatch):
    headers = _auth()
    token = headers["Authorization"].split(" ", 1)[1]
    db = _TestSession()
    from backend.app.services.auth_service import AuthService
    from backend.app.repositories.auth_repository import AuthRepository
    user = AuthService(AuthRepository(db)).resolve_token(token)
    repo = AdaptiveLearningRepository(db)
    session = repo.create_session(user.id, CreateSessionRequest(
        book_id="math-12", chapter_id="c5", topic_id="derivative",
        goal="learn", time_budget_minutes=90))
    nodes = _nodes(("algebra-review", "review", ["algebra-review-skill"], [], 10),
        ("derivative-rules", "learn", ["derivative-rules", "algebra"],
         ["algebra-review"], 20),
                   ("practice", "practice", ["derivative"], ["derivative-rules"], 20),
                   ("assessment", "assessment", ["derivative"], ["practice"], 15))
    version = repo.create_roadmap_version(session.id, nodes, source="generated")
    repo.activate_roadmap(session.id, version.id, expected_version=0)
    repo.save_mastery_state(session.id, "algebra", MasteryState(35, 0.8, 2))
    session_id = session.id
    db.close()

    generated = client.post(f"/api/adaptive-sessions/{session_id}/adaptation-proposals/generate",
                            headers=headers)
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["status"] == "pending"
    op = next(o for o in body["operations"] if o["type"] == "add_node")

    current = client.get(f"/api/adaptive-sessions/{session_id}/adaptation-proposals/current",
                         headers=headers)
    assert current.status_code == 200
    assert current.json()["id"] == body["id"]

    applied = client.post(
        f"/api/adaptive-sessions/{session_id}/adaptation-proposals/{body['id']}/apply",
        headers=headers, json={"operation_ids": [op["id"]], "expected_version": 1})
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "active"

    after = client.get(f"/api/adaptive-sessions/{session_id}/adaptation-proposals/current",
                       headers=headers)
    assert after.status_code == 404  # resolved, no longer "current"
