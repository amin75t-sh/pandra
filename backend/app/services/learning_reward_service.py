#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bridges validated learning actions to XP awards (spec §7).

The backend — never the client — decides correctness and difficulty: a quiz answer
is graded against the stored `correct_index`, and only then is XP requested from
`ProgressService`. Ownership is checked against the roadmap's user, and every award
is idempotent per action, so replays and self-reported wins can't farm XP.
"""
import logging
from typing import Optional, Dict, Any

from sqlalchemy.orm import Session

from backend.app.errors import not_found, bad_request
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.services.marketing.activity import touch_last_learning
from backend.app.services.progress_service import ProgressService

log = logging.getLogger("learning_reward")

_VALID_DIFFICULTY = {"easy", "medium", "hard"}


class LearningRewardService:
    def __init__(self, db: Session):
        self.db = db
        self.roadmaps = RoadmapRepository(db)
        # Shares the SAME session as the roadmap repo, so the answer attempt and the
        # XP award commit together.
        self.progress = ProgressService(ProgressRepository(db))

    def _owned_roadmap(self, user_id: str, roadmap_id: str):
        rm = self.roadmaps.get_roadmap(roadmap_id)
        if rm is None or (rm.user_id and rm.user_id != user_id):
            # Same opaque 404 the read routes use — don't reveal others' roadmaps.
            raise not_found("ROADMAP_NOT_FOUND", "Roadmap not found.")
        return rm

    # ---- quiz answer -> exercise_correct_* (+ mistake_corrected) ------------
    def submit_quiz_answer(self, user_id: str, roadmap_id: str, node_id: str,
                           question_index: int, selected_index: int,
                           attempt_id: Optional[str] = None) -> Dict[str, Any]:
        self._owned_roadmap(user_id, roadmap_id)
        node = self.roadmaps.get_node(roadmap_id, node_id)
        if node is None:
            raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap item not found.")
        # get_node accepts a node_key too; downstream lookups + idempotency keys must
        # use the resolved, stable node id so a key-based URL grades the same quiz.
        nid = node.id
        quiz = self.roadmaps.get_quiz(roadmap_id, nid)
        if quiz is None:
            raise not_found("QUIZ_NOT_FOUND", "No quiz generated for this item yet.")

        questions = quiz.questions or []
        if not (0 <= question_index < len(questions)):
            raise bad_request("questionIndex out of range",
                              {"code": "QUESTION_INDEX_OUT_OF_RANGE"})
        q = questions[question_index]
        correct_index = int(q.get("correct_index", 0))
        difficulty = q.get("difficulty", "medium")
        if difficulty not in _VALID_DIFFICULTY:
            difficulty = "medium"
        correct = (selected_index == correct_index)

        # A correction requires a PRIOR wrong answer, checked before we record this one.
        had_prior_incorrect = self.progress.repo.has_prior_incorrect_attempt(
            user_id, nid, question_index)
        self.progress.repo.add_quiz_attempt(
            user_id=user_id, node_id=nid, question_index=question_index,
            selected_index=selected_index, is_correct=correct)
        # Answering, right or wrong, is a learning day for win-back purposes.
        touch_last_learning(self.db, user_id)

        awards = []
        if correct:
            awards.append(self.progress.award(
                user_id, event_type=f"exercise_correct_{difficulty}",
                idempotency_key=f"quiz:{nid}:{question_index}:correct",
                attempt_id=attempt_id, source_entity_type="quiz_question",
                source_entity_id=nid,
                metadata={"difficulty": difficulty, "questionIndex": question_index}))
            if had_prior_incorrect:
                awards.append(self.progress.award(
                    user_id, event_type="mistake_corrected",
                    idempotency_key=f"quiz:{nid}:{question_index}:corrected",
                    attempt_id=attempt_id, source_entity_type="quiz_question",
                    source_entity_id=nid,
                    metadata={"questionIndex": question_index}))
        else:
            # No XP on a wrong answer; still commit the recorded attempt.
            self.progress.repo.commit()

        return {
            "correct": correct,
            "correctIndex": correct_index,
            "explanation": q.get("explanation") if correct else None,
            "awards": awards,
        }

    # ---- lesson/node completion -> lesson_completed -------------------------
    def complete_lesson(self, user_id: str, roadmap_id: str, node_id: str) -> Dict[str, Any]:
        self._owned_roadmap(user_id, roadmap_id)
        node = self.roadmaps.get_node(roadmap_id, node_id)
        if node is None:
            raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap item not found.")
        nid = node.id
        # Completion is only meaningful once a lesson exists for the node.
        if self.roadmaps.get_lesson(roadmap_id, nid) is None:
            raise not_found("LESSON_NOT_FOUND", "No lesson generated for this item yet.")

        award = self.progress.award(
            user_id, event_type="lesson_completed",
            idempotency_key=f"lesson:{nid}:completed",
            lesson_id=nid, source_entity_type="roadmap_node", source_entity_id=nid)
        return {"completed": True, "awards": [award]}
