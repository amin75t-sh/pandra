from types import SimpleNamespace

import pytest

from backend.app.errors import APIError
from backend.app.schemas.roadmap_coverage import CoverageManifest, EvidenceGroup, SourceAnchor
from backend.app.services.anchored_lesson_context_service import AnchoredLessonContextService


def _manifest():
    return CoverageManifest(
        subject="شیمی", requested_topic="بنزن",
        anchors=[
            SourceAnchor(
                chunk_id="a1", content_hash="h1", text="تعریف بنزن",
                subject="شیمی", book_id="shimi_11", book="شیمی ۲",
                grade="11", chapter="1", section_title="بنزن",
                lexical_score=1.0, dense_score=0.8,
            ),
            SourceAnchor(
                chunk_id="a2", content_hash="h2", text="بنزن در سوخت",
                subject="شیمی", book_id="shimi_12", book="شیمی ۳",
                grade="12", chapter="2", section_title="سوخت",
                lexical_score=1.0, dense_score=0.7,
            ),
        ],
        evidence_groups=[EvidenceGroup(
            id="evg", canonical_topic="بنزن", book_id="shimi_11", book="شیمی ۲",
            chunk_ids=["a1", "a2"], coverage_score=1.0,
            coverage_status="supported",
        )],
    )


class _Repo:
    def __init__(self, manifest):
        self.snapshot = SimpleNamespace(manifest_json=manifest.model_dump(mode="json"))

    def get_coverage_snapshot(self, roadmap_id):
        return self.snapshot


class _Secondary:
    def retrieve(self, rag_task, content_types=None, top_k=None):
        return {
            "chunks": [
                {"chunk_id": "a1", "text": "duplicate", "subject": "شیمی",
                 "canonical_book_id": "shimi_11", "is_official": True, "score": 0.99},
                {"chunk_id": "extra", "text": "توضیح تکمیلی", "subject": "شیمی",
                 "canonical_book_id": "shimi_11", "is_official": True, "score": 0.6},
                {"chunk_id": "physics", "text": "نامرتبط", "subject": "فیزیک",
                 "canonical_book_id": "fizik_11", "is_official": True, "score": 0.95},
                {"chunk_id": "note", "text": "یادداشت", "subject": "شیمی",
                 "canonical_book_id": "shimi_11", "is_official": False, "score": 0.9},
            ],
        }


def _node(source_ids=None):
    return SimpleNamespace(
        source_chunk_ids=source_ids or ["a2", "a1"],
        source_scope={"subject": "شیمی", "book_ids": ["shimi_11", "shimi_12"]},
        coverage_status="supported", coverage_version=1,
        rag_task={"retrieval_query": "بنزن", "retrieval_queries": ["بنزن"],
                  "filters": {"subject": "شیمی"}},
        content_types_to_retrieve=["concept"],
    )


def test_anchors_stay_first_in_node_order_and_secondary_only_appends_in_scope():
    service = AnchoredLessonContextService(_Repo(_manifest()), secondary_rag=_Secondary())

    context = service.build("roadmap-1", _node())

    assert [chunk["chunk_id"] for chunk in context["chunks"]] == ["a2", "a1", "extra"]
    assert [chunk["anchored"] for chunk in context["chunks"]] == [True, True, False]
    assert context["retrieval_status"] == "sufficient"
    assert context["coverage_version"] == 1


def test_missing_persisted_anchor_is_a_source_error_not_fresh_retrieval():
    service = AnchoredLessonContextService(_Repo(_manifest()), secondary_rag=_Secondary())

    with pytest.raises(APIError) as exc_info:
        service.build("roadmap-1", _node(["missing"]))

    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "ROADMAP_SOURCE_UNAVAILABLE"
