#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Wire shapes for /api/final-exams. camelCase, matching
front/curve/src/shared/api/finalExamApi.ts field for field."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class TextbookRef(BaseModel):
    book: str
    grade: int
    chapter: Optional[int] = None
    page: int


class AnswerOut(BaseModel):
    officialAnswerMd: str
    explanationMd: Optional[str] = None
    textbookRefs: list[TextbookRef] = []


class AttemptQuestionOut(BaseModel):
    id: str
    label: str
    bodyMd: str
    figures: list[str]
    maxScore: float
    revealed: bool
    selfScore: Optional[float] = None
    answer: Optional[AnswerOut] = None
    underReview: bool = False


class AttemptOut(BaseModel):
    id: str
    mode: Literal["exam", "chapter"]
    examId: Optional[str] = None
    titleFa: str
    sessionLabel: Optional[str] = None
    subject: str
    chapter: Optional[int] = None
    durationMinutes: Optional[int] = None
    startedAt: datetime
    finishedAt: Optional[datetime] = None
    gradedAt: Optional[datetime] = None
    totalScore: float
    maxTotal: float
    questions: list[AttemptQuestionOut]


class LastAttemptOut(BaseModel):
    id: str
    totalScore: float
    gradedAt: Optional[datetime] = None


class CatalogExamOut(BaseModel):
    id: str
    sessionLabel: str
    year: int
    durationMinutes: int
    totalScore: float
    questionCount: int
    isFree: bool
    locked: bool
    tracks: list[str]
    lastAttempt: Optional[LastAttemptOut] = None
    isFreePick: bool = False


class CatalogChapterOut(BaseModel):
    chapter: int
    questionCount: int


class CatalogSubjectOut(BaseModel):
    subject: str
    titleFa: str
    exams: list[CatalogExamOut]
    chapters: list[CatalogChapterOut]
    freePickExamId: Optional[str] = None
    canPickFree: bool = False
    chaptersLocked: bool = True


class CatalogOut(BaseModel):
    subjects: list[CatalogSubjectOut]


class ChapterAttemptRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=40)
    chapter: int = Field(ge=1, le=20)


class ScoresRequest(BaseModel):
    scores: dict[str, float] = Field(min_length=1, max_length=60)


class FreePickOut(BaseModel):
    subject: str
    examId: str


class ReportRequest(BaseModel):
    reason: Literal["text", "answer", "score", "figure", "other"]
    note: Optional[str] = Field(default="", max_length=500)


class ReportOut(BaseModel):
    reported: bool
    alreadyReported: bool
