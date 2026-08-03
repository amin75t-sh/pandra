from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
from backend.app.models.roadmaps import (
    Roadmap,
    RoadmapCoverageSnapshot,
    RoadmapItemLesson,
    RoadmapNode,
    RoadmapRagContextSnapshot,
)
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.schemas.roadmap_coverage import CoverageManifest, EvidenceGroup, SourceAnchor


def _engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine


def _request():
    return SimpleNamespace(
        user_id="user-1",
        session_id="session-1",
        user_request="بنزن را توضیح بده",
        role="student",
        selected_book=None,
        selected_grade=None,
    )


def _manifest():
    anchors = [
        SourceAnchor(
            chunk_id="c-chem2",
            content_hash="hash-2",
            text="بنزن یک هیدروکربن حلقوی است.",
            subject="شیمی",
            book_id="shimi_11",
            book="شیمی ۲",
            grade="11",
            chapter="1",
            section_title="بنزن",
            is_official=True,
            lexical_score=1.0,
            dense_score=0.8,
        ),
        SourceAnchor(
            chunk_id="c-chem3",
            content_hash="hash-3",
            text="مقدار بنزن در سوخت بررسی می‌شود.",
            subject="شیمی",
            book_id="shimi_12",
            book="شیمی ۳",
            grade="12",
            chapter="2",
            section_title="سوخت",
            is_official=True,
            lexical_score=1.0,
            dense_score=0.7,
        ),
    ]
    groups = [
        EvidenceGroup(
            id="evg-definition",
            canonical_topic="بنزن",
            book_id="shimi_11",
            book="شیمی ۲",
            grade="11",
            chapter="1",
            chunk_ids=["c-chem2"],
            coverage_score=1.0,
            coverage_status="supported",
        ),
        EvidenceGroup(
            id="evg-fuel",
            canonical_topic="بنزن",
            book_id="shimi_12",
            book="شیمی ۳",
            grade="12",
            chapter="2",
            chunk_ids=["c-chem3"],
            coverage_score=0.8,
            coverage_status="partial",
        ),
    ]
    return CoverageManifest(
        subject="شیمی",
        requested_topic="بنزن",
        anchors=anchors,
        evidence_groups=groups,
    )


def _structure(nodes=None):
    return {
        "type": "roadmap_structure",
        "user_request": "بنزن را توضیح بده",
        "detected_subject": "شیمی",
        "detected_scope": {"topic": "بنزن"},
        "roadmap_title": "بنزن در کتاب‌های درسی",
        "roadmap_summary": "",
        "level": "beginner",
        "nodes": nodes or [
            {
                "id": "node-1",
                "order": 1,
                "header": "بنزن چیست؟",
                "estimated_difficulty": "easy",
                "evidence_group_ids": ["evg-definition", "evg-fuel"],
                "detail_status": "pending",
            },
        ],
    }


def test_create_evidence_roadmap_round_trips_manifest_and_server_scope():
    engine = _engine()
    with Session(engine) as db:
        repository = RoadmapRepository(db)

        roadmap = repository.create_evidence_roadmap(
            req=_request(),
            structure=_structure(),
            manifest=_manifest(),
        )

        snapshot = repository.get_coverage_snapshot(roadmap.id)
        node = roadmap.nodes[0]
        assert snapshot.manifest_json == _manifest().model_dump(mode="json")
        assert node.canonical_topic == "بنزن"
        assert node.evidence_group_ids == ["evg-definition", "evg-fuel"]
        assert node.source_chunk_ids == ["c-chem2", "c-chem3"]
        assert node.source_scope == {
            "subject": "شیمی",
            "book_ids": ["shimi_11", "shimi_12"],
            "books": ["شیمی ۲", "شیمی ۳"],
            "grades": ["11", "12"],
            "chapters": ["1", "2"],
        }
        assert node.coverage_status == "partial"
        assert node.coverage_version == 1


def test_create_evidence_roadmap_rolls_back_every_record_on_bad_node():
    engine = _engine()
    bad_nodes = [
        {
            "id": "node-1",
            "order": 1,
            "header": "بنزن چیست؟",
            "evidence_group_ids": ["evg-definition"],
        },
        {
            "id": "node-2",
            "order": 2,
            "header": None,
            "evidence_group_ids": ["evg-fuel"],
        },
    ]

    with Session(engine) as db:
        repository = RoadmapRepository(db)
        with pytest.raises(Exception):
            repository.create_evidence_roadmap(
                req=_request(),
                structure=_structure(bad_nodes),
                manifest=_manifest(),
            )

        assert db.scalar(select(func.count()).select_from(Roadmap)) == 0
        assert db.scalar(select(func.count()).select_from(RoadmapNode)) == 0
        assert db.scalar(select(func.count()).select_from(RoadmapCoverageSnapshot)) == 0


def test_unknown_evidence_group_is_rejected_before_commit():
    engine = _engine()
    nodes = [{
        "id": "node-1",
        "order": 1,
        "header": "موضوع ساختگی",
        "evidence_group_ids": ["evg-missing"],
    }]

    with Session(engine) as db:
        with pytest.raises(ValueError, match="unknown evidence group"):
            RoadmapRepository(db).create_evidence_roadmap(
                req=_request(), structure=_structure(nodes), manifest=_manifest())
        assert db.scalar(select(func.count()).select_from(Roadmap)) == 0


def test_lesson_and_rag_snapshot_roll_back_together():
    engine = _engine()
    with Session(engine) as db:
        repository = RoadmapRepository(db)
        roadmap = repository.create_evidence_roadmap(
            req=_request(), structure=_structure(), manifest=_manifest())
        node = roadmap.nodes[0]
        lesson = {
            "title": "بنزن", "student_level": "beginner", "short_intro": "",
            "lesson_steps": [], "sources": [], "evidence_map": [],
            "context_status": "sufficient", "grounding_status": "fully_grounded",
        }
        invalid_context = {
            "retrieval_status": "sufficient", "retrieval_method": None,
            "queries_used": ["بنزن"], "filters_used": {}, "chunks": [],
        }

        with pytest.raises(Exception):
            repository.save_lesson_with_snapshot(
                roadmap_id=roadmap.id, node_id=node.id, lesson=lesson,
                rag_context=invalid_context, store_text=False)

        assert db.scalar(select(func.count()).select_from(RoadmapItemLesson)) == 0
        assert db.scalar(select(func.count()).select_from(RoadmapRagContextSnapshot)) == 0
