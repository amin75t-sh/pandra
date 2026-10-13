import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.routes import roadmaps as roadmap_routes
from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models.roadmaps import RoadmapRagContextSnapshot
import backend.app.models.billing  # noqa: F401  register plans/subscriptions
from backend.app.models.billing import Plan
from backend.app.services.billing.features import FEATURE_KEYS
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.schemas.roadmap_coverage import CoverageManifest, EvidenceGroup, SourceAnchor
from backend.app.services.evidence_first_roadmap_service import EvidenceFirstRoadmapService
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService
import backend.app.services.roadmap_lesson_service as lesson_module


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
        subject="شیمی", requested_topic="بنزن",
        anchors=[
            SourceAnchor(
                chunk_id="chem2-benzene", content_hash="h2",
                text="بنزن یک هیدروکربن حلقوی است.", subject="شیمی",
                book_id="shimi_11", book="شیمی ۲", grade="11", chapter="1",
                section_title="بنزن", page_start=21, page_end=21,
                chunk_type="concept", lexical_score=1.0, dense_score=0.84,
            ),
            SourceAnchor(
                chunk_id="chem3-benzene-fuel", content_hash="h3",
                text="مقدار بنزن موجود در بنزین بررسی می‌شود.", subject="شیمی",
                book_id="shimi_12", book="شیمی ۳", grade="12", chapter="2",
                section_title="بنزن در سوخت", page_start=44, page_end=44,
                chunk_type="main_text", lexical_score=1.0, dense_score=0.72,
            ),
        ],
        evidence_groups=[
            EvidenceGroup(
                id="evg-definition", canonical_topic="بنزن", book_id="shimi_11",
                book="شیمی ۲", grade="11", chapter="1",
                chunk_ids=["chem2-benzene"], coverage_score=1.0,
                coverage_status="supported",
            ),
            EvidenceGroup(
                id="evg-fuel", canonical_topic="بنزن در سوخت", book_id="shimi_12",
                book="شیمی ۳", grade="12", chapter="2",
                chunk_ids=["chem3-benzene-fuel"], coverage_score=1.0,
                coverage_status="supported",
            ),
        ],
    )


class _Coverage:
    def discover(self, user_request, subject, selected_book_id=None, selected_grade=None):
        assert subject == "شیمی"
        assert selected_book_id is None
        return _manifest()


def _planner(user_request, **kwargs):
    assert kwargs["coverage_manifest"]["requested_topic"] == "بنزن"
    return {
        "type": "roadmap_structure", "user_request": user_request,
        "detected_subject": "شیمی", "detected_scope": {"topic": "بنزن"},
        "roadmap_title": "بنزن در کتاب‌های درسی", "roadmap_summary": "",
        "level": "beginner",
        "nodes": [
            {"id": "n1", "order": 1, "header": "بنزن چیست؟",
             "evidence_group_ids": ["evg-definition"]},
            {"id": "n2", "order": 2, "header": "کاربرد بنزن در سوخت",
             "evidence_group_ids": ["evg-fuel"]},
            {"id": "n3", "order": 3, "header": "قاعده هوکل",
             "evidence_group_ids": ["evg-huckel"]},
            {"id": "n4", "order": 4, "header": "نیتراسیون بنزن"},
        ],
    }


def _detail(node, user_request=""):
    header = node["header"]
    return {
        "header": header, "description": f"آموزش {header}",
        "learning_goal": f"شناخت {header}", "prerequisites": [],
        "content_types_to_retrieve": ["concept", "main_text"],
        "rag_task": {
            "action": "explain_step_by_step", "retrieval_query": header,
            "retrieval_queries": [header], "filters": node["filters"],
            "instruction_for_click": "فقط از منابع داده‌شده درس بساز",
        },
        "completion_check": f"{header} را توضیح بده.", "detail_status": "ready",
    }


def _lesson(payload):
    anchor = payload["rag_context"]["chunks"][0]
    return {
        "type": "textbook_lesson_from_roadmap_item",
        "roadmap_item_id": payload["roadmap_item"]["id"],
        "title": payload["roadmap_item"]["header"], "student_level": "beginner",
        "short_intro": "این درس بر پایهٔ کتاب است.",
        "lesson_steps": [{
            "step_number": 1, "header": "متن کتاب", "explanation": anchor["text"],
            "source_chunk_ids": [anchor["chunk_id"]],
        }],
        "sources": [{
            "book": anchor["book"], "grade": anchor["grade"],
            "chapter": anchor["chapter"], "section_title": anchor["section_title"],
            "page_start": anchor["page_start"], "page_end": anchor["page_end"],
            "chunk_id": anchor["chunk_id"],
        }],
        "evidence_map": [{
            "lesson_step_number": 1, "supported_by_chunk_ids": [anchor["chunk_id"]],
        }],
        "context_status": "sufficient", "grounding_status": "fully_grounded",
        "suggested_retrieval_queries": [],
    }


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    app.dependency_overrides[get_db] = _db_override
    # A generous free plan: this is an evidence-anchoring e2e test, not a
    # billing test, so the gated roadmap routes need a plan that never locks.
    with _Session() as db:
        db.add(Plan(key="free", title_fa="رایگان", is_free=True,
                    limits={k: {"daily": 9999, "monthly": 99999} for k in FEATURE_KEYS}))
        db.commit()
    monkeypatch.setattr(roadmap_routes.settings, "ROADMAP_EVIDENCE_FIRST_ENABLED", True)
    monkeypatch.setattr(roadmap_routes.settings, "ROADMAP_ENABLE_RERANKER", False)
    monkeypatch.setattr(
        roadmap_routes, "_evidence_service",
        lambda db: EvidenceFirstRoadmapService(
            repository=RoadmapRepository(db), coverage_service=_Coverage(),
            structure_planner=_planner),
    )
    monkeypatch.setattr(roadmap_routes, "plan_node_detail", _detail)
    monkeypatch.setattr(lesson_module, "generate_lesson", _lesson)
    monkeypatch.setattr(
        RoadmapRagContextService, "retrieve",
        lambda self, *args, **kwargs: {"chunks": []},
    )
    yield
    app.dependency_overrides.clear()


def _auth(client):
    code = client.post("/api/auth/request-otp", json={"phone": "09127777777"}).json()["dev_code"]
    token = client.post(
        "/api/auth/verify-otp", json={"phone": "09127777777", "code": code},
    ).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_benzene_structure_and_every_lesson_are_evidence_anchored():
    client = TestClient(app, raise_server_exceptions=False)
    headers = _auth(client)

    runtime = client.get("/api/roadmaps/debug/runtime").json()
    assert runtime == {"evidence_first_enabled": True, "reranker_enabled": False}

    created = client.post(
        "/api/roadmaps/generate/structure", headers=headers,
        json={"user_request": "بنزن را از پایه و کامل توضیح بده",
              "role": "student", "metadata": {"subject": "شیمی"}},
    )
    assert created.status_code == 200, created.text
    roadmap = created.json()
    assert len(roadmap["nodes"]) == 2
    assert all(node["source_chunk_ids"] for node in roadmap["nodes"])
    titles = " ".join(node["header"] for node in roadmap["nodes"])
    assert not any(term in titles for term in ("هوکل", "نیتراسیون", "فریدل", "سولفوناسیون"))

    lessons = []
    for node in roadmap["nodes"]:
        detail = client.post(
            f"/api/roadmaps/{roadmap['roadmap_id']}/items/{node['id']}/detail",
            headers=headers,
        )
        assert detail.status_code == 200, detail.text
        lesson = client.post(
            f"/api/roadmaps/{roadmap['roadmap_id']}/items/{node['id']}/lesson",
            headers=headers, json={"regenerate": False},
        )
        assert lesson.status_code == 200, lesson.text
        lessons.append(lesson.json())
        # Steps unlock one at a time: finish this one before the next.
        done = client.post(
            f"/api/roadmaps/{roadmap['roadmap_id']}/items/{node['id']}/complete",
            headers=headers,
        )
        assert done.status_code == 200, done.text

    assert all(lesson["grounding_status"] == "fully_grounded" for lesson in lessons)
    assert all(lesson["lesson_steps"] for lesson in lessons)
    with _Session() as db:
        snapshots = list(db.scalars(select(RoadmapRagContextSnapshot)).all())
        assert len(snapshots) == len(roadmap["nodes"])
        anchors_by_node = {snapshot.roadmap_node_id: snapshot.anchor_chunk_ids
                           for snapshot in snapshots}
        for node in roadmap["nodes"]:
            assert anchors_by_node[node["id"]] == node["source_chunk_ids"]
