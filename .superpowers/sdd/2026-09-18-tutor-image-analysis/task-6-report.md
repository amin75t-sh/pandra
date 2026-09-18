# Task 6 report: ImageReadingService — image message produces a pending reading

## What was implemented

Followed the brief's steps in order (TDD): wrote the failing tests, watched them
fail with the exact `ModuleNotFoundError` the brief predicted, then implemented.

1. **`backend/app/services/image_reading_service.py`** (new) — `ImageReadingService`
   with `read(attachment, *, subject, user_text)` and `revise(previous, correction,
   *, subject)`, and `ImageUnreadable(Exception)` carrying a Persian `.message`.
   Copied verbatim from the brief.

2. **`backend/app/schemas/tutor.py`**:
   - New `ImageReading` model (`kind, reading, subject, data, verbatim, query,
     unclear, status`).
   - `ChatMessage` gained `attachment_url: Optional[str]` and
     `image_reading: Optional[ImageReading]`.
   - `PostMessageRequest` rewritten: `text: str = ""`, `attachment_id: Optional[str]
     = None`, with a `model_validator(mode="after")` rejecting the pair only when
     BOTH are empty (Persian message `"پیام خالی است."`). This is the only
     `model_validator` in the schemas module — see "Concern" below re: a bug it
     exposed in `main.py`.

3. **`backend/app/repositories/tutor_repository.py`**:
   - `add_message` gained `image_reading` / `image_reading_status` kwargs, passed
     through to the `TutorMessage(...)` constructor.
   - `to_chat_message` converted from `@staticmethod` to an instance method
     (`def to_chat_message(self, m)`), so it can call `self.attachment_for_message(m.id)`.
     It now rehydrates `image_reading` (when both the JSON blob and its status
     column are set) and resolves `attachment_url` via `attachment_store.signed_path`
     when an attachment is linked to the message.

4. **`backend/app/services/tutor_service.py`**:
   - `post_message` signature gained `attachment_id: str | None = None`.
   - New image branch inserted immediately after `clean = text.strip()`,
     **before** `_grade_pending_quiz`: when `attachment_id` is present, any open
     quiz is retired (`set_quiz_status(..., "skipped")`) and control passes to
     the new `_post_image_message`.
   - `_post_image_message`: validates ownership (`attachment.user_id != user.id`
     → `ValueError`) and single-use (`attachment.message_id is not None` →
     `ValueError`), calls `ImageReadingService().read(...)` **before** writing
     anything, then persists the user message, links the attachment, titles the
     session, and persists the AI reading card (`image_reading_status="pending"`).
     Nothing is written if `read()` raises.
   - `_reading_card_text` (plain-text fallback) and `subject_mismatch` (unused by
     this task — see concerns) added per the brief, verbatim.
   - `_msg_out` converted from `@staticmethod` to an instance method calling
     `self.repo.to_chat_message(m)` (the repository is no longer touched
     statically).

5. **`backend/app/api/routes/tutor.py`**: `post_message` route passes
   `attachment_id=req.attachment_id`; added `except ImageUnreadable` (422,
   `IMAGE_UNREADABLE`) and `except VisionError` (`llm_error`, 502) **above** the
   existing `except (ValueError, TypeError)`.

6. **`backend/tests/test_image_reading_service.py`** (new) — the four tests from
   the brief, verbatim.

7. **`backend/tests/test_tutor.py`** — added:
   - `import backend.app.models.tutor_attachment` (see "collateral fix" below).
   - An `_setup` fixture addition pointing `settings.ATTACHMENT_DIR` at `tmp_path`
     and setting `ATTACHMENT_URL_SECRET`.
   - Helpers `_upload(h)` (real upload via `/uploads`) and `_fake_read(...)`.
   - 7 new tests: empty-text-no-attachment rejection, image-with-empty-caption
     happy path (asserts vision called exactly once), `ImageUnreadable` → 422 +
     nothing persisted, `VisionError` → 502 + nothing persisted, image retires a
     pending quiz instead of grading it, reusing an already-linked attachment is
     rejected, and the ownership regression test described below.

## The carried-over ownership defect

`TutorRepository.link_attachment` still performs no ownership check — confirmed
by reading it again. The guard is on the call path instead:
`_post_image_message` checks `attachment.user_id != user.id` and raises before
ever calling `self.repo.link_attachment(...)`. Added
`test_second_user_cannot_attach_another_users_upload`: user A uploads, user B
tries to attach it to B's own message — asserts the request fails (502, since
the `ValueError` falls into the generic `except (ValueError, TypeError)` →
`llm_error`), that the attachment stays unlinked (`attachment_url` stays null
on every message in B's session), and that user A can still use their own
attachment afterwards.

## `to_chat_message` call sites (grepped `to_chat_message(` across the whole repo)

Only two, both already listed by the brief:
- `backend/app/repositories/tutor_repository.py:194` — the definition itself.
- `backend/app/services/tutor_service.py:589` (`_msg_out`) — the only caller.
  Updated to `self.repo.to_chat_message(m)`. No test file or other module called
  it directly.

## TDD evidence

RED (Step 2, before the service existed):
```
$ rtk proxy python -m pytest backend/tests/test_image_reading_service.py -v
...
ModuleNotFoundError: No module named 'backend.app.services.image_reading_service'
=========================== short test summary info ============================
ERROR backend/tests/test_image_reading_service.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
```

GREEN (Step 8, after full implementation) — target command from the task:
```
$ rtk proxy python -m pytest backend/tests/test_image_reading_service.py backend/tests/test_tutor.py -v
backend/tests/test_image_reading_service.py::test_read_passes_base64_and_subject_through PASSED
backend/tests/test_image_reading_service.py::test_unreadable_kind_raises_a_persian_error PASSED
backend/tests/test_image_reading_service.py::test_vision_error_propagates PASSED
backend/tests/test_image_reading_service.py::test_revise_rebuilds_the_query PASSED
backend/tests/test_tutor.py::test_subjects_requires_auth PASSED
backend/tests/test_tutor.py::test_subjects_reports_availability FAILED   <- pre-existing
backend/tests/test_tutor.py::test_all_tutor_endpoints_require_auth PASSED
backend/tests/test_tutor.py::test_create_session_and_idempotency PASSED
backend/tests/test_tutor.py::test_unavailable_subject_rejected FAILED    <- pre-existing
...
backend/tests/test_tutor.py::test_empty_text_with_no_attachment_is_rejected PASSED
backend/tests/test_tutor.py::test_image_with_no_caption_produces_a_pending_reading PASSED
backend/tests/test_tutor.py::test_unreadable_image_returns_422_and_persists_nothing PASSED
backend/tests/test_tutor.py::test_vision_error_maps_to_llm_provider_error_and_persists_nothing PASSED
backend/tests/test_tutor.py::test_image_message_retires_a_pending_quiz_instead_of_grading_it PASSED
backend/tests/test_tutor.py::test_reusing_an_already_linked_attachment_is_rejected PASSED
backend/tests/test_tutor.py::test_second_user_cannot_attach_another_users_upload PASSED
...
backend/tests/test_tutor.py::test_post_message_includes_roadmap_suggestion FAILED  <- pre-existing
backend/tests/test_tutor.py::test_message_stream_emits_tokens_and_done FAILED       <- pre-existing
...
========================= 4 failed, 49 passed in ~2s =========================
```
All 4 remaining failures were verified (below) to already exist on this branch
before any of my edits, unrelated to attachments/images.

## Regression check (full backend/tests suite, name-diffed, not just counted)

Baseline (before any change, `rtk proxy python -m pytest backend/tests -q`):
`36 failed, 464 passed`.

After all changes: `36 failed, 475 passed` (11 new tests: 4 in
`test_image_reading_service.py` + 7 in `test_tutor.py`).

```
$ diff baseline_failures.txt after_failures.txt   # sorted `FAILED ...` lines
(no output — exit 0, the two lists are byte-identical)
```
Confirmed the failing **names**, not just the count, are unchanged — no
coincidental one-for-one swap.

## Collateral fixes (outside the brief's five files) — flagging for review

1. **`backend/tests/test_tutor.py`**: added
   `import backend.app.models.tutor_attachment  # noqa: F401`. Without it,
   running `test_tutor.py` in isolation (or paired only with
   `test_image_reading_service.py`, exactly the task's mandated test command)
   throws `sqlalchemy.exc.InvalidRequestError: ... failed to locate a name
   ('TutorAttachment')` on the very first `TutorSession`/`TutorMessage`
   construction. This is an SQLAlchemy mapper-configuration ordering bug: the
   `TutorMessage.attachments` relationship references `"TutorAttachment"` by
   string, and nothing in `test_tutor.py` imported that model. It was *latent*
   before this task (nothing in `test_tutor.py` touched attachments), and this
   task's own change to `to_chat_message` (it now always calls
   `self.attachment_for_message(m.id)`) makes every test in the file depend on
   the model being registered. `test_vision_reader.py` and
   `test_tutor_upload_api.py` already carry this same import — I only brought
   `test_tutor.py` in line with that existing pattern. Verified this failure
   reproduces identically on `git stash` (pre-task) when running
   `test_tutor.py` alone, so it is not something I introduced; it's something
   this task's own code path newly requires to be fixed for the mandated test
   command to be meaningful.

2. **`backend/app/main.py`**: `_req_validation` and `_resp_validation` now wrap
   `exc.errors()` in `jsonable_encoder(...)` before handing it to
   `api_error_response` (plain `JSONResponse` → stdlib `json.dumps`). Root
   cause: `PostMessageRequest`'s `model_validator(mode="after")` — written
   exactly as the brief specifies — raises a bare `ValueError("پیام خالی
   است.")`. Pydantic v2 embeds the *exception object itself* at
   `errors()[0]['ctx']['error']`, which `json.dumps` cannot serialize, turning
   what should be a 400 into an unhandled 500. Reproduced directly:
   ```
   >>> PostMessageRequest(text='')
   ... TypeError: Object of type ValueError is not JSON serializable
   ```
   `PostMessageRequest` is the **first** schema in this codebase to use
   `model_validator` (grepped `model_validator` across
   `backend/app/schemas/*.py` — one hit, this one), so the bug was real but
   unreachable before this task. `jsonable_encoder` is FastAPI's own answer to
   exactly this problem and is what FastAPI's default handler uses internally;
   swapping it in here doesn't change the shape of any already-serializable
   error (verified: no test asserts on the `errors` payload shape, and the full
   suite's failing-test set is unchanged before/after). Adjusted my own new test
   (`test_empty_text_with_no_attachment_is_rejected`) to assert `400
   BAD_REQUEST`, matching this app's existing convention for request-body
   validation failures (see `test_invalid_subject_rejected`,
   `test_unavailable_subject_rejected`, etc., which is `400`, not FastAPI's
   default `422`).

Both changes are minimal, generic, and outside the five files the brief lists —
flagging explicitly since "the brief's exact values are authoritative" and I
want this decision visible for review rather than silently bundled in.

## Self-review findings

- `TutorService.subject_mismatch` (added verbatim per the brief) is not called
  anywhere yet — it is presumably wired into the confirmation flow in the next
  task (task 7). Left as-is since the brief asked for it verbatim; flagging so
  it isn't mistaken for dead code left by me.
- `ImageUnreadable` is imported into `tutor_service.py` per the brief's Step 6
  instructions but never referenced there directly (it propagates up from
  `ImageReadingService.read()` uncaught, and is caught in `routes/tutor.py`,
  which imports it independently). This is an unused import by a strict
  linter's standard; kept because the brief states the import verbatim and it
  costs nothing at runtime. Not something I'd leave in of my own accord on a
  from-scratch design, but the brief is authoritative here.
- The frontend (`front/curve/src/shared/api/tutorApi.ts`) does not yet declare
  `attachment_id` on `postSessionMessage`, nor `attachment_url` / `image_reading`
  on `ChatMessage` — grepped and confirmed absent. CLAUDE.md says the frontend
  is the source of truth for these shapes, but for this feature the frontend
  clearly hasn't caught up yet (no PR in this branch's history touches it). Not
  fixed here since it's outside the five files and out of this task's stated
  scope ("does NOT build confirmation or answering") — flagging as a probable
  gap for a later frontend-facing task.
- Verified nothing-persisted-on-failure behavior with a real assertion (not just
  status code): both the `ImageUnreadable` and `VisionError` tests re-fetch
  `/messages` after the failing POST and assert every remaining message is the
  ephemeral opener (`id is None`), matching the same pattern already used by
  `test_provider_rate_limit_maps_to_429`.
- Fixed a footgun in my own first draft of
  `test_image_message_retires_a_pending_quiz_instead_of_grading_it`: initially
  tried to open a quiz through the real `/messages` → intent-classifier →
  `quiz_reply` path, which is network-dependent and doesn't reach `quiz_reply`
  at all when the classifier's own network call fails (it falls back to
  `RAG_QUESTION`, not `QUIZ_REQUEST`). Rewrote to seed the pending quiz directly
  via `TutorRepository.add_message(..., quiz=..., quiz_status="asked")`, which
  tests the thing this task actually owns (the retire-on-image branch) instead
  of re-testing intent classification.
- Also had to use a **fresh** `TutorRepository(_TestSession())` instance to
  re-read the quiz message's status after the API call, since the first `repo`
  instance's SQLAlchemy identity map still held the pre-request Python object
  and doesn't see the other session's commit without a fresh query.

## Commands run for evidence (paste-verifiable)

```
rtk proxy python -m pytest backend/tests/test_image_reading_service.py -v          # RED then GREEN
rtk proxy python -m pytest backend/tests/test_image_reading_service.py backend/tests/test_tutor.py -v
rtk proxy python -m pytest backend/tests -q                                        # full-suite regression check
```

## Files changed

- `backend/app/services/image_reading_service.py` (new)
- `backend/app/services/tutor_service.py`
- `backend/app/schemas/tutor.py`
- `backend/app/repositories/tutor_repository.py`
- `backend/app/api/routes/tutor.py`
- `backend/app/main.py` (collateral fix, see above)
- `backend/tests/test_image_reading_service.py` (new)
- `backend/tests/test_tutor.py`
