#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Review fixes #4/#6: primary learning never calls V1 retrieval; server-only scope."""
import types

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.main import app
from backend.app.config import settings
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401
import backend.app.models.tutor  # noqa: F401
import backend.app.models.billing  # noqa: F401
import backend.app.models.progress  # noqa: F401
import backend.app.models.roadmaps  # noqa: F401
import backend.app.models.adaptive_learning  # noqa: F401
from backend.app.models.billing import Plan
from backend.app.models.auth import User
from backend.app.models.adaptive_learning import LearningSession, GenerationJob
from backend.app.services.billing.features import FEATURE_KEYS
from ai.primary.scope import Scope

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
Base.metadata.create_all(_engine)


def _override_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)


class _FakeEmbedder:
    model = "test"
    dimension = 4

    def embed(self, texts):
        return [[0.1, 0.2, 0.3, 0.4] for _ in texts]


@pytest.fixture(scope="module")
def primary_release(tmp_path_factory):
    from ai.primary.index import build_index, seal_build
    from ai.primary.units import Unit, compute_content_hash
    from ai.primary.quality import build_qa
    from types import SimpleNamespace

    root = tmp_path_factory.mktemp("v2root-review")
    span = {"pdf_page": 48, "printed_page": 42, "order": 0,
            "bbox": [0.1, 0.1, 0.8, 0.2]}
    units = [Unit(
        unit_id="u-405-2", parent_id=None, book_id="primary_1405_405",
        education_level="primary", academic_year="1405-1406", grade="4",
        subject_id="math", chapter_id="1", lesson_id=None, section="تمرین",
        exercise_no="2", part=None, kind="exercise", sequence=0,
        pdf_page=48, printed_page=42, bbox=[0.1, 0.1, 0.8, 0.2],
        spans=[span], figure_ids=[], requires_visual=False,
        raw_text="2- کدام شکل از نصف کوچک‌تر است؟",
        search_text="کسر نصف شکل تمرین", source_sha256="e" * 64,
        content_hash=compute_content_hash(
            raw_text="2- کدام شکل از نصف کوچک‌تر است؟", figure_ids=[],
            parent_id=None, kind="exercise", exercise_no="2", part=None, spans=[span]),
        method="layout_rules", confidence=0.9,
        review_status="auto",
    )]
    pages = [{"book_id": "primary_1405_405", "pdf_page": p, "printed_page": p if p == 48 else None,
              "status": "content" if p == 48 else "structural", "reasons": [], "method": "test", "blocks": [],
              "review_status": "auto"} for p in range(1, 49)]
    books = [SimpleNamespace(book_id="primary_1405_405", pages=48)]
    qa = build_qa(books, pages, units, [])
    target = root / "staging" / "build"
    build_index(units, target, _FakeEmbedder(), pages=pages, qa=qa,
                catalog=[{"book_id": "primary_1405_405", "pages": 48}],
                cache_dir=root / "cache")
    rid = seal_build(target, releases_root=root / "releases")
    return root, rid


@pytest.fixture(autouse=True)
def _setup(monkeypatch, primary_release):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    db.add(Plan(key="free", title_fa="رایگان", is_free=True,
               limits={k: {"daily": 9999, "monthly": 99999} for k in FEATURE_KEYS}))
    db.commit()
    db.close()
    root, rid = primary_release
    monkeypatch.setattr(settings, "PRIMARY_V2_ENABLED", True)
    monkeypatch.setattr(settings, "PRIMARY_V2_RELEASE", rid)
    monkeypatch.setattr(settings, "PRIMARY_V2_GRADES", "4,5")
    monkeypatch.setattr(settings, "PRIMARY_V2_USER_IDS", "*")
    monkeypatch.setattr(settings, "PRIMARY_V2_LEARNING_ENABLED", True)
    monkeypatch.setattr(settings, "PRIMARY_V2_OUTPUT_ROOT", str(root))
    monkeypatch.setattr(settings, "ADAPTIVE_LEARNING_ENABLED", True)
    monkeypatch.setattr("ai.primary.retrieve.embed_query",
                        lambda text: [0.1, 0.2, 0.3, 0.4])
    yield


def _poison_v1(monkeypatch):
    from backend.app.services import roadmap_rag_context_service as rrc
    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        raise AssertionError("V1 retrieval called for primary")

    monkeypatch.setattr(rrc.RoadmapRagContextService, "retrieve", boom)
    monkeypatch.setattr(rrc, "canonical_source_filters", boom)
    import ai.index.vector_store as v1
    monkeypatch.setattr(v1, "get_store", boom)
    return calls


def test_primary_roadmap_and_lesson_services_use_only_v2(primary_release, monkeypatch):
    from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
    from backend.app.services.adaptive_roadmap_service import AdaptiveRoadmapService
    from backend.app.services.adaptive_lesson_service import AdaptiveLessonService
    import backend.app.services.adaptive_roadmap_service as arm
    import backend.app.services.adaptive_lesson_service as alm
    from backend.app.schemas.roadmaps import LessonOutput

    root, rid = primary_release
    calls = _poison_v1(monkeypatch)
    monkeypatch.setattr(arm, "plan_roadmap_structure", lambda *a, **k: {
        "nodes": [{"id": "n1", "header": "کسر"}, {"id": "n2", "header": "نصف"},
                  {"id": "n3", "header": "تمرین کسر"}]})
    captured = {}

    def fake_lesson(payload):
        captured["lesson_payload"] = payload
        chunks = payload["rag_context"]["chunks"]
        cid = chunks[0]["chunk_id"]
        return {
            "type": "textbook_lesson_from_roadmap_item",
            "roadmap_item_id": payload["roadmap_item"]["id"],
            "title": "کسر", "student_level": "beginner", "short_intro": "کسر",
            "lesson_steps": [{"step_number": 1, "header": "نصف",
                              "explanation": "توضیح", "source_chunk_ids": [cid]}],
            "common_mistakes": [], "quick_check": None,
            "sources": [{"chunk_id": cid, "book": "primary_1405_405",
                         "grade": "4", "page_start": 42, "page_end": 42}],
            "evidence_map": [{"lesson_step_number": 1, "supported_by_chunk_ids": [cid]}],
            "next_action": None,
            "context_status": "sufficient", "grounding_status": "fully_grounded",
            "rag_context_request": {}, "suggested_retrieval_queries": [],
            "formula_box": None, "worked_example": None,
        }

    def fake_quiz(payload):
        captured["quiz_payload"] = payload
        chunks = payload["rag_context"]["chunks"]
        cid = chunks[0]["chunk_id"]
        return {
            "type": "roadmap_item_quiz", "roadmap_item_id": payload["roadmap_item"]["id"],
            "questions": [{"question": "نصف چیست؟", "options": ["۱", "۲"],
                           "correct_index": 0, "explanation": "", "difficulty": "medium",
                           "source_chunk_ids": [cid]}],
            "context_status": "sufficient", "grounding_status": "fully_grounded",
            "suggested_retrieval_queries": [],
        }

    monkeypatch.setattr(alm, "generate_lesson", fake_lesson)
    monkeypatch.setattr(alm, "generate_quiz", fake_quiz)

    with _TestSession() as db:
        user = User(phone="+989120000099", display_name="سارا", grade="چهارم")
        db.add(user)
        db.commit()
        scope = {"grade": "4", "book_id": "primary_1405_405",
                 "subject_id": "math", "release_id": rid}
        session = LearningSession(
            user_id=user.id, book_id="primary_1405_405", chapter_id="1",
            topic_id="کسر", goal="learn", time_budget_minutes=30,
            status="roadmap_generating", primary_scope=scope)
        db.add(session)
        db.commit()
        repo = AdaptiveLearningRepository(db)
        version = AdaptiveRoadmapService(repo).generate_version(session)
        nodes = repo.get_nodes(version.id)
        assert nodes
        all_ids = [cid for n in nodes for cid in (n.source_chunk_ids or [])]
        assert all_ids and set(all_ids) <= {"u-405-2"}
        # lesson retrieval with V1 poisoned must use V2 context
        rag = AdaptiveLessonService(repo)._retrieve(session, nodes[0])
        assert [c["chunk_id"] for c in rag["chunks"]] == ["u-405-2"]
        assert rag["chunks"][0]["text"].startswith("2- کدام شکل")
        assert rag["filters_used"]["_mode"] == "primary_v2"
        # full prepare_lesson path
        node = nodes[0]
        node.status = "ready"
        version_lesson = AdaptiveLessonService(repo).prepare_lesson(session, node)
        assert captured["lesson_payload"]["rag_context"]["chunks"][0]["chunk_id"] == "u-405-2"
        assert captured["quiz_payload"]["rag_context"]["chunks"][0]["chunk_id"] == "u-405-2"
    assert calls["n"] == 0


def test_primary_scope_rejects_spoofing_and_high_school_primary_book(primary_release, monkeypatch):
    from backend.app.services.primary.learning import PrimaryLearning
    from backend.app.services.primary.access import PrimaryDomainError
    from backend.app.api.routes.roadmaps import _attach_primary_scope
    from backend.app.schemas.roadmaps import GenerateRoadmapRequest

    root, rid = primary_release
    # High-school learner cannot create an adaptive primary session or roadmap
    token_resp = client.post("/api/auth/request-otp", json={"phone": "09121112233"}).json()
    token = client.post("/api/auth/verify-otp",
                        json={"phone": "09121112233", "code": token_resp["dev_code"]}).json()
    tok = token["token"]
    client.patch("/api/auth/me", headers={"Authorization": f"Bearer {tok}"},
                 json={"display_name": "علی", "grade": "دهم", "field": "ریاضی و فیزیک"})
    create = client.post("/api/adaptive-sessions", headers={"Authorization": f"Bearer {tok}"},
                         json={"book_id": "primary_1405_405", "chapter_id": "1",
                               "topic_id": "کسر", "goal": "learn",
                               "time_budget_minutes": 30})
    assert create.status_code == 403, create.text
    assert create.json()["error"]["code"] == "PRIMARY_NOT_SUPPORTED"

    # A primary user's spoofed subject/book/grade metadata is ignored/rejected
    user = types.SimpleNamespace(id="u1", grade="چهارم", field=None)
    learning = PrimaryLearning(user=user)
    req = types.SimpleNamespace(book_id="primary_1405_405", selected_book=None,
                                selected_grade="دهم",
                                metadata={"subject": "chemistry"}, user_request="کسر")
    scope = learning.scope_for_request(user, req)
    assert scope.grade == "4" and scope.book_id == "primary_1405_405" and scope.subject_id == "math"
    bad = types.SimpleNamespace(book_id="primary_1405_505", selected_book="primary_1405_505",
                                selected_grade="4", metadata={"subject": "math"},
                                user_request="کسر")
    with pytest.raises(PrimaryDomainError):
        learning.scope_for_request(user, bad)
    # public body cannot set primary_scope/selected_grade authority
    body = GenerateRoadmapRequest(user_request="کسر", selected_book="primary_1405_405",
                                  selected_grade="4",
                                  metadata={"subject": "chemistry"})
    assert not hasattr(body, "primary_scope")
    object.__setattr__(body, "primary_scope", {"grade": "6", "book_id": "evil"})
    _attach_primary_scope(user, body)
    assert getattr(body, "_primary_scope")["grade"] == "4"
    assert body.selected_book == "primary_1405_405"
    assert getattr(body, "primary_scope")["grade"] == "6"  # public attr never consulted
