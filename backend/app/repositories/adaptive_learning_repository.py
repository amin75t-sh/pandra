#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ownership-scoped persistence for the AdaptiveLearning module."""
from typing import Optional
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.models.adaptive_learning import (
    LearningSession, RoadmapVersion, AdaptiveRoadmapNode, DiagnosticAttempt,
    SkillMastery, MasteryEvidence)
from backend.app.schemas.adaptive_learning import CreateSessionRequest, EvidenceKind
from backend.app.services.mastery_service import MasteryState


def _kind_value(kind: EvidenceKind) -> str:
    """EvidenceKind is a str Enum; persist the plain value ("diagnostic"), not
    the member's repr, so a fresh read compares equal to the literal string."""
    return kind.value if isinstance(kind, EvidenceKind) else str(kind)


class VersionConflict(Exception):
    """Raised when an activate/apply call's expected_version no longer
    matches the session — someone else changed the roadmap first."""


class AdaptiveLearningRepository:
    def __init__(self, db: Session):
        self.db = db

    # ---- sessions -------------------------------------------------------
    def create_session(self, user_id: str, request: CreateSessionRequest) -> LearningSession:
        session = LearningSession(
            user_id=user_id, book_id=request.book_id, chapter_id=request.chapter_id,
            topic_id=request.topic_id, goal=request.goal,
            time_budget_minutes=request.time_budget_minutes,
            target_date=request.target_date, declared_level=request.declared_level,
            status="draft",
        )
        self.db.add(session)
        self.db.commit()
        self.db.refresh(session)
        return session

    def get_owned_session(self, session_id: str, user_id: str) -> Optional[LearningSession]:
        stmt = select(LearningSession).where(
            LearningSession.id == session_id, LearningSession.user_id == user_id)
        return self.db.scalars(stmt).first()

    def set_status(self, session: LearningSession, status: str) -> LearningSession:
        session.status = status
        self.db.commit()
        self.db.refresh(session)
        return session

    # ---- diagnostic ---------------------------------------------------------
    def create_diagnostic_attempt(self, session_id: str, questions: list[dict]) -> DiagnosticAttempt:
        attempt = DiagnosticAttempt(session_id=session_id, questions=questions,
                                    status="in_progress")
        self.db.add(attempt)
        self.db.commit()
        self.db.refresh(attempt)
        return attempt

    def get_latest_diagnostic_attempt(self, session_id: str) -> Optional[DiagnosticAttempt]:
        stmt = (select(DiagnosticAttempt)
                .where(DiagnosticAttempt.session_id == session_id)
                .order_by(DiagnosticAttempt.created_at.desc()))
        return self.db.scalars(stmt).first()

    def save_diagnostic_attempt(self, attempt: DiagnosticAttempt) -> DiagnosticAttempt:
        self.db.commit()
        self.db.refresh(attempt)
        return attempt

    # ---- mastery --------------------------------------------------------
    def get_mastery_state(self, session_id: str, skill_id: str) -> MasteryState:
        stmt = select(SkillMastery).where(SkillMastery.session_id == session_id,
                                          SkillMastery.skill_id == skill_id)
        row = self.db.scalars(stmt).first()
        if row is None:
            return MasteryState(0.0, 0.0, 0)
        return MasteryState(row.score, row.confidence, row.evidence_count)

    def save_mastery_state(self, session_id: str, skill_id: str,
                           state: MasteryState) -> SkillMastery:
        stmt = select(SkillMastery).where(SkillMastery.session_id == session_id,
                                          SkillMastery.skill_id == skill_id)
        row = self.db.scalars(stmt).first()
        if row is None:
            row = SkillMastery(session_id=session_id, skill_id=skill_id)
            self.db.add(row)
        row.score = state.score
        row.confidence = state.confidence
        row.evidence_count = state.evidence_count
        self.db.commit()
        self.db.refresh(row)
        return row

    def add_mastery_evidence(self, session_id: str, skill_id: str, kind: EvidenceKind,
                             result_percent: float) -> MasteryEvidence:
        evidence = MasteryEvidence(session_id=session_id, skill_id=skill_id,
                                   kind=_kind_value(kind), result_percent=result_percent)
        self.db.add(evidence)
        self.db.commit()
        self.db.refresh(evidence)
        return evidence

    # ---- roadmap versions -------------------------------------------------
    def create_roadmap_version(self, session_id: str, nodes: list[dict],
                               source: str) -> RoadmapVersion:
        """Persist a new, inactive roadmap version. `nodes` are plain dicts
        (already validated by the roadmap service) with node_key/order/
        skill_ids/learning_objective/node_type/estimated_minutes/
        prerequisites/mastery_target/source_chunk_ids."""
        last = self.db.scalar(
            select(RoadmapVersion).where(RoadmapVersion.session_id == session_id)
            .order_by(RoadmapVersion.version.desc()))
        next_version = (last.version + 1) if last else 1
        total_minutes = sum(int(n.get("estimated_minutes", 0)) for n in nodes)
        rv = RoadmapVersion(session_id=session_id, version=next_version, source=source,
                            status="preview", total_minutes=total_minutes)
        self.db.add(rv)
        self.db.flush()  # assign rv.id
        for i, n in enumerate(nodes):
            self.db.add(AdaptiveRoadmapNode(
                roadmap_version_id=rv.id,
                node_key=n.get("node_key") or f"node_{i + 1}",
                order=n.get("order", i + 1),
                skill_ids=n.get("skill_ids", []),
                learning_objective=n.get("learning_objective", ""),
                node_type=n.get("node_type", "learn"),
                estimated_minutes=n.get("estimated_minutes", 0),
                prerequisites=n.get("prerequisites", []),
                mastery_target=n.get("mastery_target", 70),
                source_chunk_ids=n.get("source_chunk_ids", []),
                status=n.get("status", "locked"),
            ))
        self.db.commit()
        self.db.refresh(rv)
        return rv

    def get_owned_roadmap_version(self, version_id: str, user_id: str) -> Optional[RoadmapVersion]:
        # explicit onclause: RoadmapVersion.session_id and
        # LearningSession.current_roadmap_version_id are two distinct FK paths
        # between these tables, so an implicit .join() is ambiguous.
        stmt = (select(RoadmapVersion)
                .join(LearningSession, RoadmapVersion.session_id == LearningSession.id)
                .where(RoadmapVersion.id == version_id, LearningSession.user_id == user_id))
        return self.db.scalars(stmt).first()

    def get_latest_preview_version(self, session_id: str) -> Optional[RoadmapVersion]:
        stmt = (select(RoadmapVersion)
                .where(RoadmapVersion.session_id == session_id, RoadmapVersion.status == "preview")
                .order_by(RoadmapVersion.version.desc()))
        return self.db.scalars(stmt).first()

    def get_nodes(self, roadmap_version_id: str) -> list[AdaptiveRoadmapNode]:
        stmt = (select(AdaptiveRoadmapNode)
                .where(AdaptiveRoadmapNode.roadmap_version_id == roadmap_version_id)
                .order_by(AdaptiveRoadmapNode.order))
        return list(self.db.scalars(stmt).all())

    def activate_roadmap(self, session_id: str, version_id: str,
                         expected_version: int) -> RoadmapVersion:
        """Atomically point the session at `version_id`, guarded by an
        optimistic-concurrency check on `roadmap_version`. Raises
        VersionConflict if the session moved since the caller last read it."""
        result = self.db.execute(
            update(LearningSession)
            .where(LearningSession.id == session_id,
                   LearningSession.roadmap_version == expected_version)
            .values(current_roadmap_version_id=version_id,
                    roadmap_version=expected_version + 1, status="active"))
        if result.rowcount == 0:
            self.db.rollback()
            raise VersionConflict(
                f"session {session_id} is not at expected_version {expected_version}")
        self.db.execute(
            update(RoadmapVersion)
            .where(RoadmapVersion.session_id == session_id, RoadmapVersion.id != version_id,
                   RoadmapVersion.status == "active")
            .values(status="archived"))
        self.db.execute(
            update(RoadmapVersion).where(RoadmapVersion.id == version_id)
            .values(status="active"))
        self.db.commit()
        version = self.db.get(RoadmapVersion, version_id)
        self.db.refresh(version)
        return version
