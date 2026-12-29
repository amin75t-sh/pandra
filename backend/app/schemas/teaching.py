#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Structured step-by-step teaching contract (TeachingV1) and step references."""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class NextAction(BaseModel):
    type: str
    label: str
    prompt: str


class StepRef(BaseModel):
    message_id: str = Field(min_length=1)
    question_id: str = Field(min_length=1)
    step_id: Optional[str] = None


class TeachingStep(BaseModel):
    id: str = Field(min_length=1)
    body: str
    source_indices: List[int] = Field(default_factory=list)


class TeachingCard(BaseModel):
    id: str = Field(min_length=1)
    number: str
    title: str
    status: Literal["solved", "insufficient", "unclear"]
    steps: List[TeachingStep] = Field(default_factory=list)
    final: Optional[str] = None
    guidance: Optional[str] = None
    suggestions: List[NextAction] = Field(default_factory=list)


class TeachingV1(BaseModel):
    version: Literal[1] = 1
    reading: Optional[str] = None
    cards: List[TeachingCard] = Field(default_factory=list)
