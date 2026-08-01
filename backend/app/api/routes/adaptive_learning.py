#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the AdaptiveLearning module: /api/adaptive-sessions.

Every route requires auth; every lookup is ownership-scoped (a stranger's
session/node/lesson id 404s exactly like a missing one — see
docs/plans/adaptive-topic-learning/04-backend-architecture.md)."""
import logging
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.api.routes.auth import get_current_user
from backend.app.errors import conflict, not_found
from backend.app.models.adaptive_learning import AdaptiveRoadmapNode, LearningSession, RoadmapVersion
from backend.app.repositories.adaptive_learning_repository import (
    AdaptiveLearningRepository, VersionConflict)
from backend.app.schemas.adaptive_learning import (
    ActivateRoadmapRequest, CreateSessionRequest, DiagnosticResponse,
    DiagnosticResultResponse, DiagnosticSkipRequest, DiagnosticSubmitRequest,
    RoadmapNodeOut, RoadmapVersionResponse, SessionResponse)
from backend.app.services.adaptive_learning_service import AdaptiveLearningService
from backend.app.services.adaptive_roadmap_service import AdaptiveRoadmapService
from backend.app.services.diagnostic_service import DiagnosticService

log = logging.getLogger("adaptive_learning")
router = APIRouter(prefix="/api/adaptive-sessions", tags=["adaptive-learning"],
                   dependencies=[Depends(get_current_user)])


def _session_resp(s: LearningSession) -> SessionResponse:
    return SessionResponse(
        id=s.id, book_id=s.book_id, chapter_id=s.chapter_id, topic_id=s.topic_id,
        goal=s.goal, time_budget_minutes=s.time_budget_minutes, target_date=s.target_date,
        declared_level=s.declared_level, status=s.status,
        current_roadmap_version_id=s.current_roadmap_version_id,
        roadmap_version=s.roadmap_version, created_at=s.created_at)


def _owned_session_or_404(repo: AdaptiveLearningRepository, session_id: str,
                          user_id: str) -> LearningSession:
    session = repo.get_owned_session(session_id, user_id)
    if session is None:
        raise not_found("SESSION_NOT_FOUND", "Learning session not found.")
    return session


def _node_out(n: AdaptiveRoadmapNode) -> RoadmapNodeOut:
    return RoadmapNodeOut(id=n.id, node_key=n.node_key, order=n.order, skill_ids=n.skill_ids,
                          learning_objective=n.learning_objective, node_type=n.node_type,
                          estimated_minutes=n.estimated_minutes, prerequisites=n.prerequisites,
                          mastery_target=n.mastery_target, status=n.status)


def _roadmap_version_resp(repo: AdaptiveLearningRepository,
                          version: RoadmapVersion) -> RoadmapVersionResponse:
    nodes = repo.get_nodes(version.id)
    return RoadmapVersionResponse(id=version.id, session_id=version.session_id,
                                  version=version.version, source=version.source,
                                  status=version.status, total_minutes=version.total_minutes,
                                  nodes=[_node_out(n) for n in nodes])


@router.post("", response_model=SessionResponse, status_code=201)
def create_session(req: CreateSessionRequest, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    svc = AdaptiveLearningService(AdaptiveLearningRepository(db))
    session = svc.create_session(user.id, req)
    log.info("adaptive_session_created id=%s user=%s topic=%s", session.id, user.id,
             session.topic_id)
    return _session_resp(session)


@router.get("/{session_id}", response_model=SessionResponse)
def get_session(session_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    return _session_resp(session)


@router.post("/{session_id}/diagnostic/start", response_model=DiagnosticResponse)
def start_diagnostic(session_id: str, db: Session = Depends(get_db),
                     user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    return DiagnosticService(repo).start(session)


@router.post("/{session_id}/diagnostic/submit", response_model=DiagnosticResultResponse)
def submit_diagnostic(session_id: str, req: DiagnosticSubmitRequest,
                      db: Session = Depends(get_db), user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    return DiagnosticService(repo).submit(session, req.answers)


@router.post("/{session_id}/diagnostic/skip", response_model=SessionResponse)
def skip_diagnostic(session_id: str, req: DiagnosticSkipRequest,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    svc = AdaptiveLearningService(repo)
    updated = svc.skip_diagnostic(session, req.declared_level)
    return _session_resp(updated)


@router.post("/{session_id}/roadmap/generate", response_model=RoadmapVersionResponse)
def generate_roadmap(session_id: str, db: Session = Depends(get_db),
                     user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    version = AdaptiveRoadmapService(repo).generate_version(session)
    repo.set_status(session, "roadmap_review")
    log.info("adaptive_roadmap_generated session=%s version=%s nodes=%d",
             session.id, version.version, len(repo.get_nodes(version.id)))
    return _roadmap_version_resp(repo, version)


@router.get("/{session_id}/roadmap/preview", response_model=RoadmapVersionResponse)
def preview_roadmap(session_id: str, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    version = repo.get_latest_preview_version(session.id)
    if version is None:
        raise not_found("ROADMAP_VERSION_NOT_FOUND", "No roadmap preview for this session.")
    return _roadmap_version_resp(repo, version)


@router.post("/{session_id}/roadmap/activate", response_model=RoadmapVersionResponse)
def activate_roadmap(session_id: str, req: ActivateRoadmapRequest,
                     db: Session = Depends(get_db), user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    version = repo.get_owned_roadmap_version(req.version_id, user.id)
    if version is None or version.session_id != session.id:
        raise not_found("ROADMAP_VERSION_NOT_FOUND", "Roadmap version not found.")
    try:
        activated = repo.activate_roadmap(session.id, req.version_id, req.expected_version)
    except VersionConflict as e:
        raise conflict("ROADMAP_VERSION_CONFLICT", str(e))
    log.info("adaptive_roadmap_activated session=%s version=%s", session.id, activated.version)
    return _roadmap_version_resp(repo, activated)
