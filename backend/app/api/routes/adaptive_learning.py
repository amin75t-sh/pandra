#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the AdaptiveLearning module: /api/adaptive-sessions.

Every route requires auth; every lookup is ownership-scoped (a stranger's
session/node/lesson id 404s exactly like a missing one — see
docs/plans/adaptive-topic-learning/04-backend-architecture.md)."""
import asyncio
import json
import logging
from typing import Optional
from uuid import uuid4
from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.app.config import settings
from backend.app.database import get_db
from backend.app.api.routes.auth import get_current_user
from backend.app.api.routes.billing_gate import entitlements, gate
from backend.app.errors import APIError, conflict, forbidden, not_found
from backend.app.models.adaptive_learning import AdaptiveRoadmapNode, LearningSession, RoadmapVersion
from backend.app.repositories.adaptive_learning_repository import (
    AdaptiveLearningRepository, VersionConflict)
from backend.app.schemas.adaptive_learning import (
    ActivateRoadmapRequest, AdaptationOperationOut, AdaptationProposalResponse,
    ApplyProposalRequest, AttemptResultResponse, CreateSessionRequest, DiagnosticResponse,
    DiagnosticResultResponse, DiagnosticSkipRequest, DiagnosticSubmitRequest,
    GenerationJobResponse, LessonStageOut, LessonVersionResponse, MasteryEvidenceOut,
    RoadmapNodeOut, RoadmapVersionResponse, SessionResponse, SourcePackEntry,
    StageTransitionResponse, SubmitAttemptRequest)
from backend.app.services.adaptation_service import AdaptationService, InvalidSelection, NoActiveRoadmap
from backend.app.services.adaptive_learning_service import AdaptiveLearningService
from backend.app.services.adaptive_lesson_service import AdaptiveLessonService
from backend.app.services.adaptive_metrics import metrics
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.billing import features as billing_features
from backend.app.services.diagnostic_service import DiagnosticService
from backend.app.services.generation_queue import GenerationQueue
from backend.app.services.primary.access import primary_grade_of
from backend.app.services.primary.learning import PrimaryLearning
from ai.rag.roadmap_planner import PlannerOutputError

log = logging.getLogger("adaptive_learning")


def require_adaptive_learning_enabled() -> None:
    """The public gate: every route in this module (and /api/catalog, which
    exists only to serve this module's wizard) 404s while the feature is off,
    so a disabled feature is indistinguishable from a not-yet-built one."""
    if not settings.ADAPTIVE_LEARNING_ENABLED:
        raise not_found("ADAPTIVE_LEARNING_DISABLED", "This feature is not enabled.")


router = APIRouter(prefix="/api/adaptive-sessions", tags=["adaptive-learning"],
                   dependencies=[Depends(get_current_user), Depends(require_adaptive_learning_enabled)])
jobs_router = APIRouter(prefix="/api/generation-jobs", tags=["adaptive-learning"],
                        dependencies=[Depends(get_current_user), Depends(require_adaptive_learning_enabled)])

# terminal states: the job status endpoint/SSE stream stops polling once here
_TERMINAL_JOB_STATUSES = ("succeeded", "failed")
_JOB_POLL_SECONDS = 0.5
_JOB_MAX_POLLS = 40  # ~20s cap so a stuck job can't hold a connection forever


def _session_resp(s: LearningSession) -> SessionResponse:
    return SessionResponse(
        id=s.id, book_id=s.book_id, chapter_id=s.chapter_id, topic_id=s.topic_id,
        goal=s.goal, time_budget_minutes=s.time_budget_minutes, target_date=s.target_date,
        declared_level=s.declared_level, status=s.status,
        current_roadmap_version_id=s.current_roadmap_version_id,
        roadmap_version=s.roadmap_version, created_at=s.created_at)


def _primary_session_guard(user, session: LearningSession) -> None:
    """Validate a primary session's scope before any reservation/work."""
    if primary_grade_of(user) is not None or getattr(session, "primary_scope", None):
        PrimaryLearning(user=user).validate_session(user, session)


def _owned_session_or_404(repo: AdaptiveLearningRepository, session_id: str,
                          user_id: str) -> LearningSession:
    session = repo.get_owned_session(session_id, user_id)
    if session is None:
        raise not_found("SESSION_NOT_FOUND", "Learning session not found.")
    return session


def _node_out(n: AdaptiveRoadmapNode) -> RoadmapNodeOut:
    return RoadmapNodeOut(id=n.id, node_key=n.node_key, order=n.order, skill_ids=n.skill_ids,
                          target_skill_id=n.target_skill_id or n.node_key,
                          prerequisite_skill_ids=n.prerequisite_skill_ids or [],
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


def _generation_queue(request: Request, db: Session = Depends(get_db)) -> GenerationQueue:
    """`app.state.rq_queue` is a real rq.Queue only when ADAPTIVE_LEARNING_ENABLED
    is set at startup (see main.py's lifespan) — otherwise None, so enqueue()
    still creates the durable GenerationJob row but never touches Redis."""
    rq_queue = getattr(request.app.state, "rq_queue", None)
    return GenerationQueue(db, rq_queue=rq_queue)


@router.post("", response_model=SessionResponse, status_code=201)
def create_session(req: CreateSessionRequest, db: Session = Depends(get_db),
                   user=Depends(gate(billing_features.ADAPTIVE_GENERATE))):
    if (settings.ADAPTIVE_ALLOWED_TOPIC_IDS
            and req.topic_id not in settings.ADAPTIVE_ALLOWED_TOPIC_IDS):
        raise forbidden("TOPIC_NOT_IN_ROLLOUT", "This topic isn't available yet.")
    primary_scope = None
    if primary_grade_of(user) is not None:
        scope = PrimaryLearning(user=user).scope_for_request(user, req)
        primary_scope = scope.to_dict()
    elif str(req.book_id or "").startswith("primary_1405_"):
        raise forbidden("PRIMARY_NOT_SUPPORTED",
                        "این کتاب فقط برای حساب‌های دبستان در دسترس است.")
    svc = AdaptiveLearningService(AdaptiveLearningRepository(db))
    session = svc.create_session(user.id, req, primary_scope=primary_scope)
    log.info("adaptive_session_created id=%s user=%s topic=%s", session.id, user.id,
             session.topic_id)
    metrics.emit("session_created", session_id=session.id, topic_id=session.topic_id,
                 goal=session.goal, time_budget_minutes=session.time_budget_minutes)
    return _session_resp(session)


@router.get("", response_model=list[SessionResponse])
def list_sessions(db: Session = Depends(get_db), user=Depends(get_current_user)):
    """All of the caller's sessions, newest first — lets `/app/roadmap` show a
    session while its roadmap is still generating instead of showing nothing
    until it's activated into the (separate) Roadmap module's tables."""
    repo = AdaptiveLearningRepository(db)
    return [_session_resp(s) for s in repo.list_sessions_for_user(user.id)]


@router.get("/{session_id}", response_model=SessionResponse)
def get_session(session_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    return _session_resp(session)


@router.post("/{session_id}/diagnostic/start", response_model=DiagnosticResponse)
def start_diagnostic(session_id: str, db: Session = Depends(get_db),
                     user=Depends(gate(billing_features.ADAPTIVE_GENERATE)),
                     billing: EntitlementService = Depends(entitlements)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    _primary_session_guard(user, session)
    # Charged before generating and refunded on failure (see
    # EntitlementService.reserve): charging after let a refused charge keep
    # the diagnostic it had just generated, which the next call then hands
    # back for free. The idempotency guard inside DiagnosticService.start
    # makes re-opening an already-generated diagnostic free: `generated` is
    # False then, and the unit goes back.
    with billing.reserve(user.id, billing_features.ADAPTIVE_GENERATE) as charge:
        try:
            response, generated = DiagnosticService(repo).start(session)
        except PlannerOutputError as error:
            raise APIError(
                502,
                error.error_code,
                "پاسخ سرویس هوش مصنوعی کامل نبود. چند لحظه دیگر دوباره تلاش کن.",
            ) from error
        if not generated:
            billing.release(user.id, charge)
    return response


@router.post("/{session_id}/diagnostic/submit", response_model=DiagnosticResultResponse)
def submit_diagnostic(session_id: str, req: DiagnosticSubmitRequest,
                      db: Session = Depends(get_db),
                      user=Depends(gate(billing_features.ADAPTIVE_GENERATE))):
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


def _enqueue_charged(queue: GenerationQueue, billing: EntitlementService, kind: str,
                     owner_id: str, session_id: str, idempotency_key: str,
                     payload: dict):
    """Queue one generation job, paid for BEFORE it reaches the broker.

    Charging after `enqueue` let a refused charge leave a job that ran anyway
    (free generation), and its failure then refunded a unit nobody paid. Now
    a job exists only behind a charge. The charge's ref and day ride in the
    job's payload, so the worker refunds exactly that charge if the job
    fails. A retry carrying the same Idempotency-Key gets the original job
    back without paying — even with no quota left — and a job that failed
    to reach the broker never did any work, so its unit goes back.
    """
    existing = queue.find(owner_id, idempotency_key)
    if existing is not None:
        return queue.ensure_dispatched(existing)
    with billing.reserve(owner_id, billing_features.ADAPTIVE_GENERATE) as charge:
        job, created = queue.enqueue(
            kind, owner_id, session_id, idempotency_key,
            {**payload, "charge_ref": charge.ref, "charge_day": charge.day.isoformat()})
        if not created or job.status == "failed":
            billing.release(owner_id, charge)
    return job


@router.post("/{session_id}/roadmap/generate", response_model=GenerationJobResponse,
            status_code=202)
def generate_roadmap(session_id: str, db: Session = Depends(get_db),
                     # no gate(): _enqueue_charged's own charge is the check,
                     # and a same-key retry must reach it with no quota left
                     user=Depends(get_current_user),
                     queue: GenerationQueue = Depends(_generation_queue),
                     billing: EntitlementService = Depends(entitlements),
                     idempotency_key: Optional[str] = Header(default=None,
                                                             alias="Idempotency-Key")):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    _primary_session_guard(user, session)
    # No key from the caller means "no retry-dedup requested" — still safe,
    # just creates a fresh job instead of reusing one from an earlier retry.
    payload = {}
    if session.primary_scope:
        payload["primary_scope"] = session.primary_scope
    job = _enqueue_charged(queue, billing, "roadmap", user.id, session.id,
                           idempotency_key or str(uuid4()), payload)
    # A job that failed to reach the broker is already terminal — moving the
    # session to "roadmap_generating" would claim work that will never start.
    if job.status != "failed":
        repo.set_status(session, "roadmap_generating")
    log.info("adaptive_roadmap_job_enqueued session=%s job=%s status=%s",
             session.id, job.id, job.status)
    return _job_resp(job)


@router.get("/{session_id}/roadmap/preview", response_model=RoadmapVersionResponse)
def preview_roadmap(session_id: str, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    version = repo.get_latest_preview_version(session.id)
    if version is None:
        raise not_found("ROADMAP_VERSION_NOT_FOUND", "No roadmap preview for this session.")
    return _roadmap_version_resp(repo, version)


@router.get("/{session_id}/roadmap/active", response_model=RoadmapVersionResponse)
def get_active_roadmap(session_id: str, db: Session = Depends(get_db),
                       user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    version = (repo.get_owned_roadmap_version(session.current_roadmap_version_id, user.id)
              if session.current_roadmap_version_id else None)
    if version is None:
        raise not_found("NO_ACTIVE_ROADMAP", "This session has no active roadmap yet.")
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
    metrics.emit("roadmap_activated", session_id=session.id, version_id=activated.id,
                 roadmap_version=activated.version, total_minutes=activated.total_minutes)
    return _roadmap_version_resp(repo, activated)


# ---- staged lessons -------------------------------------------------------
def _stage_out(s) -> LessonStageOut:
    # Strip any answer key before this ever reaches a response model — a
    # question stage's content carries `correct_index` internally.
    public_content = {k: v for k, v in (s.content or {}).items() if k != "correct_index"}
    return LessonStageOut(id=s.id, order=s.order, kind=s.kind, content=public_content,
                          status=s.status, source_chunk_ids=s.source_chunk_ids or [])


def _lesson_version_resp(repo: AdaptiveLearningRepository, version) -> LessonVersionResponse:
    stages = repo.get_stages(version.id)
    source_pack = [
        SourcePackEntry(chunk_id=c["chunk_id"], book=c.get("book"), chapter=c.get("chapter"),
                        page_start=c.get("page_start"), page_end=c.get("page_end"))
        for c in (version.source_pack or [])
    ]
    return LessonVersionResponse(id=version.id, node_id=version.node_id, version=version.version,
                                 status=version.status, stages=[_stage_out(s) for s in stages],
                                 source_pack=source_pack)


@router.post("/{session_id}/nodes/{node_id}/lesson", response_model=GenerationJobResponse,
            status_code=202)
def generate_node_lesson(session_id: str, node_id: str, db: Session = Depends(get_db),
                         # no gate(): _enqueue_charged's own charge is the check,
                         # and a same-key retry must reach it with no quota left
                         user=Depends(get_current_user),
                         queue: GenerationQueue = Depends(_generation_queue),
                         billing: EntitlementService = Depends(entitlements),
                         idempotency_key: Optional[str] = Header(default=None,
                                                                 alias="Idempotency-Key")):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    _primary_session_guard(user, session)
    node = repo.get_owned_node(node_id, user.id)
    if node is None:
        raise not_found("ROADMAP_NODE_NOT_FOUND", "Roadmap node not found.")
    if node.roadmap_version_id != session.current_roadmap_version_id:
        raise conflict("ROADMAP_NODE_NOT_ACTIVE", "This node is not in the active roadmap.")
    if node.status == "locked":
        raise conflict("ROADMAP_NODE_LOCKED", "Complete the previous node first.")
    payload = {"node_id": node.id}
    if session.primary_scope:
        payload["primary_scope"] = session.primary_scope
    job = _enqueue_charged(queue, billing, "lesson_stage", user.id, session.id,
                           idempotency_key or str(uuid4()), payload)
    log.info("adaptive_lesson_job_enqueued session=%s node=%s job=%s",
             session.id, node.id, job.id)
    return _job_resp(job)


@router.get("/{session_id}/lesson/current", response_model=LessonVersionResponse)
def get_current_lesson(session_id: str, db: Session = Depends(get_db),
                       user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    if not session.current_roadmap_version_id:
        raise not_found("NO_ACTIVE_ROADMAP", "This session has no active roadmap yet.")
    nodes = repo.get_nodes(session.current_roadmap_version_id)
    if not nodes:
        raise not_found("NO_ACTIVE_ROADMAP", "This session has no active roadmap yet.")
    current_node = next((n for n in nodes if n.status != "completed"), None)
    if current_node is None:
        raise conflict("LEARNING_PATH_FINISHED", "All roadmap nodes are completed.")
    version = repo.get_latest_ready_lesson_version(current_node.id)
    if version is None:
        raise not_found("LESSON_NOT_FOUND",
                        "No lesson generated for the current node yet.")
    return _lesson_version_resp(repo, version)


@router.post("/{session_id}/stages/{stage_id}/attempts", response_model=AttemptResultResponse)
def submit_stage_attempt(session_id: str, stage_id: str, req: SubmitAttemptRequest,
                         db: Session = Depends(get_db), user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    _owned_session_or_404(repo, session_id, user.id)
    stage = repo.get_owned_stage(stage_id, user.id)
    if stage is None:
        raise not_found("LESSON_STAGE_NOT_FOUND", "Lesson stage not found.")
    version = repo.get_owned_lesson_version(stage.lesson_version_id, user.id)
    if version is None or version.session_id != session_id:
        raise not_found("LESSON_STAGE_NOT_FOUND", "Lesson stage not found.")
    node = repo.get_owned_node(version.node_id, user.id)
    result = AdaptiveLessonService(repo).submit_attempt(stage, node, user.id, req.answer)
    if result.next_action == "continue":
        metrics.emit("stage_completed", session_id=session_id, stage_id=stage.id, kind=stage.kind,
                     is_correct=result.is_correct, attempt_number=result.attempt_number)
    evidence = (MasteryEvidenceOut(kind=result.mastery_evidence.kind,
                                   result_percent=result.mastery_evidence.result_percent)
               if result.mastery_evidence else None)
    return AttemptResultResponse(stage_id=result.stage_id, is_correct=result.is_correct,
                                 next_action=result.next_action,
                                 attempt_number=result.attempt_number,
                                 mastery_evidence=evidence,
                                 stage_status=result.stage_status,
                                 node_status=result.node_status,
                                 next_node_id=result.next_node_id,
                                 session_status=result.session_status)


@router.post("/{session_id}/stages/{stage_id}/complete",
             response_model=StageTransitionResponse)
def complete_lesson_stage(session_id: str, stage_id: str,
                          db: Session = Depends(get_db), user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    _owned_session_or_404(repo, session_id, user.id)
    stage = repo.get_owned_stage(stage_id, user.id)
    if stage is None:
        raise not_found("LESSON_STAGE_NOT_FOUND", "Lesson stage not found.")
    version = repo.get_owned_lesson_version(stage.lesson_version_id, user.id)
    if version is None or version.session_id != session_id:
        raise not_found("LESSON_STAGE_NOT_FOUND", "Lesson stage not found.")
    if stage.kind == "question":
        raise conflict("QUESTION_REQUIRES_ANSWER",
                       "Question stages must be completed by submitting an answer.")
    node = repo.get_owned_node(version.node_id, user.id)
    transition = AdaptiveLessonService(repo).complete_stage(stage, node)
    return StageTransitionResponse(
        stage_status=transition.stage_status, node_status=transition.node_status,
        next_node_id=transition.next_node_id, session_status=transition.session_status)


# ---- adaptation proposals ---------------------------------------------------
def _proposal_resp(proposal) -> AdaptationProposalResponse:
    return AdaptationProposalResponse(
        id=proposal.id, session_id=proposal.session_id, status=proposal.status,
        operations=[AdaptationOperationOut(**op) for op in proposal.operations])


@router.post("/{session_id}/adaptation-proposals/generate",
            response_model=AdaptationProposalResponse)
def generate_adaptation_proposal(session_id: str, db: Session = Depends(get_db),
                                 user=Depends(gate(billing_features.ADAPTIVE_GENERATE))):
    if not settings.ADAPTIVE_ADAPTATION_ENABLED:
        # kill switch: lessons/staging stay reachable, only proposal generation stops
        raise not_found("ADAPTATION_DISABLED", "Adaptation proposals aren't available right now.")
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    _primary_session_guard(user, session)
    try:
        proposal = AdaptationService(repo).build_proposal(session)
    except NoActiveRoadmap:
        raise not_found("NO_ACTIVE_ROADMAP", "This session has no active roadmap yet.")
    return _proposal_resp(proposal)


@router.get("/{session_id}/adaptation-proposals/current",
           response_model=AdaptationProposalResponse)
def get_current_adaptation_proposal(session_id: str, db: Session = Depends(get_db),
                                    user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    proposal = repo.get_latest_pending_proposal(session.id)
    if proposal is None:
        raise not_found("PROPOSAL_NOT_FOUND", "No pending adaptation proposal.")
    return _proposal_resp(proposal)


@router.post("/{session_id}/adaptation-proposals/{proposal_id}/apply",
            response_model=RoadmapVersionResponse)
def apply_adaptation_proposal(session_id: str, proposal_id: str, req: ApplyProposalRequest,
                              db: Session = Depends(get_db), user=Depends(get_current_user)):
    repo = AdaptiveLearningRepository(db)
    session = _owned_session_or_404(repo, session_id, user.id)
    proposal = repo.get_owned_proposal(proposal_id, user.id)
    if proposal is None or proposal.session_id != session.id:
        raise not_found("PROPOSAL_NOT_FOUND", "Adaptation proposal not found.")
    if proposal.status != "pending":
        raise conflict("PROPOSAL_ALREADY_RESOLVED", "This proposal was already resolved.")
    try:
        activated = AdaptationService(repo).apply_proposal(
            session, proposal, req.operation_ids, req.expected_version)
    except InvalidSelection as e:
        raise conflict("INVALID_ADAPTATION_SELECTION", str(e))
    except VersionConflict as e:
        raise conflict("ROADMAP_VERSION_CONFLICT", str(e))
    if activated is None:
        # empty selection: proposal rejected, roadmap unchanged — return it as-is
        current = (repo.get_owned_roadmap_version(session.current_roadmap_version_id, user.id)
                  if session.current_roadmap_version_id else None)
        if current is None:
            raise not_found("ROADMAP_VERSION_NOT_FOUND", "No active roadmap for this session.")
        return _roadmap_version_resp(repo, current)
    metrics.emit("adaptation_applied", session_id=session.id, proposal_id=proposal.id,
                 operation_ids=req.operation_ids, operation_count=len(req.operation_ids))
    return _roadmap_version_resp(repo, activated)


# ---- generation jobs ----------------------------------------------------------
def _job_resp(job) -> GenerationJobResponse:
    return GenerationJobResponse(id=job.id, kind=job.kind, status=job.status,
                                 progress_percent=job.progress_percent,
                                 error_code=job.error_code, created_at=job.created_at,
                                 updated_at=job.updated_at)


def _owned_job_or_404(queue: GenerationQueue, job_id: str, user_id: str):
    job = queue.get_owned_job(job_id, user_id)
    if job is None:
        raise not_found("GENERATION_JOB_NOT_FOUND", "Generation job not found.")
    return job


@jobs_router.get("/{job_id}", response_model=GenerationJobResponse)
def get_generation_job(job_id: str, user=Depends(get_current_user),
                       queue: GenerationQueue = Depends(_generation_queue)):
    job = _owned_job_or_404(queue, job_id, user.id)
    # The client polls this endpoint while it waits, which makes it the one
    # place guaranteed to run for a stranded job — so re-dispatch anything that
    # was never handed to the broker instead of reporting "queued" forever.
    return _job_resp(queue.ensure_dispatched(job))


async def _job_events(db: Session, job_id: str, user_id: str):
    last_status = None
    for _ in range(_JOB_MAX_POLLS):
        job = GenerationQueue(db).get_owned_job(job_id, user_id)
        if job is None:
            yield f"event: error\ndata: {json.dumps({'message': 'job not found'})}\n\n"
            return
        if job.status != last_status:
            payload = _job_resp(job).model_dump(mode="json")
            yield f"event: status\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
            last_status = job.status
        if job.status in _TERMINAL_JOB_STATUSES:
            return
        db.expire_all()  # see status changes committed by the worker's own session
        await asyncio.sleep(_JOB_POLL_SECONDS)


@jobs_router.get("/{job_id}/events")
def stream_generation_job(job_id: str, db: Session = Depends(get_db),
                          user=Depends(get_current_user),
                          queue: GenerationQueue = Depends(_generation_queue)):
    # 404 up front, before opening the stream. Deliberately no ensure_dispatched
    # here: the generator below keeps using this DB session after the handler
    # returns, so a commit/rollback at hand-off time is unsafe — and the GET
    # poll endpoint, which is what the client actually uses, already covers it.
    _owned_job_or_404(queue, job_id, user.id)
    return StreamingResponse(_job_events(db, job_id, user.id), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
