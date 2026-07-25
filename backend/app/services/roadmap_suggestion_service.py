#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Service that owns the roadmap-suggestion lifecycle on a tutor message.

State machine (see spec §4):
    pending -> accepted -> created    (terminal, success)
                       \-> failed   (retryable: failed -> accepted)
    pending -> declined              (terminal)

`accept()` flips pending->accepted and kicks off the background build; the route
passes the build fn to FastAPI BackgroundTasks. The build fn opens its OWN db
session (the request session is closed by the time the background task runs) and
calls the existing two-phase planner + roadmap repository directly, mirroring the
/generate/structure route.
"""
import logging
from urllib.error import URLError

from pydantic import ValidationError

from backend.app.errors import APIError, bad_request, not_found, conflict
from backend.app.models.notification import Notification
from backend.app.models.tutor import TutorMessage
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.schemas.roadmaps import GenerateRoadmapRequest
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.database import SessionLocal
from ai.config import get_subject_record
from ai.rag.roadmap_planner import plan_roadmap_structure
from ai.rag.clients import RateLimitError

log = logging.getLogger("roadmap_suggestion")

_VALID_ACCEPT_FROM = {"pending", "failed"}     # failed is retryable


class RoadmapSuggestionService:
    def __init__(self, repo: TutorRepository):
        self.repo = repo

    # ---- public API --------------------------------------------------------
    def accept(self, message_id: str, user_id: str) -> dict:
        """Transition pending|failed -> accepted. Returns {"status": "accepted"}.
        Caller is responsible for scheduling the background build via
        _build_roadmap(message_id, user_id, title, subject)."""
        m = self._owned_message(message_id, user_id)
        if m.roadmap_suggestion_status not in _VALID_ACCEPT_FROM:
            raise conflict(
                "ROADMAP_SUGGESTION_NOT_ACCEPTABLE",
                "این پیشنهاد دیگر قابل پذیرش نیست.")
        self.repo.set_roadmap_suggestion_status(message_id, "accepted")
        return {"status": "accepted"}

    def decline(self, message_id: str, user_id: str) -> dict:
        """Transition pending -> declined (terminal). Idempotent on already-declined."""
        m = self._owned_message(message_id, user_id)
        if m.roadmap_suggestion_status == "declined":
            return {"status": "declined"}        # idempotent
        if m.roadmap_suggestion_status != "pending":
            raise conflict(
                "ROADMAP_SUGGESTION_NOT_DECLINABLE",
                "این پیشنهاد دیگر قابل رد کردن نیست.")
        self.repo.set_roadmap_suggestion_status(message_id, "declined")
        return {"status": "declined"}

    # ---- background task body ---------------------------------------------
    def _build_roadmap(self, message_id: str, user_id: str,
                       title: str, subject: str) -> None:
        """Runs AFTER the response is sent. Opens its own session, calls the
        two-phase planner, persists the roadmap, links it back to the message,
        and creates a Notification. On any failure, marks status='failed'."""
        try:
            structure = plan_roadmap_structure(
                title, role="student",
                **self._subject_scope(subject))
        except (RateLimitError, URLError, ValidationError, ValueError,
                TypeError, Exception) as e:        # noqa: BLE001
            log.exception("roadmap_suggestion: planner failed for message %s", message_id)
            self._finalize_failure(message_id, user_id)
            return

        if structure.get("error") or not structure.get("nodes"):
            log.error("roadmap_suggestion: planner returned error/empty for %s: %s",
                      message_id, structure.get("error"))
            self._finalize_failure(message_id, user_id)
            return

        # persist in its own session
        db = SessionLocal()
        try:
            req = GenerateRoadmapRequest(user_request=title, role="student",
                                         **self._subject_scope(subject))
            req.user_id = user_id
            rm = RoadmapRepository(db).create_roadmap_from_structure(
                req=req, structure=structure)
            repo = TutorRepository(db)
            repo.set_roadmap_suggestion_status(
                message_id, "created", linked_roadmap_id=rm.id)
            db.add(Notification(
                user_id=user_id, type="roadmap_ready",
                title=f"نقشهٔ راهِ «{title}» آماده شد.",
                payload={"roadmap_id": rm.id, "message_id": message_id}))
            db.commit()
            log.info("roadmap_suggestion: created roadmap %s for message %s",
                     rm.id, message_id)
        except Exception as e:  # noqa: BLE001
            log.exception("roadmap_suggestion: persist failed for message %s", message_id)
            db.rollback()
            self._finalize_failure(message_id, user_id)
        finally:
            db.close()

    # ---- helpers -----------------------------------------------------------
    def _owned_message(self, message_id: str, user_id: str) -> TutorMessage:
        """Fetch the message and verify ownership via its session's user_id.
        Returns 404 (not 403) for cross-user access to avoid id leakage."""
        m = self.repo.get_message(message_id)
        if m is None:
            raise not_found("MESSAGE_NOT_FOUND", "پیام یافت نشد.")
        # the session relationship gives us user_id without a separate query
        session = m.session
        if session is None or session.user_id != user_id:
            raise not_found("MESSAGE_NOT_FOUND", "پیام یافت نشد.")
        if not m.roadmap_suggestion:
            raise not_found("ROADMAP_SUGGESTION_NOT_FOUND",
                            "این پیام پیشنهاد نقشهٔ راه ندارد.")
        return m

    @staticmethod
    def _subject_scope(subject: str) -> dict:
        """Resolve a chat subject (Persian label or english id) to the planner's
        selected_book/selected_grade. We pick the first configured book of this
        subject (order = authority, since BOOKS_META is ordered primary-first).
        If nothing resolves, return {} so the planner auto-detects from the title
        (current behaviour)."""
        rec = get_subject_record(subject)
        if not rec:
            return {}
        from ai.config.books import get_books_meta
        for b in get_books_meta():
            if b.get("subject") == rec["subject"]:
                return {"selected_book": b.get("book"),
                        "selected_grade": str(b.get("grade"))}
        return {}

    def _finalize_failure(self, message_id: str, user_id: str) -> None:
        """Mark a background build as failed, in its own session."""
        db = SessionLocal()
        try:
            TutorRepository(db).set_roadmap_suggestion_status(message_id, "failed")
            db.commit()
        except Exception:  # noqa: BLE001
            log.exception("roadmap_suggestion: failed to mark failure for %s", message_id)
            db.rollback()
        finally:
            db.close()


roadmap_suggestion_service = RoadmapSuggestionService(repo=None)  # placeholder
