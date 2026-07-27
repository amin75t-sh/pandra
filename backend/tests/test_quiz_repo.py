#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RoadmapItemQuiz model + repo save/get roundtrip on an in-memory sqlite DB."""
from backend.app.database import Base
from backend.app.repositories.roadmap_repository import RoadmapRepository
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool


def _db() -> Session:
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return Session(eng)


def test_save_then_get_quiz_roundtrip():
    db = _db()
    repo = RoadmapRepository(db)
    quiz = {"questions": [{"question": "q", "options": ["1", "2", "3", "4"],
                           "correct_index": 0, "source_chunk_ids": ["c1"]}],
            "context_status": "sufficient", "grounding_status": "fully_grounded",
            "suggested_retrieval_queries": []}
    saved = repo.save_quiz(roadmap_id="r1", node_id="n1", quiz=quiz)
    assert saved.id
    got = repo.get_quiz("r1", "n1")
    assert got is not None
    assert len(got.questions) == 1
    assert got.grounding_status == "fully_grounded"


def test_save_quiz_overwrites_existing():
    db = _db()
    repo = RoadmapRepository(db)
    first = repo.save_quiz(roadmap_id="r1", node_id="n1",
                           quiz={"questions": [], "context_status": "insufficient",
                                 "grounding_status": "not_enough_rag_context"})
    repo.save_quiz(roadmap_id="r1", node_id="n1",
                   quiz={"questions": [{"question": "q", "options": ["1", "2"],
                                        "correct_index": 0, "source_chunk_ids": ["c1"]}],
                         "context_status": "sufficient", "grounding_status": "fully_grounded"},
                   existing=first)
    got = repo.get_quiz("r1", "n1")
    assert len(got.questions) == 1
    assert got.grounding_status == "fully_grounded"
