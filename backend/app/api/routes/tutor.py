#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FastAPI router for the subject-scoped AI Tutor: /api/app/tutor.

Every endpoint is authenticated (get_current_user) and ownership-scoped: a
session and its messages are only reachable by the user who owns them. The route
layer never calls the AI provider directly — it delegates to TutorService, which
delegates grounded answering to the TutorRagService boundary.
"""
import logging
from urllib.error import URLError

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.errors import llm_error, retriever_error, rate_limited
from backend.app.api.routes.auth import get_current_user
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services.tutor_service import TutorService
from backend.app.schemas.tutor import (
    SubjectsResponse, SessionsResponse, ChatSession, CreateSessionRequest,
    MessagesResponse, PostMessageRequest, PostMessageResponse)
from ai.rag.clients import RateLimitError

log = logging.getLogger("tutor")
router = APIRouter(prefix="/api/app/tutor", tags=["tutor"])

_RATE_LIMIT_MSG = ("سرویس هوش مصنوعی موقتاً شلوغ است (خطای ۴۲۹). چند لحظه صبر کنید و "
                   "دوباره تلاش کنید.")


def _service(db: Session) -> TutorService:
    return TutorService(TutorRepository(db))


# ---- 1. subjects ------------------------------------------------------------
@router.get("/subjects", response_model=SubjectsResponse)
def list_subjects(user=Depends(get_current_user), db: Session = Depends(get_db)):
    return SubjectsResponse(subjects=_service(db).subjects())


# ---- 2. list sessions -------------------------------------------------------
@router.get("/sessions", response_model=SessionsResponse)
def list_sessions(user=Depends(get_current_user), db: Session = Depends(get_db)):
    svc = _service(db)
    return SessionsResponse(sessions=[svc.session_out(s) for s in svc.list_sessions(user)])


# ---- 3. create (get-or-create) session --------------------------------------
@router.post("/sessions", response_model=ChatSession)
def create_session(req: CreateSessionRequest, user=Depends(get_current_user),
                   db: Session = Depends(get_db)):
    svc = _service(db)
    session = svc.get_or_create_session(user, req.subject)
    return svc.session_out(session)


# ---- 4. session messages ----------------------------------------------------
@router.get("/sessions/{session_id}/messages", response_model=MessagesResponse)
def get_messages(session_id: str, user=Depends(get_current_user),
                 db: Session = Depends(get_db)):
    return MessagesResponse(messages=_service(db).list_messages(user, session_id))


# ---- 5. send a message ------------------------------------------------------
@router.post("/sessions/{session_id}/messages", response_model=PostMessageResponse)
def post_message(session_id: str, req: PostMessageRequest,
                 user=Depends(get_current_user), db: Session = Depends(get_db)):
    svc = _service(db)
    try:
        user_msg, ai_msg = svc.post_message(user, session_id, req.text)
    except RateLimitError:
        raise rate_limited(_RATE_LIMIT_MSG)
    except URLError as e:
        raise retriever_error(f"retriever/LLM provider unreachable: {e}")
    except (ValueError, TypeError) as e:
        raise llm_error(f"tutor answer generation failed: {e}")
    return PostMessageResponse(user=user_msg, ai=ai_msg)
