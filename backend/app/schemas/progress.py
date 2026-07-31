#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pydantic schemas for the Level & XP API (spec §9). Field names are camelCase to
match the documented contract exactly; the client never sends an XP amount."""
from typing import Optional, List, Dict, Any
from datetime import datetime
from pydantic import BaseModel, Field


class XpEventRequest(BaseModel):
    eventType: str
    idempotencyKey: str = Field(..., min_length=1, max_length=128)
    lessonId: Optional[str] = None
    attemptId: Optional[str] = None
    sourceEntityType: Optional[str] = None
    sourceEntityId: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class XpEventResponse(BaseModel):
    eventId: str
    awardedXp: int
    capApplied: bool
    totalXp: int
    currentLevel: int
    levelMinXp: int
    nextLevelMinXp: Optional[int]
    xpToNextLevel: Optional[int]
    leveledUp: bool
    dailyXpEarned: int
    dailyXpCap: int


class ProgressResponse(BaseModel):
    totalXp: int
    currentLevel: int
    levelTitle: str
    levelMinXp: int
    nextLevelMinXp: Optional[int]
    xpToNextLevel: Optional[int]
    currentStreakDays: int
    longestStreakDays: int
    dailyXpEarned: int
    dailyXpCap: int


class XpEventListItem(BaseModel):
    """A ledger row for the Progress profile. Deliberately omits internal
    anti-fraud fields (requested_xp, idempotency_key, source ids) per spec §9."""
    eventId: str
    eventType: str
    awardedXp: int
    capApplied: bool
    createdAt: datetime


class XpEventListResponse(BaseModel):
    events: List[XpEventListItem]


# ---- learning event sources (server-evaluated) -----------------------------
class QuizAnswerRequest(BaseModel):
    questionIndex: int = Field(..., ge=0)
    selectedIndex: int = Field(..., ge=0)
    attemptId: Optional[str] = None


class QuizAnswerResponse(BaseModel):
    """Backend-evaluated result. `awards` may hold the correctness XP and, if this
    fixed an earlier wrong answer, a `mistake_corrected` bonus. The last award
    carries the authoritative totals for the header."""
    correct: bool
    correctIndex: int
    explanation: Optional[str] = None
    awards: List[XpEventResponse] = Field(default_factory=list)


class LessonCompleteResponse(BaseModel):
    completed: bool
    awards: List[XpEventResponse] = Field(default_factory=list)
