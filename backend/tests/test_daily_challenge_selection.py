#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-side helpers the Daily Challenge generator needs from the roadmap and
progress repositories: node/quiz lookup by node id alone (an XpEvent only
carries the node id, not its roadmap id), the learner's most recently
completed-lesson nodes, and their latest not-yet-corrected wrong answer."""
from datetime import date, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth              # noqa: F401
from backend.app.models.roadmaps import Roadmap, RoadmapNode, RoadmapItemQuiz
from backend.app.repositories.roadmap_repository import RoadmapRepository


def _db() -> Session:
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return Session(eng)


def _seed_node_with_quiz(db, *, roadmap_id="r1", node_id="n1"):
    db.add(Roadmap(id=roadmap_id, user_request="x", role="student"))
    db.add(RoadmapNode(id=node_id, roadmap_id=roadmap_id, node_key="k1", order=1, header="h"))
    db.add(RoadmapItemQuiz(roadmap_id=roadmap_id, roadmap_node_id=node_id,
                           questions=[{"question": "q", "options": ["a", "b"],
                                      "correct_index": 0}]))
    db.commit()


def test_get_node_by_id_found_and_missing():
    db = _db()
    _seed_node_with_quiz(db)
    repo = RoadmapRepository(db)
    node = repo.get_node_by_id("n1")
    assert node is not None and node.roadmap_id == "r1"
    assert repo.get_node_by_id("missing") is None


def test_get_quiz_by_node_found_and_missing():
    db = _db()
    _seed_node_with_quiz(db)
    repo = RoadmapRepository(db)
    quiz = repo.get_quiz_by_node("n1")
    assert quiz is not None and len(quiz.questions) == 1
    assert repo.get_quiz_by_node("missing") is None
