import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.routes import roadmaps as roadmap_routes
from backend.app.database import Base, get_db
from backend.app.errors import APIError
from backend.app.main import app
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.schemas.roadmap_coverage import CoverageManifest, EvidenceGroup, SourceAnchor


_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


def _db_override():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


def _manifest():
    return CoverageManifest(
        subject="شیمی",
        requested_topic="بنزن",
        anchors=[SourceAnchor(
            chunk_id="benzene-source", content_hash="hash",
            text="بنزن یک هیدروکربن حلقوی است.", subject="شیمی",
            book_id="shimi_11", book="شیمی ۲", grade="11", chapter="1",
            section_title="بنزن", lexical_score=1.0, dense_score=0.8,
        )],
        evidence_groups=[EvidenceGroup(
            id="evg-benzene", canonical_topic="بنزن", book_id="shimi_11",
            book="شیمی ۲", grade="11", chapter="1",
            chunk_ids=["benzene-source"], coverage_score=1.0,
            coverage_status="supported",
        )],
    )


def _structure(kind="roadmap_structure"):
    node = {
        "id": "node-1", "order": 1, "header": "بنزن",
        "estimated_difficulty": "easy", "evidence_group_ids": ["evg-benzene"],
    }
    if kind == "learning_roadmap":
        node.update({
            "description": "تعریف بنزن", "learning_goal": "شناخت بنزن",
            "rag_task": {
                "action": "explain_step_by_step", "retrieval_query": "بنزن",
                "retrieval_queries": ["بنزن"], "filters": {"subject": "شیمی"},
                "instruction_for_click": "توضیح بده",
            },
        })
    return {
        "type": kind,
        "user_request": "بنزن را توضیح بده",
        "detected_subject": "شیمی",
        "detected_scope": {"topic": "بنزن"},
        "roadmap_title": "بنزن",
        "roadmap_summary": "",
        "level": "beginner",
        "nodes": [node],
    }


class _EvidenceAPIService:
    def __init__(self, db, calls):
        self.repository = RoadmapRepository(db)
        self.calls = calls

    def create(self, request, mode="structure"):
        self.calls.append((mode, request.selected_book, request.selected_grade))
        if "هوکل" in request.user_request:
            raise APIError(422, "TOPIC_NOT_COVERED_BY_TEXTBOOKS", "unsupported")
        kind = "roadmap_structure" if mode == "structure" else "learning_roadmap"
        return self.repository.create_evidence_roadmap(
            req=request, structure=_structure(kind), manifest=_manifest())

    def create_stream(self, request):
        self.calls.append(("stream", request.selected_book, request.selected_grade))
        roadmap = self.repository.create_evidence_roadmap(
            req=request, structure=_structure("learning_roadmap"), manifest=_manifest())
        yield {"event": "header", "roadmap_title": "بنزن"}
        yield {"event": "node", "order": 1, "node": _structure("learning_roadmap")["nodes"][0]}
        yield {"event": "done", "roadmap_id": roadmap.id, "total": 1,
               "final": _structure("learning_roadmap")}


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    app.dependency_overrides[get_db] = _db_override
    calls = []
    monkeypatch.setattr(roadmap_routes.settings, "ROADMAP_EVIDENCE_FIRST_ENABLED", True)
    # These tests call /generate, /generate/structure and /generate/stream with
    # no Authorization header on purpose (anonymous/dev/legacy flow). That path
    # is now a flag-gated escape hatch, off by default in production — flip it
    # on here (monkeypatch auto-restores after each test, same as the flag
    # above) so this file documents anonymous generation as an explicit dev
    # affordance rather than ambient default behavior.
    monkeypatch.setattr(roadmap_routes.settings, "ROADMAP_ALLOW_ANONYMOUS_GENERATION", True)
    monkeypatch.setattr(
        roadmap_routes, "_evidence_service",
        lambda db: _EvidenceAPIService(db, calls), raising=False)
    monkeypatch.setattr(
        roadmap_routes.roadmap_planner_service, "generate",
        lambda request: (_ for _ in ()).throw(AssertionError("legacy full planner bypass")))
    monkeypatch.setattr(
        roadmap_routes, "plan_roadmap_structure",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("legacy structure planner bypass")))
    monkeypatch.setattr(
        roadmap_routes, "plan_roadmap_stream",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("legacy stream planner bypass")))
    yield calls
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("endpoint", "expected_mode"),
    [("/api/roadmaps/generate", "full"),
     ("/api/roadmaps/generate/structure", "structure")],
)
def test_creation_endpoints_use_evidence_service_and_return_anchors(
    endpoint, expected_mode, _setup,
):
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post(endpoint, json={
        "user_request": "بنزن را توضیح بده", "role": "student"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["nodes"][0]["source_chunk_ids"] == ["benzene-source"]
    assert body["nodes"][0]["evidence_group_ids"] == ["evg-benzene"]
    assert _setup == [(expected_mode, None, None)]


def test_stream_uses_evidence_service_and_persists_anchored_roadmap(_setup):
    client = TestClient(app, raise_server_exceptions=False)

    with client.stream("POST", "/api/roadmaps/generate/stream", json={
        "user_request": "بنزن را توضیح بده", "role": "student"}) as response:
        body = "\n".join(response.iter_lines())

    assert response.status_code == 200
    done_data = None
    current_event = None
    for line in body.splitlines():
        if line.startswith("event: "):
            current_event = line[7:]
        elif current_event == "done" and line.startswith("data: "):
            done_data = json.loads(line[6:])
    assert done_data and done_data["roadmap_id"]
    roadmap = client.get(f"/api/roadmaps/{done_data['roadmap_id']}").json()
    assert roadmap["nodes"][0]["source_chunk_ids"] == ["benzene-source"]
    assert _setup == [("stream", None, None)]


def test_unsupported_topic_keeps_domain_error_contract(_setup):
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post("/api/roadmaps/generate/structure", json={
        "user_request": "قاعده هوکل را توضیح بده", "role": "student"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "TOPIC_NOT_COVERED_BY_TEXTBOOKS"
