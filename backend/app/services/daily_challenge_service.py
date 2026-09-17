#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Daily Challenge generation, retrieval and grading (spec:
docs/superpowers/specs/2026-09-17-daily-challenge-design.md).

Kept fully separate from the XP/Level system's own files — this service only
CONSUMES ProgressService (for the reward) and ProgressRepository/RoadmapRepository
(for read access); it never modifies them.
"""
import random
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.errors import not_found, bad_request
from backend.app.models.daily_challenge import DailyChallenge
from backend.app.repositories.daily_challenge_repository import DailyChallengeRepository
from backend.app.repositories.progress_repository import ProgressRepository
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.services.progress_service import ProgressService

RECENT_COUNT = 2
TOTAL_QUESTIONS = 3
# Generous enough that "most recently completed lessons" rarely runs dry before
# a usable (quizzed) node is found, without scanning the whole ledger.
CANDIDATE_POOL_SIZE = 8


class DailyChallengeService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = DailyChallengeRepository(db)
        self.roadmaps = RoadmapRepository(db)
        self.progress_repo = ProgressRepository(db)
        self.progress_service = ProgressService(self.progress_repo)
        self.tz = ZoneInfo(settings.XP_TIMEZONE)

    def local_today(self) -> date:
        return datetime.now(timezone.utc).astimezone(self.tz).date()

    # ---- generation -----------------------------------------------------------
    def generate_for_user(self, user_id: str, target_date: date) -> Optional[DailyChallenge]:
        existing = self.repo.get_for_date(user_id, target_date)
        if existing is not None:
            return existing
        return self._generate_new_for_user(user_id, target_date)

    def _generate_new_for_user(self, user_id: str, target_date: date) -> Optional[DailyChallenge]:
        """Same as `generate_for_user` but assumes the caller has already
        confirmed no challenge exists for this user/date -- skips the redundant
        existence check so batch generation doesn't query it twice per user."""
        items = self._select_items(user_id, target_date)
        if len(items) < TOTAL_QUESTIONS:
            return None
        return self.repo.create(user_id=user_id, challenge_date=target_date, items=items)

    def generate_for_all_users(self, target_date: date) -> Dict[str, Any]:
        created = 0
        already_existed = 0
        skipped = 0
        for user_id in self.repo.list_active_user_ids():
            if self.repo.get_for_date(user_id, target_date) is not None:
                already_existed += 1
                continue
            result = self._generate_new_for_user(user_id, target_date)
            if result is not None:
                created += 1
            else:
                skipped += 1
        return {"challengeDate": target_date.isoformat(), "createdCount": created,
                "alreadyExistedCount": already_existed, "skippedCount": skipped}

    def _select_items(self, user_id: str, target_date: date) -> List[Dict[str, Any]]:
        rng = random.Random(f"{user_id}:{target_date.isoformat()}")
        candidate_node_ids = self.progress_repo.recent_completed_lesson_node_ids(
            user_id, limit=CANDIDATE_POOL_SIZE)

        items: List[Dict[str, Any]] = []
        # (nodeId, questionIndex) claimed by the weak-topic item, if any -- the
        # recent fill must never reuse this exact pair on the same node.
        reserved_pair = None

        weak = self.progress_repo.find_uncorrected_mistake(user_id)
        if weak is not None:
            node_id, question_index = weak
            node = self.roadmaps.get_node_by_id(node_id)
            quiz = self.roadmaps.get_quiz_by_node(node_id)
            if (node is not None and quiz is not None and quiz.questions
                    and 0 <= question_index < len(quiz.questions)):
                items.append({"roadmapId": node.roadmap_id, "nodeId": node_id,
                              "questionIndex": question_index, "source": "weak_topic"})
                reserved_pair = (node_id, question_index)

        def add_next_recent() -> bool:
            used_node_ids = {i["nodeId"] for i in items if i["source"] == "recent"}
            for node_id in candidate_node_ids:
                if node_id in used_node_ids:
                    continue
                node = self.roadmaps.get_node_by_id(node_id)
                quiz = self.roadmaps.get_quiz_by_node(node_id)
                if node is None or quiz is None or not quiz.questions:
                    continue
                available_indices = list(range(len(quiz.questions)))
                if reserved_pair is not None and reserved_pair[0] == node_id:
                    available_indices = [i for i in available_indices if i != reserved_pair[1]]
                if not available_indices:
                    continue
                question_index = rng.choice(available_indices)
                items.append({"roadmapId": node.roadmap_id, "nodeId": node_id,
                              "questionIndex": question_index, "source": "recent"})
                return True
            return False

        target_recent_count = RECENT_COUNT if reserved_pair is not None else TOTAL_QUESTIONS
        while (len([i for i in items if i["source"] == "recent"]) < target_recent_count
               and add_next_recent()):
            pass

        return items

    # ---- retrieval --------------------------------------------------------
    def get_today(self, user_id: str) -> Dict[str, Any]:
        challenge = self.repo.get_for_date(user_id, self.local_today())
        if challenge is None:
            return {"available": False}
        return self._challenge_payload(challenge)

    def _challenge_payload(self, challenge: DailyChallenge) -> Dict[str, Any]:
        items_out = []
        for position, item in enumerate(challenge.items):
            quiz = self.roadmaps.get_quiz_by_node(item["nodeId"])
            questions = (quiz.questions or []) if quiz else []
            idx = item["questionIndex"]
            question = questions[idx] if 0 <= idx < len(questions) else {}
            answer = (challenge.answers or {}).get(str(position))
            items_out.append({
                "position": position,
                "question": question.get("question", ""),
                "options": question.get("options", []),
                "source": item["source"],
                "answered": answer is not None,
                "selectedIndex": answer["selectedIndex"] if answer else None,
                "correct": answer["correct"] if answer else None,
            })
        return {"available": True, "id": challenge.id, "items": items_out,
                "completed": challenge.completed_at is not None}

    # ---- grading ------------------------------------------------------------
    def submit_answer(self, user_id: str, challenge_id: str, *, position: int,
                      selected_index: int) -> Dict[str, Any]:
        challenge = self.repo.get_owned(challenge_id, user_id)
        if challenge is None:
            raise not_found("DAILY_CHALLENGE_NOT_FOUND", "چالش روزانه پیدا نشد.")
        if not (0 <= position < len(challenge.items)):
            raise bad_request("موقعیت سؤال نامعتبر است.", {"code": "INVALID_POSITION"})
        answers = dict(challenge.answers or {})
        if str(position) in answers:
            raise bad_request("به این سؤال قبلاً پاسخ داده شده است.",
                              {"code": "POSITION_ALREADY_ANSWERED"})

        item = challenge.items[position]
        quiz = self.roadmaps.get_quiz_by_node(item["nodeId"])
        if quiz is None or not (0 <= item["questionIndex"] < len(quiz.questions)):
            raise not_found("QUIZ_NOT_FOUND", "کوییز مربوط به این سؤال پیدا نشد.")
        question = quiz.questions[item["questionIndex"]]
        correct_index = int(question.get("correct_index", 0))
        correct = selected_index == correct_index

        self.progress_repo.add_quiz_attempt(
            user_id=user_id, node_id=item["nodeId"], question_index=item["questionIndex"],
            selected_index=selected_index, is_correct=correct)

        answers[str(position)] = {"selectedIndex": selected_index, "correct": correct,
                                  "answeredAt": datetime.now(timezone.utc).isoformat()}
        challenge.answers = answers

        awards = []
        just_completed = len(answers) == len(challenge.items) and challenge.completed_at is None
        if just_completed:
            challenge.completed_at = datetime.now(timezone.utc)
            award = self.progress_service.award(
                user_id, event_type="daily_challenge_completed",
                idempotency_key=f"daily_challenge:{challenge.id}:completed",
                source_entity_type="daily_challenge", source_entity_id=challenge.id)
            awards.append(award)

        self.repo.commit()
        return {"position": position, "correct": correct, "correctIndex": correct_index,
                "explanation": question.get("explanation"),
                "completed": challenge.completed_at is not None, "awards": awards}
