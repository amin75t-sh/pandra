#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Service that owns the roadmap-suggestion lifecycle on a tutor message.

State machine (see spec §4):
    pending -> accepted -> created    (terminal, success)
                       -> failed   (retryable: failed -> accepted)
    pending -> declined              (terminal)

`accept()` flips pending->accepted and kicks off the background build; the route
passes the build fn to FastAPI BackgroundTasks. The build fn opens its OWN db
session (the request session is closed by the time the background task runs) and
calls the same evidence-first roadmap service used by /generate/structure.
"""
import logging
from backend.app.errors import APIError, not_found, conflict
from backend.app.models.notification import Notification
from backend.app.models.tutor import TutorMessage
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.schemas.roadmaps import GenerateRoadmapRequest
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.database import SessionLocal
from backend.app.services.evidence_first_roadmap_service import EvidenceFirstRoadmapService
from backend.app.services.notification_dispatch import schedule_push

log = logging.getLogger("roadmap_suggestion")

_VALID_ACCEPT_FROM = {"pending", "failed"}     # failed is retryable


class RoadmapSuggestionService:
    def __init__(self, repo: TutorRepository, rq_queue=None):
        self.repo = repo
        # The delayed-push queue, passed by the accept route (None in unit
        # tests and any call path that never schedules a push).
        self.rq_queue = rq_queue

    # ---- public API --------------------------------------------------------
    def accept(self, message_id: str, user_id: str) -> dict:
        """Transition pending|failed -> accepted. Returns {"status": "accepted"}.
        Caller is responsible for scheduling the background build via
        _build_roadmap(message_id, user_id, title, subject)."""
        m = self._owned_message(message_id, user_id)
        # Conditional, not read-then-write: two concurrent accepts would both
        # read "pending" and both start (and pay for) a build.
        if (m.roadmap_suggestion_status not in _VALID_ACCEPT_FROM
                or not self.repo.transition_roadmap_suggestion(
                    message_id, _VALID_ACCEPT_FROM, "accepted")):
            raise conflict(
                "ROADMAP_SUGGESTION_NOT_ACCEPTABLE",
                "این پیشنهاد دیگر قابل پذیرش نیست.")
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
        db = SessionLocal()
        failed = False
        try:
            req = self._roadmap_request(title=title, subject=subject, user_id=user_id)
            message = self._attach_primary_scope(db, req, message_id, user_id)
            resolved = self._resolve_primary_topic(db, req, message)
            if resolved:
                req.user_request = resolved
            rm = EvidenceFirstRoadmapService(
                repository=RoadmapRepository(db)).create(req, mode="structure")
            repo = TutorRepository(db)
            repo.set_roadmap_suggestion_status(
                message_id, "created", linked_roadmap_id=rm.id)
            note = Notification(
                user_id=user_id, type="roadmap_ready",
                title=f"درسنامهٔ «{title}» آماده شد.",
                payload={"roadmap_id": rm.id, "message_id": message_id,
                         "body": "برای دیدن برنامهٔ مطالعه بازش کن."})
            db.add(note)
            db.commit()
            # Same delayed nudge as a sync lesson/structure generation: only if
            # the learner has not opened it within the delay window.
            schedule_push(self.rq_queue, note.id)
            log.info("roadmap_suggestion: created roadmap %s for message %s",
                     rm.id, message_id)
        except Exception:  # noqa: BLE001
            log.exception("roadmap_suggestion: evidence build failed for message %s", message_id)
            db.rollback()
            failed = True
        finally:
            db.close()
        if failed:
            self._finalize_failure(message_id, user_id)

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
                            "این پیام پیشنهاد درسنامه ندارد.")
        return m

    @staticmethod
    def _attach_primary_scope(db, req, message_id: str, user_id: str):
        """Build elementary suggestions against the chat's fixed primary scope.

        A primary tutor session carries `primary_scope`; without copying it onto
        the roadmap request the evidence-first build fell through to V1
        textbook coverage, where elementary subjects have no official chunks,
        and failed every suggestion with TOPIC_NOT_COVERED_BY_TEXTBOOKS.
        `validate_session` re-checks the stored grade/book/subject/release, so
        a stale scope still fails instead of generating out-of-scope content.
        """
        message = TutorRepository(db).get_message(message_id)
        session = getattr(message, "session", None) if message is not None else None
        if session is None or not getattr(session, "primary_scope", None):
            return message
        from backend.app.models.auth import User
        from backend.app.services.primary.learning import PrimaryLearning
        user = db.get(User, user_id)
        scope = PrimaryLearning(user=user).validate_session(user, session)
        object.__setattr__(req, "_primary_scope", scope.to_dict())
        req.selected_book = scope.book_id
        req.selected_grade = scope.grade
        return message

    @staticmethod
    def _resolve_primary_topic(db, req, message):
        """Use the grounded book topic, not the learner's raw words, as the
        roadmap request. LS-captured suggestions may still carry a vague title
        like «فصل‌هایی که داری رو بهم بده»; the evidence sources of that answer
        name the actual lesson/chapter to build from."""
        primary_scope = getattr(req, "_primary_scope", None)
        if not primary_scope or message is None:
            return None
        from ai.primary.scope import Scope
        from backend.app.services.primary.access import load_primary_release
        from backend.app.services.primary.topics import resolve_primary_topic
        sources = ((getattr(message, "evidence", None) or {}).get("sources") or [])
        topic, _meta_only = resolve_primary_topic(
            Scope(**primary_scope), sources, load_primary_release())
        return topic

    @staticmethod
    def _roadmap_request(title: str, subject: str,
                         user_id: str) -> GenerateRoadmapRequest:
        """Keep tutor subject scope without silently selecting its first book."""
        request = GenerateRoadmapRequest(
            user_request=title,
            role="student",
            metadata={"subject": subject},
        )
        request.user_id = user_id
        return request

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
