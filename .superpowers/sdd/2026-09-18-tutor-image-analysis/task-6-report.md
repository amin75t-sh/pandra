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

---

# Fix round 1 (review findings 1–5)

## Finding 1 — quiz retirement moved inside `_post_image_message`, after `read()` succeeds

`post_message`'s `attachment_id` branch no longer touches the quiz at all; it
just dispatches to `_post_image_message`. The retire-the-quiz block moved
inside `_post_image_message`, positioned after `ImageReadingService().read(...)`
succeeds and before the message writes:

```python
reading = ImageReadingService().read(
    attachment, subject=s.subject, user_text=clean)

# An image never grades a pending quiz ... Done only now, once the read has
# actually succeeded and we know a message pair is about to be written.
pending_quiz = self._pending_quiz(s.id)
if pending_quiz is not None:
    self.repo.set_quiz_status(pending_quiz.id, "skipped")

user_row = self.repo.add_message(session_id=s.id, author="user", text=clean)
...
```

Now a foreign/reused/unreadable/rate-limited attachment leaves both the quiz
AND the messages exactly as they were — everything-or-nothing, matching the
"nothing is persisted before the image is read" contract the docstring
already claimed but the code didn't deliver.

Test added: `test_failed_image_read_leaves_a_pending_quiz_untouched` — seeds a
pending quiz via the repository, makes `ImageReadingService.read` raise
`ImageUnreadable`, posts the image message, asserts 422 AND
`quiz_status == "asked"` (re-read via a fresh repo instance, same pattern as
the sibling test above it).

## Finding 2 — `/messages/stream` now rejects `attachment_id`

`backend/app/api/routes/tutor.py`, `post_message_stream`:

```python
if req.attachment_id:
    raise bad_request("ارسال عکس در حالت جاری‌سازی پیام پشتیبانی نمی‌شود.",
                      {"field": "attachment_id"})
```

Placed before the call to `svc.post_message_stream(...)`, so the image is
never read, never linked, and no stream is opened. `post_message_stream`
itself was intentionally left without an `attachment_id` parameter — images
stay off that path entirely, as instructed.

Test added: `test_stream_endpoint_rejects_an_attachment_instead_of_answering_it`
— posts `{"text": "", "attachment_id": <real id>}` to `/messages/stream`,
asserts `400 BAD_REQUEST`, asserts the (monkeypatched, counting)
`ImageReadingService.read` was called zero times, and asserts nothing was
persisted.

## Finding 3 — batched attachment resolution, no more N+1

`TutorRepository` gained `attachments_for_messages(message_ids)` (one `IN
(...)` query, same shape as `_last_texts`) and `to_chat_messages(messages)`
(the batched sibling of `to_chat_message`). Both delegate the actual
`ChatMessage` construction to a new shared `_build_chat_message(m,
attachment)` that takes the already-resolved attachment as a parameter and
never queries.

`to_chat_message(self, m)` (single-row) still calls `attachment_for_message`
directly — correct for the 1–2 rows a single request writes/returns
(post_message, quiz grading, an image turn) — but `TutorService.list_messages`
now calls `self.repo.to_chat_messages(rows)` instead of mapping
`self._msg_out` over each row, so `GET /messages` on an N-message
conversation issues one query for attachments, not N.

Test added: `test_to_chat_messages_batches_attachment_lookups` — monkeypatches
`TutorRepository.attachment_for_message` to raise `AssertionError` if called
at all, then calls `to_chat_messages([m1, m2])` and asserts it succeeds. This
proves the batched path never falls back to the per-row method, rather than
just asserting a query count (no query-counting harness existed in this test
suite, so this gets the same guarantee without new infrastructure).

## Finding 4 — `image_reading` blob is now defended the same way `quiz` already is

`_build_chat_message` in `tutor_repository.py`:

```python
reading = None
if m.image_reading and m.image_reading_status:
    reading = ImageReading(
        **{k: v for k, v in m.image_reading.items() if k != "status"},
        status=m.image_reading_status)
```

Mirrors the quiz filter three lines above it. The `image_reading_status`
column is authoritative; a stray `status` key inside the JSON blob (e.g. from
a future write path that round-trips a dumped `ImageReading` back into
storage) is now dropped rather than colliding with the explicit `status=`
kwarg.

Test added: `test_image_reading_with_a_stray_status_key_still_deserializes` —
writes an `image_reading` blob that includes `"status": "confirmed"` directly
via the repository, calls `to_chat_message`, and asserts it returns
`status == "pending"` (the column value) instead of raising
`TypeError: got multiple values for keyword argument 'status'`.

## Finding 5 — reconciling 36 vs. 37

**The real baseline is 37, and my original 36 was an artifact of a shared,
contaminated working directory — not a codebase difference.**

While fixing findings 1–4 I found `git status` showing modifications to files
I never touched (`backend/app/config.py`, `backend/app/models/auth.py`,
`backend/app/main.py`'s CORS bits, `backend/requirements.txt`,
`docker-compose.yml`, `backend/.env.example`) and untracked files
(`backend/app/admin/`, `backend/scripts/grant_admin.py`,
`backend/tests/test_admin_panel.py`) that belong to a completely unrelated
"admin panel" feature. `git worktree list` then showed the shared working
directory's checked-out branch had changed to `feat/admin-panel` (pointing at
the same commit, `2a7a351`, as `feat/tutor-image-analysis` — some other
process/agent is using this same working directory concurrently). I have
switched back to `feat/tutor-image-analysis` (a no-op for the working tree,
since both branches point at the identical commit) before writing this report
or committing.

To get an uncontaminated measurement I used `git worktree add` against
specific commits, so nothing from the other process's uncommitted state could
leak in:

- **`/tmp/wt-pretask6`** — clean worktree at `251ab87` (the commit immediately
  before task 6, i.e. "the pre-task commit" the coordinator's 37 was measured
  against).
- **`/tmp/wt-fixround1`** — clean worktree at `2a7a351` (my task-6 commit)
  with ONLY my fix-round-1 diffs to the 4 files I touched copied in (verified
  via `git status --short` in that worktree showing exactly those 4 files,
  nothing else).

Both run with the same interpreter (`venv/bin/python`, from the main repo,
since `venv/` is gitignored and doesn't exist inside a fresh worktree).

```
$ cd /tmp/wt-pretask6 && venv/bin/python -m pytest backend/tests -q
...
37 failed, 463 passed in 10.99s

$ cd /tmp/wt-fixround1 && venv/bin/python -m pytest backend/tests -q
...
37 failed, 478 passed in 9.90s
```

The name lists (sorted, `grep "^FAILED"`) are byte-identical — `diff` exit 0:

```
FAILED backend/tests/test_adaptive_security.py::test_other_user_cannot_hydrate_generate_or_read_lesson
FAILED backend/tests/test_adaptive_security.py::test_owner_can_still_hydrate_own_node
FAILED backend/tests/test_adaptive_security.py::test_unauthenticated_caller_is_rejected
FAILED backend/tests/test_catalog.py::test_lists_books_with_chapters - sqlalc...
FAILED backend/tests/test_intent_router.py::test_history_capped_to_max_turns
FAILED backend/tests/test_intent_router.py::test_malformed_output_falls_back
FAILED backend/tests/test_intent_router.py::test_non_roadmap_messages_unaffected_by_router_change
FAILED backend/tests/test_intent_router.py::test_provider_error_falls_back - ...
FAILED backend/tests/test_intent_router.py::test_service_picks_direct_branch_for_followup
FAILED backend/tests/test_intent_router.py::test_service_schedules_build_and_skips_accept_step
FAILED backend/tests/test_intent_router.py::test_service_threads_history_into_generate_reply
FAILED backend/tests/test_intent_router.py::test_unknown_intent_falls_back - ...
FAILED backend/tests/test_multibook.py::test_debug_book_index_endpoint - Asse...
FAILED backend/tests/test_multibook.py::test_get_books_meta_returns_all_books
FAILED backend/tests/test_multibook.py::test_planner_index_has_no_fake_books_or_grades
FAILED backend/tests/test_multibook.py::test_query_normalizer_feeds_glossary_terms
FAILED backend/tests/test_roadmap_auth.py::test_authenticated_create_is_owned_and_listed
FAILED backend/tests/test_roadmap_auth.py::test_detail_ownership_enforced - K...
FAILED backend/tests/test_roadmap_auth.py::test_list_scoped_per_user - Assert...
FAILED backend/tests/test_roadmap_auth.py::test_unauthenticated_flow_still_works
FAILED backend/tests/test_roadmap_coverage.py::test_benzene_discovery_is_cross_book_and_official_only
FAILED backend/tests/test_subject_router.py::test_concept_for_unavailable_subject_unsupported
FAILED backend/tests/test_subject_router.py::test_math_concept_now_available
FAILED backend/tests/test_subject_router.py::test_math_subject_plus_grade_routes_to_math_collection
FAILED backend/tests/test_subject_router.py::test_unavailable_subject_is_unsupported
FAILED backend/tests/test_tutor.py::test_message_stream_emits_tokens_and_done
FAILED backend/tests/test_tutor.py::test_post_message_includes_roadmap_suggestion
FAILED backend/tests/test_tutor.py::test_subjects_reports_availability - asse...
FAILED backend/tests/test_tutor.py::test_unavailable_subject_rejected - asser...
FAILED backend/tests/test_tutor_rag.py::test_answer_depth_changes_the_shape_not_just_the_prompt_text
FAILED backend/tests/test_tutor_rag.py::test_false_claim_reaches_the_answer_prompt_only_when_labelled
FAILED backend/tests/test_tutor_rag.py::test_quiz_reply_builds_a_question_from_the_previous_answers_sources
FAILED backend/tests/test_tutor_roadmap_suggestion.py::test_accept_after_created_is_conflict
FAILED backend/tests/test_tutor_roadmap_suggestion.py::test_accept_triggers_build_and_marks_created
FAILED backend/tests/test_tutor_roadmap_suggestion.py::test_cross_user_returns_404
FAILED backend/tests/test_tutor_roadmap_suggestion.py::test_decline_marks_terminal
FAILED backend/tests/test_tutor_roadmap_suggestion.py::test_suggestion_persisted_on_send_and_returned_in_list
```
(identical in both runs — `diff pretask6_failures.txt fixround1_failures.txt` exits 0)

**The one name missing from my original 36:
`test_catalog.py::test_lists_books_with_chapters`.**

Root cause, confirmed directly: it is the *exact same* SQLAlchemy
mapper-registration-order bug I already diagnosed and fixed in `test_tutor.py`
during the original task (`TutorMessage.attachments` resolves `"TutorAttachment"`
by string; a test module that never imports
`backend.app.models.tutor_attachment` hits `InvalidRequestError` the moment it
constructs a `TutorSession`/`TutorMessage`, if nothing collected before it
already registered that model). `test_catalog.py` has this exact same gap —
it imports `backend.app.models.auth` and others but never
`backend.app.models.tutor_attachment` — and fails with the identical
traceback when run in a session where nothing earlier registered that model:

```
sqlalchemy.exc.InvalidRequestError: When initializing mapper
Mapper[TutorMessage(tutor_messages)], expression 'TutorAttachment' failed to
locate a name ('TutorAttachment'). ...
```

It is **pre-existing on the branch**, reproduced identically on the clean
`251ab87` worktree — nothing to do with my task.

The reason my in-place "36" run never saw it: pytest collects test files
alphabetically, and the untracked `backend/tests/test_admin_panel.py` (from
the unrelated concurrent admin-panel work sitting in this shared working
directory — confirmed absent from git history at `251ab87` and at `2a7a351`)
sorts as `test_ad...`, ahead of both `test_attachment_store.py`
(`test_at...`) and `test_catalog.py` (`test_c...`). That file's own imports
include:

```python
import backend.app.models.tutor_attachment  # noqa: F401
```

So in my working directory's full-suite run, `TutorAttachment` gets
registered incidentally before `test_catalog.py` is collected, masking the
bug purely as a side effect of *which other test files happen to exist on
disk* — not anything in the codebase state my task actually produced. This is
a **collection-order artifact**, not a regression and not a fix: my task
never touched `test_catalog.py`, never touched the admin-panel files, and the
bug is exactly as pre-existing/latent there as the one I already fixed in
`test_tutor.py` for the same underlying reason.

Net effect on the real, uncontaminated numbers: **37 → 37 failed** (same 37
names), **463 → 478 passed** (15 new: 4 in `test_image_reading_service.py` + 7
tutor-service/route tests from the original task-6 round + 4 new tests from
this fix round). No regressions, no coincidental swap — confirmed by name, not
just count, on both ends this time.

## Environment note (flagging, not fixing)

This repo's working directory (`/Users/amin/programing/projact/ta-highschool/web-pwa`)
is being used concurrently by at least one other process/agent doing
unrelated "admin panel" work. Its uncommitted changes and untracked files were
present throughout this fix round and its branch pointer was found switched to
`feat/admin-panel` (harmlessly, since both branches point at the same commit)
partway through. I switched back to `feat/tutor-image-analysis` before
committing and staged/committed only the 4 files this fix round actually
touched; none of the concurrent work was added, modified, or inspected beyond
what was needed to diagnose finding 5. Surfacing this because any future
"run the full suite in the current directory" measurement on this branch will
keep being unreliable until that concurrent work is committed elsewhere or
this directory is no longer shared.

## Covering tests re-run (as requested)

```
$ rtk proxy python -m pytest backend/tests/test_image_reading_service.py backend/tests/test_tutor.py backend/tests/test_tutor_upload_api.py -v
backend/tests/test_image_reading_service.py::test_read_passes_base64_and_subject_through PASSED
backend/tests/test_image_reading_service.py::test_unreadable_kind_raises_a_persian_error PASSED
backend/tests/test_image_reading_service.py::test_vision_error_propagates PASSED
backend/tests/test_image_reading_service.py::test_revise_rebuilds_the_query PASSED
backend/tests/test_tutor.py::test_subjects_requires_auth PASSED
backend/tests/test_tutor.py::test_subjects_reports_availability FAILED     <- pre-existing (see Finding 5)
backend/tests/test_tutor.py::test_all_tutor_endpoints_require_auth PASSED
backend/tests/test_tutor.py::test_create_session_and_idempotency PASSED
backend/tests/test_tutor.py::test_unavailable_subject_rejected FAILED      <- pre-existing
backend/tests/test_tutor.py::test_invalid_subject_rejected PASSED
backend/tests/test_tutor.py::test_session_ownership_isolation PASSED
backend/tests/test_tutor.py::test_sessions_list_scoped_to_user PASSED
backend/tests/test_tutor.py::test_empty_session_seeds_opener PASSED
backend/tests/test_tutor.py::test_message_persistence_and_ai_success PASSED
backend/tests/test_tutor.py::test_insufficient_context_returns_grounded_fallback PASSED
backend/tests/test_tutor.py::test_provider_rate_limit_maps_to_429 PASSED
backend/tests/test_tutor.py::test_provider_network_failure_maps_to_503 PASSED
backend/tests/test_tutor.py::test_missing_session_is_404 PASSED
backend/tests/test_tutor.py::test_empty_text_with_no_attachment_is_rejected PASSED
backend/tests/test_tutor.py::test_image_with_no_caption_produces_a_pending_reading PASSED
backend/tests/test_tutor.py::test_unreadable_image_returns_422_and_persists_nothing PASSED
backend/tests/test_tutor.py::test_vision_error_maps_to_llm_provider_error_and_persists_nothing PASSED
backend/tests/test_tutor.py::test_image_message_retires_a_pending_quiz_instead_of_grading_it PASSED
backend/tests/test_tutor.py::test_failed_image_read_leaves_a_pending_quiz_untouched PASSED
backend/tests/test_tutor.py::test_reusing_an_already_linked_attachment_is_rejected PASSED
backend/tests/test_tutor.py::test_second_user_cannot_attach_another_users_upload PASSED
backend/tests/test_tutor.py::test_reply_uses_session_subject PASSED
backend/tests/test_tutor.py::test_post_message_includes_roadmap_suggestion FAILED   <- pre-existing
backend/tests/test_tutor.py::test_post_message_no_suggestion_when_not_worthy PASSED
backend/tests/test_tutor.py::test_message_stream_emits_tokens_and_done FAILED       <- pre-existing
backend/tests/test_tutor.py::test_message_stream_provider_error_persists_nothing PASSED
backend/tests/test_tutor.py::test_stream_endpoint_rejects_an_attachment_instead_of_answering_it PASSED
backend/tests/test_tutor.py::test_option_text_beats_ordinal_parsing PASSED
backend/tests/test_tutor.py::test_option_letter_is_matched_as_a_whole_token PASSED
backend/tests/test_tutor.py::test_a_real_question_is_not_treated_as_an_answer PASSED
backend/tests/test_tutor.py::test_to_chat_messages_batches_attachment_lookups PASSED
backend/tests/test_tutor.py::test_image_reading_with_a_stray_status_key_still_deserializes PASSED
backend/tests/test_tutor.py::test_two_sessions_can_share_a_subject PASSED
backend/tests/test_tutor.py::test_adding_a_message_touches_the_session_updated_at PASSED
backend/tests/test_tutor.py::test_latest_empty_session_ignores_a_session_with_a_user_message PASSED
backend/tests/test_tutor.py::test_delete_session_removes_its_messages PASSED
backend/tests/test_tutor.py::test_list_sessions_returns_counts_and_last_message PASSED
backend/tests/test_tutor.py::test_list_sessions_orders_by_last_use_not_creation PASSED
backend/tests/test_tutor.py::test_list_sessions_filters_by_subject_and_owner PASSED
backend/tests/test_tutor.py::test_search_matches_title_or_message_text_without_duplicates PASSED
backend/tests/test_tutor.py::test_list_sessions_paginates PASSED
backend/tests/test_tutor.py::test_new_chat_reuses_an_empty_one_but_not_a_used_one PASSED
backend/tests/test_tutor.py::test_session_list_carries_the_summary_fields PASSED
backend/tests/test_tutor.py::test_session_list_filters_by_subject_and_query PASSED
backend/tests/test_tutor.py::test_session_list_negative_limit_is_clamped_not_unbounded PASSED
backend/tests/test_tutor.py::test_delete_session_is_owner_scoped_and_clears_messages PASSED
backend/tests/test_tutor.py::test_delete_requires_auth PASSED
backend/tests/test_tutor.py::test_fallback_title_truncates_on_a_word_boundary PASSED
backend/tests/test_tutor.py::test_first_user_message_titles_the_chat PASSED
backend/tests/test_tutor.py::test_a_later_message_does_not_retitle_the_chat PASSED
backend/tests/test_tutor.py::test_generate_title_keeps_the_fallback_when_the_model_fails PASSED
backend/tests/test_tutor.py::test_generate_title_replaces_the_fallback_and_normalizes_the_model_output PASSED
backend/tests/test_tutor_upload_api.py::test_upload_returns_a_signed_url PASSED
backend/tests/test_tutor_upload_api.py::test_upload_requires_auth PASSED
backend/tests/test_tutor_upload_api.py::test_upload_rejects_a_non_image_with_persian_copy PASSED
backend/tests/test_tutor_upload_api.py::test_signed_url_serves_the_image_without_a_bearer_token PASSED
backend/tests/test_tutor_upload_api.py::test_unsigned_fetch_is_rejected PASSED
backend/tests/test_tutor_upload_api.py::test_tampered_signature_is_rejected PASSED

========================= 4 failed, 59 passed in 2.29s =========================
```
The 4 remaining failures are the same 4 already present in the real 37-name
baseline (`test_subjects_reports_availability`, `test_unavailable_subject_rejected`,
`test_post_message_includes_roadmap_suggestion`, `test_message_stream_emits_tokens_and_done`)
— all confirmed pre-existing and unrelated to attachments/images.

## Files changed (fix round 1)

- `backend/app/services/tutor_service.py` — quiz retirement moved into
  `_post_image_message`, after `read()`.
- `backend/app/api/routes/tutor.py` — `/messages/stream` rejects `attachment_id`.
- `backend/app/repositories/tutor_repository.py` — `attachments_for_messages`,
  `to_chat_messages`, `_build_chat_message` (batching + the `status`-key guard).
- `backend/tests/test_tutor.py` — 4 new tests (one per finding needing one).

No changes to `main.py` or the `test_tutor.py` model-import line from round 1
— the coordinator's ruling kept both as-is.
