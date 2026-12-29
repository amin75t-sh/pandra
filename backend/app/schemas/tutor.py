#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pydantic schemas for the subject-scoped AI Tutor API.

These MIRROR the frontend contract already declared in
`front/curve/src/shared/api/tutorApi.ts` — the frontend is the source of truth
for these shapes, so the field names/wrappers here match it exactly.
"""
from typing import Optional, List, Literal
from pydantic import BaseModel, Field, model_validator

from backend.app.schemas.teaching import NextAction, TeachingV1


# ---- subjects ---------------------------------------------------------------
class SubjectInfo(BaseModel):
    subject: str          # Persian label, e.g. "شیمی"
    subject_en: str       # english id, e.g. "chemistry"
    available: bool       # true when the corpus has >=1 book of that subject
    # true when the subject has a book in the learner's own grade and رشته (the
    # new-chat picker shows only these); None when the profile has no grade.
    for_learner: Optional[bool] = None


class SubjectsResponse(BaseModel):
    subjects: List[SubjectInfo]


# ---- sessions ---------------------------------------------------------------
class ChatSession(BaseModel):
    id: str
    subject: str
    subject_en: Optional[str] = None
    title: Optional[str] = None
    primary_scope: Optional[dict] = None
    subject_revision: int = 0
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    # derived summary for the history list
    message_count: int = 0
    last_message_preview: str = ""


class SessionsResponse(BaseModel):
    sessions: List[ChatSession]


class CreateSessionRequest(BaseModel):
    # accepts either the Persian label or the english id; backend normalizes
    subject: str = Field(min_length=1)


class SwitchSubjectRequest(BaseModel):
    subject: str = Field(min_length=1)
    expected_revision: int = Field(ge=0)


# ---- messages ---------------------------------------------------------------
class RoadmapSuggestion(BaseModel):
    title: str
    subject: str
    closing_line: str = ""
    reason_code: str = ""
    reason: str = ""
    # state machine: "pending" | "accepted" | "declined" | "created" | "failed"
    status: str = "pending"
    roadmap_id: Optional[str] = None


class AnswerMeta(BaseModel):
    question_type: str = "conceptual"
    depth: str = "standard"
    grounding_status: str = ""
    # "image_teaching" marks the photo -> topic -> teaching pipeline apart
    # from ordinary grounded turns (and from a withheld no-citation turn).
    mode: str = ""


class EvidenceSource(BaseModel):
    chunk_id: Optional[str] = None
    book_id: Optional[str] = None
    subject: Optional[str] = None
    book: Optional[str] = None
    # "official_textbook" | "supplementary"; the UI labels the latter کمک‌درسی.
    source_kind: Optional[str] = None
    grade: Optional[str] = None
    chapter: Optional[str] = None
    section_title: Optional[str] = None
    page_start: Optional[int] = None
    page_end: Optional[int] = None
    content: str = ""
    relevance_score: Optional[float] = None


class Evidence(BaseModel):
    sources: List[EvidenceSource] = Field(default_factory=list)


class QuizQuestion(BaseModel):
    """One multiple-choice question asked of the student.

    `correct_index` and `explanation` are sent to the client so the answer can be
    graded and explained without a second round-trip — the question is already
    answered by the time the student sees it, and the whole point of the MCQ form
    is that grading costs nothing.
    """
    question: str
    options: List[str] = Field(default_factory=list)
    correct_index: int = 0
    explanation: str = ""
    difficulty: str = "medium"
    source_chunk_ids: List[str] = Field(default_factory=list)
    # asked -> answered. `selected_index` is filled in once the student replies.
    status: str = "asked"
    selected_index: Optional[int] = None


class ImageReading(BaseModel):
    kind: str = "other"
    reading: str = ""
    subject: str = ""
    grade_hint: str = ""
    topics: List[str] = Field(default_factory=list)
    questions: List[dict] = Field(default_factory=list)
    data: dict = Field(default_factory=dict)
    verbatim: List[str] = Field(default_factory=list)
    query: str = ""
    unclear: List[str] = Field(default_factory=list)
    # pending | confirmed | corrected | skipped
    status: str = "pending"
    # primary vision: scope binding + conflict flag
    source: Optional[dict] = None
    action: Optional[str] = None
    conflict: Optional[str] = None


class ChatMessage(BaseModel):
    author: Literal["ai", "user"]
    text: str
    id: Optional[str] = None
    session_id: Optional[str] = None
    subject_at_send: Optional[str] = None
    subject_revision: Optional[int] = None
    answer_meta: Optional[AnswerMeta] = None
    evidence: Evidence = Field(default_factory=Evidence)
    next_actions: List[NextAction] = Field(default_factory=list)
    suggested_roadmap: Optional[RoadmapSuggestion] = None
    quiz: Optional[QuizQuestion] = None
    attachment_url: Optional[str] = None
    image_reading: Optional[ImageReading] = None
    teaching: Optional[TeachingV1] = None
    voice_url: Optional[str] = None
    voice_duration_ms: Optional[int] = None
    voice_waveform: Optional[List[int]] = None


class MessagesResponse(BaseModel):
    messages: List[ChatMessage]


class PostMessageRequest(BaseModel):
    text: str = ""
    attachment_id: Optional[str] = None
    voice_id: Optional[str] = None

    @model_validator(mode="after")
    def _needs_text_or_image(self):
        if not self.text.strip() and not self.attachment_id:
            raise ValueError("پیام خالی است.")
        return self


class PostMessageResponse(BaseModel):
    user: ChatMessage
    ai: ChatMessage


# ---- attachments -------------------------------------------------------------
class UploadResponse(BaseModel):
    attachment_id: str
    url: str
    width: int
    height: int


class VoiceUploadResponse(BaseModel):
    voice_id: str
    url: str
    duration_ms: int
    waveform: List[int] = Field(default_factory=list)
