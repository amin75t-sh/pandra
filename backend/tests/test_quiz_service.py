#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RoadmapQuizService: grounds the generated quiz against RAG context and saves it."""
import backend.app.services.quiz_service as qs
from backend.app.services.quiz_service import RoadmapQuizService
from backend.app.models.roadmaps import Roadmap, RoadmapNode


class _SavedQuiz:
    id = "q1"

    def __init__(self, quiz):
        self.questions = quiz["questions"]


class _FakeRepo:
    def __init__(self):
        self.saved_quiz = None

    def get_quiz(self, *a, **k):
        return None

    def save_quiz(self, **kw):
        self.saved_quiz = kw["quiz"]
        return _SavedQuiz(kw["quiz"])


class _FakeRag:
    def retrieve(self, *a, **k):
        return {"retrieval_status": "sufficient",
                "chunks": [{"chunk_id": "c1", "text": "…"}]}


def _node():
    return RoadmapNode(id="n1", roadmap_id="r1", node_key="k1", order=1, header="موازنه",
                       rag_task={"filters": {}}, content_types_to_retrieve=[])


def test_generate_for_node_grounds_and_saves(monkeypatch):
    monkeypatch.setattr(qs, "generate_quiz", lambda payload: {
        "type": "roadmap_item_quiz",
        "questions": [{"question": "q", "options": ["1", "2", "3", "4"], "correct_index": 0,
                       "explanation": "", "difficulty": "easy", "source_chunk_ids": ["c1"]}],
        "context_status": "sufficient", "grounding_status": "fully_grounded",
        "suggested_retrieval_queries": []})
    svc = RoadmapQuizService(_FakeRepo(), rag=_FakeRag())
    rm = Roadmap(id="r1", user_request="x", role="student")
    result = svc.generate_for_node(rm, _node())
    assert result["quiz"]["questions"][0]["source_chunk_ids"] == ["c1"]
    assert result["quiz"]["roadmap_item_id"] == "k1"       # pinned to node_key


def test_generate_for_node_raises_on_ungrounded(monkeypatch):
    # model cites a chunk that isn't in the RAG context -> sanitize drops it ->
    # question list empties, which is still schema-valid, so no raise; but a cited
    # unknown id that survives sanitize would raise. Here we assert the ungrounded
    # question is dropped rather than persisted.
    monkeypatch.setattr(qs, "generate_quiz", lambda payload: {
        "type": "roadmap_item_quiz",
        "questions": [{"question": "q", "options": ["1", "2", "3", "4"], "correct_index": 0,
                       "explanation": "", "difficulty": "easy", "source_chunk_ids": ["ZZZ"]}],
        "context_status": "partial", "grounding_status": "partially_grounded",
        "suggested_retrieval_queries": []})
    svc = RoadmapQuizService(_FakeRepo(), rag=_FakeRag())
    rm = Roadmap(id="r1", user_request="x", role="student")
    result = svc.generate_for_node(rm, _node())
    assert result["quiz"]["questions"] == []               # ungrounded question dropped
