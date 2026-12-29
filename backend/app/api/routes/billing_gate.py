#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The paywall gate, and the map that makes it default-deny.

`ROUTE_GATING` answers one question: is this route gated? A route's value is
one of three shapes, and the shape is the contract Tasks 6/7 build against —
do not pattern-match one onto another:

- a plain feature-key string (from `features.py`) — gated AND chargeable.
  The handler wraps its billable work in `EntitlementService.reserve(user.id,
  key)`, which charges BEFORE the work and refunds if it raises. Never charge
  after the work: N concurrent requests all pass a pre-check, all get the
  work, and only one pays.
- `HANDLER_RESOLVED` — gated, but which key applies is a property of the
  REQUEST BODY, not the path, so the map cannot name it. Right now exactly
  one route needs this: POST .../messages is `tutor.message` or
  `tutor.image_read` depending on whether `attachment_id` is set. The
  handler resolves the key itself and is responsible for charging it.
- `CheckOnly(feature_key)` — gated with a FIXED key known from the path
  alone, but this specific route must NEVER charge it. `gate(feature_key)`
  is the right (and only) dependency for these — checked before the
  request, consumed nowhere. Conflating this with HANDLER_RESOLVED is the
  bug this split exists to prevent: an implementer who sees "the handler
  resolves it" on `uploads` and pattern-matches the messages route's
  resolve-then-consume shape onto it would start charging at upload time,
  directly contradicting the comment on that entry (a learner who uploads
  and changes their mind must not pay). `CheckOnly` makes that impossible
  to do by accident — there's no key for the handler to "resolve" because
  it's already sitting right there, unconsumable by construction.

The companion test in test_billing_route_coverage.py walks `app.routes` and
fails if any route is in neither table. That is what keeps the next expensive
endpoint from being silently free.
"""
from dataclasses import dataclass

from fastapi import Depends
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.api.routes.auth import get_current_user
from backend.app.services.billing.entitlement_service import EntitlementService
from backend.app.services.billing.features import (
    ADAPTIVE_GENERATE, DAILY_CHALLENGE, ROADMAP_GENERATE, ROADMAP_NODE,
    TUTOR_IMAGE_READ, TUTOR_MESSAGE)


class _HandlerResolved:
    """Sentinel: gated, and the handler decides which key — because the
    request BODY decides, not the path. If you know the key from the path
    alone, this is the wrong marker; use `CheckOnly` instead."""
    def __repr__(self) -> str:
        return "HANDLER_RESOLVED"


HANDLER_RESOLVED = _HandlerResolved()


@dataclass(frozen=True)
class CheckOnly:
    """Gated with a FIXED, known-from-the-path key that this route must
    never charge. Use `gate(feature_key)` here; never call
    `EntitlementService.consume` on a CheckOnly route — the charge belongs
    to whichever other route actually does the billable work (or nothing
    ever consumes it, as with the pre-generated daily challenge)."""
    feature_key: str

# Verified against app.routes — the spec appendix guessed these wrong.
_TUTOR = "/api/app/tutor"
_ROADMAPS = "/api/roadmaps"
_LEARN = "/api/adaptive-sessions"

ROUTE_GATING: dict[tuple[str, str], object] = {
    # -- tutor ---------------------------------------------------------------
    # body-dependent: an attachment makes this an image read, not a message
    ("POST", f"{_TUTOR}/sessions/{{session_id}}/messages"): HANDLER_RESOLVED,
    ("POST", f"{_TUTOR}/turns"): HANDLER_RESOLVED,
    ("POST", f"{_TUTOR}/sessions/{{session_id}}/messages/stream"): TUTOR_MESSAGE,
    # check only, charged at the read: a learner who uploads and then changes
    # their mind should not pay, but one with no image entitlement at all should
    # be told here rather than after the upload
    ("POST", f"{_TUTOR}/uploads"): CheckOnly(TUTOR_IMAGE_READ),
    # check only, charged when the transcribed message is actually posted
    ("POST", f"{_TUTOR}/voices"): CheckOnly(TUTOR_MESSAGE),
    ("POST", f"{_TUTOR}/sessions/{{session_id}}/messages/{{message_id}}/accept-roadmap"):
        ROADMAP_GENERATE,

    # -- roadmaps ------------------------------------------------------------
    ("POST", f"{_ROADMAPS}/generate"): ROADMAP_GENERATE,
    ("POST", f"{_ROADMAPS}/generate/stream"): ROADMAP_GENERATE,
    ("POST", f"{_ROADMAPS}/generate/structure"): ROADMAP_GENERATE,
    ("POST", f"{_ROADMAPS}/{{roadmap_id}}/rebuild"): ROADMAP_GENERATE,
    ("POST", f"{_ROADMAPS}/{{roadmap_id}}/items/{{node_id}}/detail"): ROADMAP_NODE,
    ("POST", f"{_ROADMAPS}/{{roadmap_id}}/items/{{node_id}}/lesson"): ROADMAP_NODE,
    ("POST", f"{_ROADMAPS}/{{roadmap_id}}/items/{{node_id}}/quiz"): ROADMAP_NODE,

    # -- adaptive learning ---------------------------------------------------
    # Three routes queue/run a generation and are charged: the two job-queuing
    # routes below, plus diagnostic/start. An earlier version of this comment
    # claimed starting a session was a FIXED three-call sequence (create,
    # diagnostic start, diagnostic submit) and left `start` CheckOnly on that
    # basis — that premise was false: `create_session` is a bare INSERT and
    # `submit` accepts (and terminalizes on) an empty answer list, both
    # CheckOnly, so `create → start → create → start …` or
    # `submit → start → submit → start …` was unbounded free generation with
    # `start` uncharged. `DiagnosticService.start` is idempotent (a pending,
    # unsubmitted attempt is handed back rather than regenerated), and the
    # route only calls `consume` on the call that actually generated — so an
    # honest learner still pays exactly one unit per diagnostic they receive,
    # and paying nothing to re-open it. With `start` metered, `create_session`
    # and `submit` buy nothing by themselves and stay CheckOnly.
    ("POST", f"{_LEARN}/{{session_id}}/roadmap/generate"): ADAPTIVE_GENERATE,
    ("POST", f"{_LEARN}/{{session_id}}/nodes/{{node_id}}/lesson"): ADAPTIVE_GENERATE,
    ("POST", _LEARN): CheckOnly(ADAPTIVE_GENERATE),
    ("POST", f"{_LEARN}/{{session_id}}/diagnostic/start"): ADAPTIVE_GENERATE,
    ("POST", f"{_LEARN}/{{session_id}}/diagnostic/submit"): CheckOnly(ADAPTIVE_GENERATE),
    ("POST", f"{_LEARN}/{{session_id}}/adaptation-proposals/generate"): CheckOnly(ADAPTIVE_GENERATE),

    # -- daily challenge -----------------------------------------------------
    # check only: the worker pre-generates it, so charging per GET would bill a
    # learner for refreshing the page
    ("GET", "/api/daily-challenge"): CheckOnly(DAILY_CHALLENGE),

    # -- final exam bank -----------------------------------------------------
    # handler-resolved: a FREE exam is not gated at all, and a paid one is
    # charged only on the learner's first open of that exam — whether to check
    # and whether to charge both depend on the exam row, not the path.
    ("POST", "/api/final-exams/{exam_id}/attempts"): HANDLER_RESOLVED,
}

EXEMPT_ROUTES: frozenset[tuple[str, str]] = frozenset({
    # -- auth: unauthenticated or account plumbing, not app features --------
    ("GET", "/api/auth/me"),
    ("PATCH", "/api/auth/me"),
    ("POST", "/api/auth/request-otp"),
    ("POST", "/api/auth/verify-otp"),

    # -- catalog: static book list ------------------------------------------
    ("GET", "/api/catalog/books"),

    # -- account: settings/focus/notifications/achievements/quiz-results/
    #    profile — read/write of the learner's own account state, no LLM ---
    ("GET", "/api/app/settings"),
    ("PATCH", "/api/app/settings"),
    ("GET", "/api/app/focus/sessions"),
    ("POST", "/api/app/focus/sessions"),
    ("PATCH", "/api/app/focus/sessions/{session_id}"),
    ("GET", "/api/app/focus/summary"),
    ("GET", "/api/app/notifications"),
    ("POST", "/api/app/notifications/read-all"),
    ("POST", "/api/app/notifications/seen"),
    ("DELETE", "/api/app/notifications/{notification_id}"),
    ("POST", "/api/app/notifications/{notification_id}/read"),
    ("GET", "/api/app/achievements"),
    ("GET", "/api/app/quiz-results"),
    ("POST", "/api/app/quiz-results"),
    ("GET", "/api/app/profile"),

    # -- referral: codes and claim, no LLM --
    ("GET", "/api/referral"),
    ("GET", "/api/referral/check"),
    ("POST", "/api/referral/claim"),

    # -- progress: XP ledger, not a generative feature -----------------------
    ("GET", "/api/progress"),
    ("GET", "/api/progress/events"),

    # -- tutor: session/attachment CRUD and reads, no LLM (verified against
    #    tutor.py: list_subjects/list_sessions/create_session/delete_session/
    #    get_messages/serve_attachment are all plain repo reads or writes) --
    ("GET", "/api/app/tutor/subjects"),
    ("GET", "/api/app/tutor/sessions"),
    ("POST", "/api/app/tutor/sessions"),
    ("GET", "/api/app/tutor/turns/{request_id}"),
    ("PATCH", "/api/app/tutor/sessions/{session_id}/subject"),
    ("DELETE", "/api/app/tutor/sessions/{session_id}"),
    ("GET", "/api/app/tutor/sessions/{session_id}/messages"),
    # serves a previously-stored image by signed URL — no LLM, no re-read of
    # anything gated; the read that matters (the vision call) already
    # happened at upload/confirm time
    ("GET", "/api/app/tutor/attachments/{attachment_id}"),
    # serves a previously-stored voice clip by signed URL — no LLM, no billing
    ("GET", "/api/app/tutor/voices/{voice_id}"),
    # skip_reading only flips image_reading_status to "skipped" — terminal,
    # no answer is generated
    ("POST", "/api/app/tutor/sessions/{session_id}/messages/{message_id}/skip-reading"),
    # Exempt on purpose, NOT because it's cheap: TutorService.confirm_reading
    # -> _answer_from_reading DOES call the RAG/LLM pipeline
    # (TutorRagService.generate_image_teaching_reply), and the handler catches
    # RateLimitError/URLError and raises llm_error on failure. Ruled exempt anyway for two reasons, so this isn't
    # re-litigated from the LLM-call fact alone:
    #   1. It's strictly one-shot — set_image_reading(..., "confirmed") flips
    #      the pending guard BEFORE the LLM call, so a retry/replay hits
    #      "reading is not pending" (ValueError) rather than a second free
    #      generation. There is no way to call this twice for one paid read.
    #   2. The unit a learner buys is "one image question answered", not
    #      "one OCR" — it's already charged as tutor.image_read at
    #      POST .../messages (the attachment_id branch). Charging a second
    #      key here would strand a learner with image quota left but chat
    #      quota spent: pay for the reading, confirm it, then 402 instead of
    #      the answer already paid for. Admins compensate for the cost
    #      asymmetry by setting tutor.image_read caps lower than
    #      tutor.message ones.
    ("POST", "/api/app/tutor/sessions/{session_id}/messages/{message_id}/confirm-reading"),
    # decline_roadmap_suggestion only flips a status column — terminal
    ("POST", "/api/app/tutor/sessions/{session_id}/messages/{message_id}/decline-roadmap"),

    # -- daily challenge: worker-only generation, cheap reads/grading -------
    # worker calls this, not the user (require_internal_token, no learner auth)
    ("POST", "/internal/daily-challenge/generate"),
    # win-back planner: worker-only batch, no learner auth, no LLM
    ("POST", "/internal/winback/tick"),
    # win-back click beacon: writes one event row, no LLM, no entitlement
    ("POST", "/api/app/winback/click/{send_id}"),
    # DailyChallengeService.submit_answer only grades against a stored
    # correct_index and awards XP — no generation
    ("POST", "/api/daily-challenge/{challenge_id}/answers"),

    # -- final exam bank: reads, grading and snapshots of already-opened
    #    attempts. chapter-attempts requires entitlement (402 otherwise) and
    #    never charges; figures are access-checked by the service but serving
    #    a stored file costs nothing.
    ("GET", "/api/final-exams/catalog"),
    ("POST", "/api/final-exams/chapter-attempts"),
    # records which single exam per subject a non-subscriber opens for free —
    # a choice, not a charge; the open itself is the gated call
    ("POST", "/api/final-exams/{exam_id}/free-pick"),
    ("GET", "/api/final-exams/attempts/{attempt_id}"),
    ("POST", "/api/final-exams/attempts/{attempt_id}/finish"),
    ("POST", "/api/final-exams/attempts/{attempt_id}/questions/{question_id}/reveal"),
    ("PUT", "/api/final-exams/attempts/{attempt_id}/scores"),
    ("GET", "/api/final-exams/attempts"),
    ("POST", "/api/final-exams/attempts/{attempt_id}/pause"),
    ("POST", "/api/final-exams/attempts/{attempt_id}/resume"),
    ("PUT", "/api/final-exams/attempts/{attempt_id}/flags"),
    ("PUT", "/api/final-exams/attempts/{attempt_id}/grades"),
    ("POST", "/api/final-exams/attempts/{attempt_id}/questions/{question_id}/reviewed"),
    # opens (or reuses) a tutor chat; each message is charged by the tutor's
    # own routes, opening it costs nothing
    ("POST", "/api/final-exams/attempts/{attempt_id}/questions/{question_id}/chat"),
    # a learner flagging a wrong question — never metered
    ("POST", "/api/final-exams/attempts/{attempt_id}/questions/{question_id}/report"),
    ("GET", "/api/final-exams/figures/{exam_id}/{name}"),

    # -- generation jobs: quota-ing the poll would kill a job mid-flight ----
    ("GET", "/api/generation-jobs/{job_id}"),
    ("GET", "/api/generation-jobs/{job_id}/events"),

    # -- health probe ---------------------------------------------------------
    ("GET", "/health"),

    # -- roadmaps: reads of already-generated content, grading, and debug ---
    ("GET", "/api/roadmaps"),
    ("GET", "/api/roadmaps/{roadmap_id}"),
    ("DELETE", "/api/roadmaps/{roadmap_id}"),
    ("GET", "/api/roadmaps/{roadmap_id}/items/{node_id}/lesson"),
    ("GET", "/api/roadmaps/{roadmap_id}/items/{node_id}/quiz"),
    # LearningRewardService: server-graded quiz answer / lesson completion,
    # no generation
    ("POST", "/api/roadmaps/{roadmap_id}/items/{node_id}/quiz/answer"),
    ("POST", "/api/roadmaps/{roadmap_id}/items/{node_id}/complete"),
    # RoadmapRagContextService.retrieve is retrieval-only (no LLM call) and is
    # a debug/preview tool, not a learner-facing feature
    ("POST", "/api/roadmaps/{roadmap_id}/items/{node_id}/rag-context"),
    ("GET", "/api/roadmaps/debug/book-index"),
    ("GET", "/api/roadmaps/debug/runtime"),

    # -- billing: the paywall's own endpoints — gating them would lock a
    #    learner out of the very screen that sells them a way in -----------
    ("GET", "/api/app/billing/plans"),
    # a read-only preview of a code: writes no order, reserves no slot, and a
    # learner with no plan at all must be able to see what a code would do
    ("POST", "/api/app/billing/discount/validate"),
    ("POST", "/api/app/billing/checkout"),
    ("GET", "/api/app/billing/callback/{gateway}"),
    ("GET", "/api/app/billing/me"),
    # Android apps confirming store purchases: paying is not metered.
    ("POST", "/api/app/billing/bazaar/verify"),
    ("POST", "/api/app/billing/myket/verify"),
    # What an order buys, for the Android app. No bearer, like the verify
    # routes: the unguessable order id is the credential. Nothing is metered.
    ("GET", "/api/app/billing/orders/{order}/purchase"),

    # -- push devices: plumbing, not a feature anyone pays for. `register` has
    # no session to meter against at all, and gating `claim` would mean a
    # learner on the free plan could never receive a targeted push -----------
    ("POST", "/api/app/devices/register"),
    ("POST", "/api/app/devices/claim"),
    ("POST", "/api/app/devices/unlink"),

    # -- frontend releases: the update check runs before sign-in (it has to
    # reach the login screens) and the register hook is the nginx container,
    # not a learner (require_release_token) — nothing here is metered --------
    ("GET", "/api/app/version"),
    ("POST", "/internal/app-releases"),

    # -- adaptive learning: reads of already-generated content, grading -----
    ("GET", "/api/adaptive-sessions"),
    ("GET", "/api/adaptive-sessions/{session_id}"),
    ("GET", "/api/adaptive-sessions/{session_id}/roadmap/preview"),
    ("GET", "/api/adaptive-sessions/{session_id}/roadmap/active"),
    ("GET", "/api/adaptive-sessions/{session_id}/lesson/current"),
    ("GET", "/api/adaptive-sessions/{session_id}/adaptation-proposals/current"),
    # skip_diagnostic only records a self-declared level, no generation
    ("POST", "/api/adaptive-sessions/{session_id}/diagnostic/skip"),
    ("POST", "/api/adaptive-sessions/{session_id}/roadmap/activate"),
    ("POST", "/api/adaptive-sessions/{session_id}/stages/{stage_id}/attempts"),
    ("POST", "/api/adaptive-sessions/{session_id}/stages/{stage_id}/complete"),
    # AdaptationService.apply_proposal activates an already-built proposal —
    # AdaptationService.build_proposal (the route that creates it) is
    # deterministic rule-based scoring too, no LLM call anywhere in this file
    ("POST", "/api/adaptive-sessions/{session_id}/adaptation-proposals/{proposal_id}/apply"),

    # -- activation analytics / feedback / campaigns: no LLM, aggregate or
    #    learner's own consent/click; internal cron endpoints are token-gated --
    ("POST", "/api/app/analytics/events"),
    ("POST", "/api/app/analytics/visits"),
    ("POST", "/api/app/analytics/visits/events"),
    ("POST", "/api/app/analytics/visits/bind"),
    ("POST", "/api/app/feedback/after-first-answer"),
    ("GET", "/api/app/marketing/sms-consent"),
    ("POST", "/api/app/marketing/sms-consent"),
    ("GET", "/api/app/marketing/sms-opt-out"),
    ("POST", "/api/app/campaigns/click/{delivery_id}"),
    ("GET", "/internal/analytics/activation-report"),
    ("GET", "/internal/analytics/feedback-summary"),
    ("GET", "/internal/analytics/gift-funnel"),
    ("POST", "/internal/campaigns/tick"),
    ("POST", "/internal/free-credit/monthly-batch"),
    # -- primary education V2 static/capabilities reads (no generation) -------
    ("GET", "/api/auth/capabilities"),
    ("POST", "/api/auth/grade-interest"),
    ("GET", "/api/app/tutor/primary-figures/{release_id}/{figure_id}"),
})


def entitlements(db: Session = Depends(get_db)) -> EntitlementService:
    return EntitlementService(db)


def gate(feature_key: str):
    """FastAPI dependency that refuses with 402 — and never charges.

    It is a courtesy, not the paywall: a pre-check every concurrent request
    passes alike. This is the ONLY dependency a `CheckOnly(key)` route should
    use — pass its `feature_key` straight through and never charge after it.
    Routes mapped to a plain feature-key string, or that resolve one via
    `HANDLER_RESOLVED`, charge in the handler with `EntitlementService.
    reserve` around the work (charge first, refund on failure); `gate()` in
    front of them only answers earlier.
    """
    def _dep(user=Depends(get_current_user),
             svc: EntitlementService = Depends(entitlements)):
        svc.check(user.id, feature_key)
        return user
    return _dep
