#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage layer for Tutor sessions and messages. Pure persistence, no domain
logic — constructed per-request with a Session, mirroring the other repos."""
from typing import Optional, List
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.tutor import TutorSession, TutorMessage


class TutorRepository:
    def __init__(self, db: Session):
        self.db = db

    # ---- sessions -----------------------------------------------------------
    def get_session(self, session_id: str) -> Optional[TutorSession]:
        return self.db.get(TutorSession, session_id)

    def get_session_by_user_subject(self, user_id: str,
                                    subject: str) -> Optional[TutorSession]:
        stmt = select(TutorSession).where(
            TutorSession.user_id == user_id, TutorSession.subject == subject)
        return self.db.scalars(stmt).first()

    def create_session(self, *, user_id: str, subject: str,
                       subject_en: Optional[str] = None,
                       title: Optional[str] = None) -> TutorSession:
        s = TutorSession(user_id=user_id, subject=subject,
                         subject_en=subject_en, title=title)
        self.db.add(s)
        self.db.commit()
        self.db.refresh(s)
        return s

    def list_sessions(self, user_id: str) -> List[TutorSession]:
        stmt = (select(TutorSession)
                .where(TutorSession.user_id == user_id)
                .order_by(TutorSession.updated_at.desc()))
        return list(self.db.scalars(stmt).all())

    # ---- messages -----------------------------------------------------------
    def list_messages(self, session_id: str) -> List[TutorMessage]:
        stmt = (select(TutorMessage)
                .where(TutorMessage.session_id == session_id)
                .order_by(TutorMessage.created_at))
        return list(self.db.scalars(stmt).all())

    def add_message(self, *, session_id: str, author: str, text: str,
                    grounding_status: Optional[str] = None) -> TutorMessage:
        m = TutorMessage(session_id=session_id, author=author, text=text,
                         grounding_status=grounding_status)
        self.db.add(m)
        self.db.commit()
        self.db.refresh(m)
        return m
