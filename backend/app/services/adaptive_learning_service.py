#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Top-level orchestration for the AdaptiveLearning session state machine:

draft -> diagnostic -> roadmap_generating -> roadmap_review -> active ->
assessment -> adaptation_review -> completed (action_required on error).

Thin by design: each state transition delegates to the service that owns
that slice (diagnostic, roadmap, lesson, adaptation); this class only knows
the session-level bookkeeping shared by all of them.
"""
from typing import Optional

from backend.app.models.adaptive_learning import LearningSession
from backend.app.repositories.adaptive_learning_repository import AdaptiveLearningRepository
from backend.app.schemas.adaptive_learning import CreateSessionRequest, DeclaredLevel


class AdaptiveLearningService:
    def __init__(self, repo: AdaptiveLearningRepository):
        self.repo = repo

    def create_session(self, user_id: str, request: CreateSessionRequest,
                       primary_scope: Optional[dict] = None) -> LearningSession:
        return self.repo.create_session(user_id, request, primary_scope=primary_scope)

    def get_owned_session(self, session_id: str, user_id: str) -> Optional[LearningSession]:
        return self.repo.get_owned_session(session_id, user_id)

    def skip_diagnostic(self, session: LearningSession,
                        declared_level: DeclaredLevel) -> LearningSession:
        session.declared_level = declared_level
        self.repo.db.commit()
        return self.repo.set_status(session, "roadmap_generating")
