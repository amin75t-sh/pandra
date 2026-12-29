#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T13: primary catalog/learning gates, scoped evidence and worker re-checks."""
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
from backend.app.models.roadmaps import Roadmap, RoadmapCoverageSnapshot, RoadmapNode
from backend.app.schemas.roadmap_coverage import CoverageManifest
from backend.app.services.billing.features import FEATURE_KEYS
from backend.app.services.primary.learning import PrimaryLearning
from backend.app.services.anchored_lesson_context_service import AnchoredLessonContextService
from ai.primary.release import open_release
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

    root = tmp_path_factory.mktemp("v2root-learning")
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
    target = root / "staging" / "build"
    from types import SimpleNamespace
    from ai.primary.quality import build_qa
    pages = [{"book_id": "primary_1405_405", "pdf_page": p, "printed_page": p if p == 48 else None,
              "status": "content" if p == 48 else "structural", "reasons": [], "method": "test", "blocks": [],
              "review_status": "auto"} for p in range(1, 49)]
    books = [SimpleNamespace(book_id="primary_1405_405", pages=48)]
    qa = build_qa(books, pages, units, [])
    build_index(units, target, _FakeEmbedder(), pages=pages, qa=qa,
                catalog=[{"book_id": "primary_1405_405", "pages": 48}],
                cache_dir=root / "cache")
    release_id = seal_build(target, releases_root=root / "releases")
    return root, release_id


@pytest.fixture(autouse=True)
def _setup(monkeypatch, tmp_path, primary_release):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _TestSession()
    db.add(Plan(key="free", title_fa="رایگان", is_free=True,
               limits={k: {"daily": 9999, "monthly": 99999} for k in FEATURE_KEYS}))
    db.commit()
    db.close()
    root, release_id = primary_release
    monkeypatch.setattr(settings, "PRIMARY_V2_ENABLED", True)
    monkeypatch.setattr(settings, "PRIMARY_V2_RELEASE", release_id)
    monkeypatch.setattr(settings, "PRIMARY_V2_GRADES", "4,5")
    monkeypatch.setattr(settings, "PRIMARY_V2_USER_IDS", "*")
    monkeypatch.setattr(settings, "PRIMARY_V2_LEARNING_ENABLED", False)
    monkeypatch.setattr(settings, "PRIMARY_V2_OUTPUT_ROOT", str(root))
    monkeypatch.setattr(settings, "ADAPTIVE_LEARNING_ENABLED", True)
    monkeypatch.setattr(settings, "FINAL_EXAM_ENABLED", True)
    monkeypatch.setattr(settings, "XP_ENABLE_DAILY_CHALLENGE", True)
    monkeypatch.setattr("ai.primary.retrieve.embed_query",
                        lambda text: [0.1, 0.2, 0.3, 0.4])
    yield


def _login(phone="09123456789"):
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    body = client.post("/api/auth/verify-otp",
                       json={"phone": phone, "code": code}).json()
    return body["token"], body["user"]["id"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _set_profile(token, grade, field=None):
    return client.patch("/api/auth/me", headers=_auth(token),
                        json={"display_name": "سارا", "grade": grade, "field": field})


def test_primary_learning_contract(primary_release, monkeypatch):
    root, release_id = primary_release
    release = open_release(release_id, root=root)
    scope = Scope("4", "primary_1405_405", "math", release_id)
    learning = PrimaryLearning(release)

    import ai.index.vector_store as v1_store
    monkeypatch.setattr(v1_store, "get_store",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("V1 store")))
    manifest = learning.evidence(scope, {"user_request": "کسر نصف شکل"})
    assert isinstance(manifest, CoverageManifest)
    assert manifest.anchors
    allowed_ids = {"u-405-2"}
    assert {a.chunk_id for a in manifest.anchors} <= allowed_ids
    anchor = manifest.anchors[0]
    assert anchor.content_hash == release.unit("u-405-2").content_hash
    assert anchor.page_start == 42 and anchor.grade == "4"
    assert set(anchor.model_dump().keys()) < {
        "chunk_id", "content_hash", "text", "subject", "book_id", "book",
        "grade", "chapter", "section_title", "page_start", "page_end",
        "chunk_type", "is_official", "dense_score", "lexical_score"} | {"extra"}
    # quiz/lesson sources are a subset of allowed ids
    quiz_source_ids = [cid for g in manifest.evidence_groups for cid in g.chunk_ids]
    assert set(quiz_source_ids) <= allowed_ids

    ctx = learning.context(scope, ["u-405-2", "not-allowed", "v1-chunk"])
    assert [c["chunk_id"] for c in ctx] == ["u-405-2"]
    assert ctx[0]["raw_text"].startswith("2- کدام شکل")
    assert ctx[0]["spans"][0]["printed_page"] == 42
    assert ctx[0]["source_scope"]["release_id"] == release_id

    # an out-of-scope source id is silently rejected, never fetched from V1
    other_scope = Scope("4", "primary_1405_405", "science", release_id)
    with pytest.raises(Exception):
        learning.evidence(other_scope, {"user_request": "کسر"})


def test_catalog_scope_and_direct_requests(primary_release, monkeypatch):
    # primary learner, learning flag OFF: empty catalog + rejected generation
    token, _ = _login()
    assert _set_profile(token, "چهارم").status_code == 200
    assert client.get("/api/catalog/books", headers=_auth(token)).json() == {"books": []}
    create = client.post("/api/adaptive-sessions", headers=_auth(token), json={
        "book_id": "primary_1405_405", "chapter_id": "1", "topic_id": "کسر",
        "goal": "learn", "time_budget_minutes": 30,
    })
    assert create.status_code == 403
    assert create.json()["error"]["code"] == "PRIMARY_LEARNING_DISABLED"
    assert client.get("/api/adaptive-sessions", headers=_auth(token)).json() == []

    # high-school-only endpoints carry no high-school data for primary
    fe = client.get("/api/final-exams/catalog", headers=_auth(token))
    assert fe.status_code == 404
    assert fe.json()["error"]["code"] == "PRIMARY_NOT_SUPPORTED"
    dc = client.get("/api/daily-challenge", headers=_auth(token))
    assert dc.status_code == 404 and dc.json()["error"]["code"] == "PRIMARY_NOT_SUPPORTED"

    # high-school learner still gets the V1 catalog
    senior_token, _ = _login(phone="09123456780")
    assert _set_profile(senior_token, "دهم", "ریاضی و فیزیک").status_code == 200
    senior_books = client.get("/api/catalog/books", headers=_auth(senior_token)).json()["books"]
    assert senior_books
    assert any(b["book_id"] == "shimi_10" for b in senior_books)

    # enable primary learning: catalog lists only this grade's ready books
    monkeypatch.setattr(settings, "PRIMARY_V2_LEARNING_ENABLED", True)
    books = client.get("/api/catalog/books", headers=_auth(token)).json()["books"]
    assert [b["book_id"] for b in books] == ["primary_1405_405"]
    assert books[0]["grade"] == "4" and books[0]["chapters"][0]["chapter_id"] == "1"

    created = client.post("/api/adaptive-sessions", headers=_auth(token), json={
        "book_id": "primary_1405_405", "chapter_id": "1", "topic_id": "کسر",
        "goal": "learn", "time_budget_minutes": 30,
    })
    assert created.status_code == 201, created.text
    sid = created.json()["id"]
    with _TestSession() as db:
        session = db.get(LearningSession, sid)
        assert session.primary_scope["grade"] == "4"
        assert session.primary_scope["book_id"] == "primary_1405_405"

    # wrong-grade / out-of-release books are rejected before anything is stored
    bad = client.post("/api/adaptive-sessions", headers=_auth(token), json={
        "book_id": "primary_1405_505", "chapter_id": "1", "topic_id": "کسر",
        "goal": "learn", "time_budget_minutes": 30,
    })
    assert bad.status_code == 403
    with _TestSession() as db:
        assert db.query(LearningSession).count() == 1


def test_no_v1_secondary_evidence(primary_release, monkeypatch):
    root, release_id = primary_release
    release = open_release(release_id, root=root)
    scope = Scope("4", "primary_1405_405", "math", release_id)
    learning = PrimaryLearning(release)
    manifest = learning.evidence(scope, {"user_request": "کسر نصف شکل"})
    roadmap = types.SimpleNamespace(primary_scope=scope.to_dict())
    snapshot = types.SimpleNamespace(manifest_json=manifest.model_dump(mode="json"))
    repo = types.SimpleNamespace(
        get_coverage_snapshot=lambda rid: snapshot,
        get_roadmap=lambda rid: roadmap,
    )
    node = types.SimpleNamespace(
        source_chunk_ids=[manifest.anchors[0].chunk_id],
        source_scope={"primary_scope": scope.to_dict()},
        rag_task={}, content_types_to_retrieve=[],
        coverage_version=1, coverage_status="supported",
    )

    class PoisonSecondary:
        def retrieve(self, *a, **kw):
            raise AssertionError("V1 secondary retrieval must not run for primary")

    context = AnchoredLessonContextService(repo, secondary_rag=PoisonSecondary()).build(
        "rm-1", node)
    chunks = context["chunks"]
    assert chunks and all(c["chunk_id"] in {"u-405-2"} for c in chunks)

    # evidence-first roadmap discovery also bypasses the V1 coverage store
    import ai.index.vector_store as v1_store
    monkeypatch.setattr(v1_store, "get_store",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("V1 store")))
    from backend.app.services.evidence_first_roadmap_service import EvidenceFirstRoadmapService
    captured = {}

    class DummyRepo:
        def create_evidence_roadmap(self, *, req, structure, manifest, replacement=None):
            captured["manifest"] = manifest
            captured["structure"] = structure
            return types.SimpleNamespace(id="rm-primary", primary_scope=getattr(req, "_primary_scope", None))

    def fake_planner(user_request, role="student", selected_book=None,
                     selected_grade=None, coverage_manifest=None):
        group = coverage_manifest["evidence_groups"][0]["id"]
        return {"nodes": [{"header": user_request,
                           "evidence_group_ids": [group]}],
                "roadmap_title": "x", "roadmap_summary": "", "level": "beginner",
                "detected_scope": {}}

    req = types.SimpleNamespace(
        user_request="کسر نصف شکل", role="student", selected_book="primary_1405_405",
        selected_grade="4", metadata={}, user_id="u1")
    object.__setattr__(req, "_primary_scope", scope.to_dict())
    service = EvidenceFirstRoadmapService(DummyRepo(), structure_planner=fake_planner)
    result = service.create(req, mode="structure")
    assert result.primary_scope["release_id"] == release_id
    assert {a.chunk_id for a in captured["manifest"].anchors} <= {"u-405-2"}


def test_worker_rechecks_scope_and_refunds_once(primary_release, monkeypatch):
    root, release_id = primary_release
    import backend.app.workers.adaptive_jobs as worker
    from backend.app.services.billing.entitlement_service import EntitlementService

    monkeypatch.setattr(worker, "SessionLocal", _TestSession)
    monkeypatch.setattr(settings, "PRIMARY_V2_LEARNING_ENABLED", True)
    refunds = {"count": 0}
    charges = {"count": 0}

    def fake_refund(self, *a, **kw):
        refunds["count"] += 1
    def fake_consume(self, *a, **kw):
        charges["count"] += 1
    monkeypatch.setattr(EntitlementService, "refund", fake_refund)
    monkeypatch.setattr(EntitlementService, "consume", fake_consume)

    handler_calls = {"count": 0}
    def fake_handler(db, repo, job):
        handler_calls["count"] += 1
    monkeypatch.setitem(worker._HANDLERS, "roadmap", fake_handler)

    with _TestSession() as db:
        user = User(phone="+989120000001", display_name="سارا", grade="چهارم")
        db.add(user)
        db.commit()
        scope = {"grade": "4", "book_id": "primary_1405_405",
                 "subject_id": "math", "release_id": release_id}
        session = LearningSession(
            user_id=user.id, book_id="primary_1405_405", chapter_id="1",
            topic_id="کسر", goal="learn", time_budget_minutes=30,
            status="roadmap_generating", primary_scope=scope)
        db.add(session)
        db.commit()
        job = GenerationJob(
            owner_id=user.id, session_id=session.id, kind="roadmap",
            status="queued", idempotency_key="k1", primary_scope=scope,
            payload={"charge_ref": "job:ref1", "charge_day": "2026-12-23",
                     "primary_scope": scope})
        db.add(job)
        db.commit()
        job_id = job.id
        # profile changes out of primary while the job is queued -> stale scope
        user.grade = "دهم"
        db.commit()

    monkeypatch.setattr(EntitlementService, "consume", fake_consume)
    worker.run_generation_job(job_id)
    worker.run_generation_job(job_id)  # duplicate delivery must not refund twice

    with _TestSession() as db:
        stale_job = db.get(GenerationJob, job_id)
        assert stale_job.status == "failed"
        assert stale_job.error_code in ("PRIMARY_SCOPE_MISMATCH", "PRIMARY_RELEASE_CHANGED")
        assert stale_job.release_id == release_id  # old job keeps its queued release id
    assert handler_calls["count"] == 0
    assert refunds["count"] == 1
    assert charges["count"] == 0  # stale job never charged again

    # changing the active release keeps old jobs on their original release id
    monkeypatch.setattr(settings, "PRIMARY_V2_RELEASE", "new-release-id")
    with _TestSession() as db:
        assert db.get(GenerationJob, job_id).release_id == release_id


def test_roadmap_suggestion_build_attaches_primary_scope(primary_release, monkeypatch):
    """Accepting a roadmap suggestion in a primary chat must build against that
    chat's primary scope, not V1 textbook coverage (which has no elementary
    chunks and failed every suggestion with TOPIC_NOT_COVERED_BY_TEXTBOOKS)."""
    from backend.app.models.tutor import TutorSession, TutorMessage
    from backend.app.services.roadmap_suggestion_service import RoadmapSuggestionService

    root, release_id = primary_release
    monkeypatch.setattr(settings, "PRIMARY_V2_LEARNING_ENABLED", True)
    scope = {"grade": "4", "book_id": "primary_1405_405",
             "subject_id": "math", "release_id": release_id}
    db = _TestSession()
    try:
        user = User(phone="+989120000077", display_name="سارا", grade="چهارم")
        db.add(user)
        db.commit()
        session = TutorSession(user_id=user.id, subject="ریاضی",
                               primary_scope=scope)
        db.add(session)
        db.commit()
        msg = TutorMessage(session_id=session.id, author="ai", text="جواب",
                           roadmap_suggestion={"title": "درس‌نامه: کسر",
                                               "subject": "ریاضی"},
                           roadmap_suggestion_status="pending")
        db.add(msg)
        db.commit()

        req = RoadmapSuggestionService._roadmap_request(
            title="درس‌نامه: کسر", subject="ریاضی", user_id=user.id)
        RoadmapSuggestionService._attach_primary_scope(db, req, msg.id, user.id)
        assert getattr(req, "_primary_scope") == scope
        assert req.selected_book == "primary_1405_405"
        assert req.selected_grade == "4"

        # V1 chat (no primary_scope) stays on the V1 path untouched
        v1 = TutorSession(user_id=user.id, subject="شیمی", primary_scope=None)
        db.add(v1)
        db.commit()
        v1_msg = TutorMessage(session_id=v1.id, author="ai", text="جواب",
                              roadmap_suggestion={"title": "x", "subject": "شیمی"},
                              roadmap_suggestion_status="pending")
        db.add(v1_msg)
        db.commit()
        v1_req = RoadmapSuggestionService._roadmap_request(
            title="x", subject="شیمی", user_id=user.id)
        RoadmapSuggestionService._attach_primary_scope(db, v1_req, v1_msg.id, user.id)
        assert getattr(v1_req, "_primary_scope", None) is None
        assert v1_req.selected_book is None
    finally:
        db.close()


def test_resolve_primary_topic_uses_lesson_and_flags_outline(monkeypatch):
    import types
    from backend.app.services.primary import topics

    unit = types.SimpleNamespace(lesson_id="ls5", chapter_id="ch1",
                                 section="فکر کنید", kind="question")
    release = types.SimpleNamespace(
        unit=lambda uid: unit if uid == "u1" else None)
    monkeypatch.setattr(topics, "outline_for_book", lambda rel, bid: {
        "lessons": [{"lesson_id": "ls5", "title": "درس ۵: گرما و ماده"}],
        "chapters": [{"chapter_id": "ch1", "title": "فصل ۱: انرژی"}],
    })
    scope = Scope("4", "primary_1405_406", "science", "rel")
    assert topics.resolve_primary_topic(
        scope, [{"chunk_id": "u1"}], release) == ("درس ۵: گرما و ماده", False)
    # book/chapter outline lookups name no single topic -> no roadmap suggestion
    assert topics.resolve_primary_topic(
        scope, [{"chunk_id": "outline:primary_1405_406:ls1"}], release) == (None, True)
    # chapter title when no lesson title resolves
    unit2 = types.SimpleNamespace(lesson_id=None, chapter_id="ch1",
                                  section="x", kind="textbook")
    release2 = types.SimpleNamespace(unit=lambda uid: unit2)
    assert topics.resolve_primary_topic(
        scope, [{"chunk_id": "u1"}], release2) == ("فصل ۱: انرژی", False)


def test_roadmap_suggestion_build_resolves_topic_from_message_evidence(monkeypatch):
    import types
    from backend.app.services.roadmap_suggestion_service import RoadmapSuggestionService
    from backend.app.services.primary import access as primary_access
    from backend.app.services.primary import topics

    unit = types.SimpleNamespace(lesson_id="ls5", chapter_id=None,
                                 section="فکر کنید", kind="question")
    release = types.SimpleNamespace(
        unit=lambda uid: unit if uid == "u1" else None)
    monkeypatch.setattr(topics, "outline_for_book", lambda rel, bid: {
        "lessons": [{"lesson_id": "ls5", "title": "درس ۵: گرما و ماده"}],
    })
    monkeypatch.setattr(primary_access, "load_primary_release", lambda *a, **k: release)
    req = types.SimpleNamespace()
    object.__setattr__(req, "_primary_scope", {
        "grade": "4", "book_id": "primary_1405_406",
        "subject_id": "science", "release_id": "rel"})
    message = types.SimpleNamespace(
        evidence={"sources": [{"chunk_id": "u1"}]})
    assert RoadmapSuggestionService._resolve_primary_topic(
        None, req, message) == "درس ۵: گرما و ماده"
    # no primary scope / no evidence stays untouched
    assert RoadmapSuggestionService._resolve_primary_topic(
        None, types.SimpleNamespace(), message) is None


def test_is_roadmap_topic_worthy():
    from backend.app.services.primary.topics import is_roadmap_topic_worthy
    for text in ("فارسی ششم", "این چیه", "سلام خوبی؟", "کتابم چیه", "ریاضی چهارم",
                 "ممنون معلم عزیز", "بازی کنیم؟", "تو کی هستی؟", "xyzqwerty"):
        assert is_roadmap_topic_worthy(text) is False, text
    for text in ("درباره چوب تو علوم چی گفته هرچی گفته بگو", "درس ۲ رو توضیح بده",
                 "صفحه ۴۲ تمرین ۲", "شعر ستایش", "مخلوط‌ها در زندگی", "خاک"):
        assert is_roadmap_topic_worthy(text) is True, text
