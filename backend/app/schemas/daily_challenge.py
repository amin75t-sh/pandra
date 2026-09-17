#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pydantic schemas for the Daily Challenge API. Mirrors the camelCase
convention + server-authoritative-correctness rule from schemas/progress.py:
a question's correct_index is never exposed until it has been answered."""
from typing import Optional, List
from pydantic import BaseModel, Field

from backend.app.schemas.progress import XpEventResponse


class DailyChallengeItemOut(BaseModel):
    position: int
    question: str
    options: List[str]
    source: str
    answered: bool
    selectedIndex: Optional[int] = None
    correct: Optional[bool] = None


class DailyChallengeOut(BaseModel):
    available: bool
    id: Optional[str] = None
    items: List[DailyChallengeItemOut] = Field(default_factory=list)
    completed: bool = False


class DailyChallengeAnswerRequest(BaseModel):
    position: int = Field(..., ge=0)
    selectedIndex: int = Field(..., ge=0)


class DailyChallengeAnswerResponse(BaseModel):
    position: int
    correct: bool
    correctIndex: int
    explanation: Optional[str] = None
    completed: bool
    awards: List[XpEventResponse] = Field(default_factory=list)


class DailyChallengeGenerateResponse(BaseModel):
    challengeDate: str
    createdCount: int
    alreadyExistedCount: int
    skippedCount: int
