from types import SimpleNamespace

import pytest

import backend.app.services.roadmap_lesson_service as lesson_module
from backend.app.errors import APIError
from backend.app.services.roadmap_lesson_service import RoadmapLessonService


def _node(version=1):
    return SimpleNamespace(
        id="db-node", node_key="node-1", order=1, header="بنزن",
        description="تعریف بنزن", learning_goal="شناخت بنزن", prerequisites=[],
        estimated_difficulty="easy", content_types_to_retrieve=["concept"],
        rag_task={"retrieval_query": "بنزن", "retrieval_queries": ["بنزن"],
                  "filters": {"subject": "شیمی"}},
        completion_check="بنزن چیست؟", coverage_version=version,
        source_chunk_ids=["a1"], source_scope={"subject": "شیمی"},
    )


def _roadmap():
    return SimpleNamespace(
        id="roadmap-1", role="student", user_request="بنزن را توضیح بده",
        selected_book=None, selected_grade=None,
    )


def _context():
    return {
        "retrieval_status": "sufficient",
        "retrieval_method": "lexical+dense(cosine)+anchored",
        "queries_used": ["بنزن"], "filters_used": {"subject": "شیمی"},
        "coverage_version": 1,
        "chunks": [{
            "chunk_id": "a1", "book": "شیمی ۲", "grade": "11", "subject": "شیمی",
            "chapter": "1", "section_title": "بنزن", "page_start": 10,
            "page_end": 10, "type": "concept", "score": 1.0,
            "text": "بنزن یک هیدروکربن حلقوی است.", "anchored": True,
        }],
    }


def _lesson(status="fully_grounded"):
    insufficient = status == "not_enough_rag_context"
    return {
        "type": "textbook_lesson_from_roadmap_item", "roadmap_item_id": "node-1",
        "title": "بنزن", "student_level": "beginner", "short_intro": "",
        "lesson_steps": [] if insufficient else [{
            "step_number": 1, "header": "تعریف", "explanation": "تعریف کتاب",
            "source_chunk_ids": ["a1"],
        }],
        "sources": [] if insufficient else [{"book": "شیمی ۲", "chunk_id": "a1"}],
        "evidence_map": [] if insufficient else [{
            "lesson_step_number": 1, "supported_by_chunk_ids": ["a1"],
        }],
        "context_status": "insufficient" if insufficient else "sufficient",
        "grounding_status": status,
        "suggested_retrieval_queries": [],
    }


class _Repo:
    def __init__(self):
        self.saved = []

    def get_lesson(self, roadmap_id, node_id):
        return None

    def save_lesson_with_snapshot(self, **kwargs):
        self.saved.append(kwargs)
        return SimpleNamespace(id="lesson-1"), SimpleNamespace(id="snapshot-1")


class _Anchored:
    def __init__(self):
        self.calls = []

    def build(self, roadmap_id, node, top_k=None):
        self.calls.append((roadmap_id, node.id))
        return _context()


class _LegacyRag:
    def retrieve(self, *args, **kwargs):
        raise AssertionError("coverage-v1 lesson must not use unanchored retrieval")


def test_coverage_v1_lesson_uses_anchors_and_saves_lesson_with_snapshot(monkeypatch):
    repo = _Repo()
    anchored = _Anchored()
    monkeypatch.setattr(lesson_module, "generate_lesson", lambda payload: _lesson())

    result = RoadmapLessonService(
        repo, rag=_LegacyRag(), anchored=anchored).generate_for_node(_roadmap(), _node())

    assert anchored.calls == [("roadmap-1", "db-node")]
    assert result["rag_context"]["chunks"][0]["chunk_id"] == "a1"
    assert len(repo.saved) == 1
    assert repo.saved[0]["rag_context"]["chunks"][0]["anchored"] is True


def test_model_insufficient_response_with_valid_anchors_is_not_saved(monkeypatch):
    repo = _Repo()
    monkeypatch.setattr(
        lesson_module, "generate_lesson",
        lambda payload: _lesson("not_enough_rag_context"),
    )

    with pytest.raises(APIError) as exc_info:
        RoadmapLessonService(
            repo, rag=_LegacyRag(), anchored=_Anchored()).generate_for_node(
                _roadmap(), _node())

    assert exc_info.value.status_code == 502
    assert exc_info.value.code == "LESSON_GENERATION_FAILED"
    assert repo.saved == []
