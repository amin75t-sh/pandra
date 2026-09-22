from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.routes import roadmaps as roadmap_routes
from backend.app.database import Base, get_db
from backend.app.errors import APIError
from backend.app.main import app
from backend.app.models.roadmaps import Roadmap, RoadmapNode, RoadmapReplacement
import backend.app.models.billing  # noqa: F401  register plans/subscriptions
from backend.app.models.billing import Plan
from backend.app.services.billing.features import FEATURE_KEYS
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.schemas.roadmap_coverage import CoverageManifest, EvidenceGroup, SourceAnchor
from backend.app.schemas.roadmaps import GenerateRoadmapRequest


_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


def _db_override():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


def _login(client, phone):
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    body = client.post(
        "/api/auth/verify-otp", json={"phone": phone, "code": code}).json()
    return body["user"]["id"], {"Authorization": f"Bearer {body['token']}"}


def _legacy(user_id):
    request = GenerateRoadmapRequest(
        user_request="بنزن را توضیح بده", metadata={"subject": "شیمی"})
    request.user_id = user_id
    structure = {
        "type": "roadmap_structure", "roadmap_title": "بنزن قدیمی",
        "roadmap_summary": "", "level": "beginner", "detected_subject": "شیمی",
        "detected_scope": {"topic": "بنزن"},
        "nodes": [{"id": "old-node", "order": 1, "header": "مرحله قدیمی",
                   "estimated_difficulty": "easy", "filters": {"subject": "شیمی"}}],
    }
    with _Session() as db:
        return RoadmapRepository(db).create_roadmap_from_structure(
            req=request, structure=structure).id


def _manifest():
    return CoverageManifest(
        subject="شیمی", requested_topic="بنزن",
        anchors=[SourceAnchor(
            chunk_id="benzene", content_hash="hash", text="تعریف بنزن",
            subject="شیمی", book_id="shimi_11", book="شیمی ۲",
            section_title="بنزن", lexical_score=1.0,
        )],
        evidence_groups=[EvidenceGroup(
            id="evg", canonical_topic="بنزن", book_id="shimi_11", book="شیمی ۲",
            chunk_ids=["benzene"], coverage_score=1.0, coverage_status="supported",
        )],
    )


class _RebuildService:
    def __init__(self, db):
        self.repository = RoadmapRepository(db)

    def create(self, request, mode="structure", replacement=None):
        structure = {
            "type": "roadmap_structure", "roadmap_title": "بنزن مستند",
            "roadmap_summary": "", "level": "beginner", "detected_subject": "شیمی",
            "detected_scope": {"topic": "بنزن"},
            "nodes": [{"id": "new-node", "order": 1, "header": "بنزن",
                       "evidence_group_ids": ["evg"]}],
        }
        return self.repository.create_evidence_roadmap(
            req=request, structure=structure, manifest=_manifest(), replacement=replacement)


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    app.dependency_overrides[get_db] = _db_override
    # A generous free plan: this module tests rebuild ownership/state
    # transitions, not billing caps, so the gated rebuild route needs a plan
    # that never locks.
    db = _Session()
    db.add(Plan(key="free", title_fa="رایگان", is_free=True,
               limits={k: {"daily": 9999, "monthly": 99999} for k in FEATURE_KEYS}))
    db.commit()
    db.close()
    monkeypatch.setattr(roadmap_routes.settings, "ROADMAP_EVIDENCE_FIRST_ENABLED", True)
    monkeypatch.setattr(roadmap_routes, "_evidence_service", lambda db: _RebuildService(db))
    yield
    app.dependency_overrides.clear()


def test_rebuild_preserves_legacy_and_returns_same_completed_replacement():
    client = TestClient(app, raise_server_exceptions=False)
    user_id, headers = _login(client, "09121111111")
    legacy_id = _legacy(user_id)

    before = client.get(f"/api/roadmaps/{legacy_id}", headers=headers).json()
    assert before["needs_rebuild"] is True
    assert before["replacement_roadmap_id"] is None

    first = client.post(f"/api/roadmaps/{legacy_id}/rebuild", headers=headers)

    assert first.status_code == 200, first.text
    replacement_id = first.json()["replacement_roadmap_id"]
    assert replacement_id != legacy_id
    second = client.post(f"/api/roadmaps/{legacy_id}/rebuild", headers=headers)
    assert second.status_code == 200
    assert second.json()["replacement_roadmap_id"] == replacement_id

    old = client.get(f"/api/roadmaps/{legacy_id}", headers=headers).json()
    new = client.get(f"/api/roadmaps/{replacement_id}", headers=headers).json()
    assert old["nodes"][0]["header"] == "مرحله قدیمی"
    assert old["replacement_roadmap_id"] == replacement_id
    assert new["needs_rebuild"] is False
    assert new["nodes"][0]["source_chunk_ids"] == ["benzene"]
    with _Session() as db:
        assert db.scalar(select(func.count()).select_from(Roadmap)) == 2
        assert db.scalar(select(func.count()).select_from(RoadmapNode)) == 2


def test_pending_rebuild_returns_conflict_without_creating_roadmap():
    client = TestClient(app, raise_server_exceptions=False)
    user_id, headers = _login(client, "09122222222")
    legacy_id = _legacy(user_id)
    with _Session() as db:
        db.add(RoadmapReplacement(legacy_roadmap_id=legacy_id, status="pending"))
        db.commit()

    response = client.post(f"/api/roadmaps/{legacy_id}/rebuild", headers=headers)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ROADMAP_REBUILD_IN_PROGRESS"
    with _Session() as db:
        assert db.scalar(select(func.count()).select_from(Roadmap)) == 1


def test_only_first_repository_claim_acquires_pending_rebuild():
    client = TestClient(app, raise_server_exceptions=False)
    user_id, _ = _login(client, "09126666666")
    legacy_id = _legacy(user_id)

    with _Session() as first_db, _Session() as second_db:
        first, first_acquired = RoadmapRepository(first_db).claim_rebuild(legacy_id)
        second, second_acquired = RoadmapRepository(second_db).claim_rebuild(legacy_id)

    assert first.status == second.status == "pending"
    assert first_acquired is True
    assert second_acquired is False


def test_rebuild_is_owner_only_and_evidence_roadmap_is_noop():
    client = TestClient(app, raise_server_exceptions=False)
    owner_id, owner_headers = _login(client, "09123333333")
    _, stranger_headers = _login(client, "09124444444")
    legacy_id = _legacy(owner_id)

    denied = client.post(f"/api/roadmaps/{legacy_id}/rebuild", headers=stranger_headers)
    assert denied.status_code == 404

    built = client.post(f"/api/roadmaps/{legacy_id}/rebuild", headers=owner_headers).json()
    replacement_id = built["replacement_roadmap_id"]
    noop = client.post(f"/api/roadmaps/{replacement_id}/rebuild", headers=owner_headers)
    assert noop.status_code == 200
    assert noop.json()["replacement_roadmap_id"] == replacement_id


def test_failed_rebuild_keeps_legacy_and_can_be_retried(monkeypatch):
    client = TestClient(app, raise_server_exceptions=False)
    user_id, headers = _login(client, "09125555555")
    legacy_id = _legacy(user_id)

    class _FailingService:
        def create(self, *args, **kwargs):
            raise APIError(422, "TOPIC_NOT_COVERED_BY_TEXTBOOKS", "unsupported")

    monkeypatch.setattr(roadmap_routes, "_evidence_service", lambda db: _FailingService())
    failed = client.post(f"/api/roadmaps/{legacy_id}/rebuild", headers=headers)

    assert failed.status_code == 422
    with _Session() as db:
        replacement = RoadmapRepository(db).get_replacement(legacy_id)
        assert replacement.status == "failed"
        assert replacement.replacement_roadmap_id is None
        assert db.get(Roadmap, legacy_id) is not None

    monkeypatch.setattr(roadmap_routes, "_evidence_service", lambda db: _RebuildService(db))
    retried = client.post(f"/api/roadmaps/{legacy_id}/rebuild", headers=headers)
    assert retried.status_code == 200
    assert retried.json()["replacement_roadmap_id"] != legacy_id
