#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pydantic schemas for the profile surfaces: settings, focus, notifications,
achievements and quiz results.

camelCase field names, matching the newer `progress` contract (the frontend's
`shared/api/` layer consumes these verbatim).
"""
from typing import Optional, List, Dict, Any
from datetime import datetime
from pydantic import BaseModel, Field


# ---- settings ---------------------------------------------------------------
class SettingsResponse(BaseModel):
    dailyGoalMinutes: int
    smartReminders: bool
    language: str
    shareProgress: bool
    avatarId: str


class SettingsUpdateRequest(BaseModel):
    """Every field optional — this is a PATCH. Bounds are enforced here so an out
    of range daily goal is a 400 rather than a silently stored absurdity."""
    dailyGoalMinutes: Optional[int] = Field(default=None, ge=5, le=600)
    smartReminders: Optional[bool] = None
    language: Optional[str] = Field(default=None, pattern="^(fa|en)$")
    shareProgress: Optional[bool] = None
    # Cosmetic avatar catalogue id — format-checked, not whitelisted server-side
    # (no XP/economy rule depends on it, unlike badges).
    avatarId: Optional[str] = Field(default=None, pattern="^[a-z0-9-]{1,40}$")


# ---- focus sessions ---------------------------------------------------------
class FocusSessionCreateRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=160)
    goal: Optional[str] = Field(default=None, max_length=500)
    plannedSeconds: int = Field(..., ge=60, le=4 * 60 * 60)


class FocusSessionUpdateRequest(BaseModel):
    """Drives the timer's state machine. `elapsedSeconds` is clamped server-side
    to `plannedSeconds`; `status` may only move to a state the session can reach."""
    status: Optional[str] = Field(default=None, pattern="^(running|paused|completed|abandoned)$")
    elapsedSeconds: Optional[int] = Field(default=None, ge=0)


class FocusSessionResponse(BaseModel):
    id: str
    topic: str
    goal: Optional[str]
    plannedSeconds: int
    elapsedSeconds: int
    status: str
    startedAt: datetime
    endedAt: Optional[datetime]
    # Present only on the transition into `completed`, when XP is granted.
    awards: List[Dict[str, Any]] = Field(default_factory=list)


class FocusSessionListResponse(BaseModel):
    sessions: List[FocusSessionResponse]


class FocusSummaryResponse(BaseModel):
    """Aggregates behind the profile's "ساعت تمرکز" stat."""
    totalSeconds: int
    todaySeconds: int
    completedSessions: int


# ---- notifications ----------------------------------------------------------
class NotificationItem(BaseModel):
    id: str
    type: str
    title: str
    body: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None
    read: bool
    createdAt: datetime


class NotificationListResponse(BaseModel):
    notifications: List[NotificationItem]
    unreadCount: int


class GenerationSeenRequest(BaseModel):
    """The client reporting that it displayed a finished roadmap or lesson.

    The server cannot infer this from its own response being sent: the app may
    have been closed before it rendered. This ping is what stops the delayed
    push for something the learner is already looking at."""
    roadmap_id: str
    node_id: Optional[str] = None


class GenerationSeenResponse(BaseModel):
    read: int


# ---- achievements -----------------------------------------------------------
class AchievementItem(BaseModel):
    """A badge definition joined with whether this learner has earned it. The
    catalogue is server-side so the client can't invent achievements."""
    code: str
    label: str
    icon: str
    earned: bool
    earnedAt: Optional[datetime] = None


class AchievementListResponse(BaseModel):
    achievements: List[AchievementItem]
    earnedCount: int
    totalCount: int


# ---- quiz results -----------------------------------------------------------
class QuizResultCreateRequest(BaseModel):
    """The client reports what happened; the backend derives `score` itself and
    rejects a correct count that exceeds the total."""
    roadmapId: Optional[str] = None
    nodeId: Optional[str] = None
    subject: Optional[str] = Field(default=None, max_length=80)
    totalQuestions: int = Field(..., ge=1, le=200)
    correctCount: int = Field(..., ge=0, le=200)
    durationSeconds: Optional[int] = Field(default=None, ge=0)
    strengths: List[str] = Field(default_factory=list)
    weaknesses: List[str] = Field(default_factory=list)
    recommendation: Optional[str] = Field(default=None, max_length=500)


class QuizResultResponse(BaseModel):
    id: str
    roadmapId: Optional[str]
    nodeId: Optional[str]
    subject: Optional[str]
    totalQuestions: int
    correctCount: int
    score: int
    durationSeconds: Optional[int]
    strengths: List[str]
    weaknesses: List[str]
    recommendation: Optional[str]
    createdAt: datetime


class QuizResultListResponse(BaseModel):
    results: List[QuizResultResponse]


# ---- profile aggregate ------------------------------------------------------
class ProfileStat(BaseModel):
    icon: str
    value: str
    label: str


class ProfileActivity(BaseModel):
    icon: str
    title: str
    createdAt: datetime
    xp: int


class ProfileResponse(BaseModel):
    """One call for the whole profile screen — identity, level/XP, the three
    stat cells, achievements and the recent-activity feed."""
    userId: str
    displayName: Optional[str]
    grade: Optional[str]
    field: Optional[str]
    avatarId: str
    totalXp: int
    currentLevel: int
    levelTitle: str
    levelMinXp: int
    nextLevelMinXp: Optional[int]
    xpToNextLevel: Optional[int]
    currentStreakDays: int
    longestStreakDays: int
    stats: List[ProfileStat]
    achievements: List[AchievementItem]
    earnedAchievementCount: int
    totalAchievementCount: int
    activities: List[ProfileActivity]
