#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pydantic schemas for the idempotent turn dispatch API (/api/app/tutor/turns)."""
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from backend.app.schemas.teaching import StepRef
from backend.app.schemas.tutor import ChatMessage, ChatSession


class TurnRequest(BaseModel):
    request_id: UUID
    session_id: Optional[str] = None
    expected_revision: Optional[int] = Field(default=None, ge=0)
    text: str = ""
    attachment_id: Optional[str] = None
    voice_id: Optional[str] = None
    manual_subject: Optional[str] = None
    focus: Optional[StepRef] = None
    correction_of: Optional[str] = None
    visit_id: Optional[str] = None


class TurnDoneResponse(BaseModel):
    status: Literal["done"] = "done"
    session: ChatSession
    user: ChatMessage
    ai: ChatMessage


class TurnWaitingResponse(BaseModel):
    status: Literal["needs_subject", "mismatch"]
    choices: List[str] = Field(default_factory=list)
    current: Optional[str] = None


class TurnProcessingResponse(BaseModel):
    status: Literal["processing"] = "processing"
    request_id: str
