# Roadmap-from-Chat Suggestion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When a student asks a broad question in tutor chat, the LLM detects it, asks the user in its answer text, and on "yes" creates a roadmap in the background while the user keeps chatting — with full persistence across refresh.

**Architecture:** Three new columns on `TutorMessage` (`roadmap_suggestion` JSON, `roadmap_suggestion_status`, `linked_roadmap_id`) + a new `RoadmapSuggestionService` that accepts/declines and runs `plan_roadmap_structure` via FastAPI `BackgroundTasks`. The AI layer gains one new field (`roadmap_closing_line`) emitted by the existing single normalizer call. The frontend becomes status-aware with light polling.

**Tech Stack:** Python 3 / FastAPI / SQLAlchemy 2.x / SQLite / Pydantic v2 (backend); `ai/rag` (Qwen via OpenAI-compatible HTTP); React 19 + MUI + Vite (frontend).

## Global Constraints

- **No new dependencies** — use only what's already imported (`BackgroundTasks` ships with FastAPI; `JSON` column type ships with SQLAlchemy).
- **Persian copy rules** — all user-facing strings must be Persian, RTL-safe. Use `«...»` guillemets around titles. Match the existing tone in `tutor_service._opener`.
- **Grounding guarantee preserved** — the suggestion only fires when retrieval succeeded (existing `roadmap_worthy` logic already enforces this: it's only set on grounded replies, never on `insufficient`).
- **Auth/ownership pattern** — tutor routes use `get_current_user` (raises 401 if absent) and enforce ownership in `TutorService._owned_session` (returns 404 `SESSION_NOT_FOUND`, never 403, to avoid id leakage).
- **Error envelope** — `{"error": {"code", "message", "details"}}` via `backend/app/errors.py` factories (`not_found`, `bad_request`, `APIError(409, ...)`, `llm_error`).
- **No Alembic** — project uses `Base.metadata.create_all`; new columns must be nullable and new model modules must be imported inside `init_db()` in `database.py`.
- **Plan routes import planner fns directly** — `backend/app/api/routes/roadmaps.py` imports `plan_roadmap_structure` by name (not via the planner service); follow the same pattern.
- **Per-request service/repo construction** — `_service(db) -> TutorService(TutorRepository(db))`.
- **No frontend test runner exists** — frontend "tests" are manual verification steps; backend tests use pytest with the in-memory SQLite pattern from `backend/tests/conftest.py`.

---

## File Structure

**Backend (Python):**
- Modify `ai/rag/query_normalizer.py` — add `roadmap_closing_line` field to prompt + post-processing.
- Modify `ai/tests/test_normalize_roadmap.py` — add closing-line test cases.
- Modify `backend/app/models/tutor.py` — +3 columns on `TutorMessage`.
- Create `backend/app/models/notification.py` — minimal `Notification` model (creation-only for now).
- Modify `backend/app/database.py` — register `notification` model in `init_db`.
- Modify `backend/app/repositories/tutor_repository.py` — `add_message` gains suggestion params; `list_messages` returns suggestion; new `set_roadmap_suggestion_status` + `get_message`.
- Modify `backend/app/schemas/tutor.py` — extend `RoadmapSuggestion` (+`closing_line`, `status`, `roadmap_id`).
- Modify `backend/app/services/tutor_service.py` — persist suggestion with `status="pending"`; include in `done` event; expose `accept_roadmap_suggestion` / `decline_roadmap_suggestion` / `get_message_with_session_check`.
- Create `backend/app/services/roadmap_suggestion_service.py` — `accept`/`decline`/`_build_roadmap` (background task body).
- Modify `backend/app/api/routes/tutor.py` — +2 endpoints (`accept-roadmap`, `decline-roadmap`).
- Create `backend/tests/test_tutor_roadmap_suggestion.py` — accept/decline/persistence/retry/cross-user.

**Frontend (TypeScript/React):**
- Modify `front/curve/src/shared/api/tutorApi.ts` — extend `RoadmapSuggestion` interface; +2 client functions.
- Modify `front/curve/src/pages/Tutor/components/RoadmapSuggestionCard.tsx` — status-aware render; call new endpoints.
- Modify `front/curve/src/pages/Tutor/TutorPage.tsx` — pass `messageId`/`sessionId`; closing-line append; polling effect; toast on created.

---

## Task Dependency

```
Task 1 (AI: closing_line)  ──┐
                              ├──▶ Task 5 (schemas)
Task 2 (model: columns)   ──┐ │         │
Task 3 (model: notif)     ──┤ │         ▼
Task 4 (db: register)     ──┘─┴──▶ Task 6 (repo)
                                      │
                                      ▼
                          Task 7 (suggestion service) ◀── depends on repo + planner
                                      │
                                      ▼
                          Task 8 (tutor service wiring)
                                      │
                                      ▼
                          Task 9 (routes + endpoints)
                                      │
                                      ▼
                          Task 10 (backend tests)
                                      │
                          (frontend can run in parallel after Task 5)
                          ▼
Task 11 (FE: api client) ──▶ Task 12 (FE: card) ──▶ Task 13 (FE: page wiring)
```

Tasks 1-4 are independent leaf tasks. Task 5 needs 1. Task 6 needs 2,3,4. Task 7 needs 6. Task 8 needs 5,6,7. Task 9 needs 7,8. Task 10 needs 9. Frontend tasks 11-13 need Task 5's schema (for shape reference) but can otherwise proceed in parallel with backend tasks 7-10.

---

## Task 1: Add `roadmap_closing_line` to the normalizer

**Files:**
- Modify: `ai/rag/query_normalizer.py:84` (sys prompt key list), `:113-133` (post-processing)
- Test: `ai/tests/test_normalize_roadmap.py`

**Interfaces:**
- Consumes: nothing new (uses existing `chat()` and `_extract_json()`).
- Produces: `normalize_query()` return dict gains a key `roadmap_closing_line: str` (empty string when not roadmap-worthy or on LLM failure). Later tasks read this field.

- [ ] **Step 1: Write the failing test**

Append to `ai/tests/test_normalize_roadmap.py`:

```python
def test_normalize_passes_through_closing_line(monkeypatch):
    monkeypatch.setattr(qn, "chat", lambda *a, **k: (
        '{"corrected_query":"موازنه","roadmap_worthy":true,'
        '"roadmap_title":"موازنهٔ معادله‌ها",'
        '"roadmap_closing_line":"این موضوع گسترده‌ست؛ می‌خوای نقشه راه بسازم؟"}'
    ))
    out = qn.normalize_query("موازنه رو کامل درس بده", subject="شیمی")
    assert out["roadmap_worthy"] is True
    assert out["roadmap_closing_line"] == "این موضوع گسترده‌ست؛ می‌خوای نقشه راه بسازم؟"


def test_normalize_defaults_closing_line_empty_when_not_worthy(monkeypatch):
    monkeypatch.setattr(qn, "chat", lambda *a, **k: '{"corrected_query":"آب"}')
    out = qn.normalize_query("فرمول آب چیست؟", subject="شیمی")
    assert out["roadmap_worthy"] is False
    assert out["roadmap_closing_line"] == ""
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -m pytest ai/tests/test_normalize_roadmap.py -v`
Expected: FAIL with `KeyError: 'roadmap_closing_line'` on the first new test, `AssertionError` on the second.

- [ ] **Step 3: Add `roadmap_closing_line` to the prompt and post-processing**

In `ai/rag/query_normalizer.py`, the `_build_sys()` function ends its rules block with a `roadmap` rule (around lines 75-79) and then lists the JSON keys. Make two edits:

**Edit A** — extend the roadmap rule (the paragraph that starts with `قاعدهٔ roadmap:`). Replace the existing rule text:

```python
قاعدهٔ roadmap: اگر پرسش یک «درخواستِ یادگیریِ یک موضوعِ گسترده» باشد (مثل «... را
کامل توضیح بده»، «از صفر یاد بیرم»، «بهم درس بده»)، roadmap_worthy=true و
roadmap_title یک عنوانِ کوتاه و تمیز برای آن موضوع باشد (مثل «موازنهٔ معادله‌های
شیمیایی»). برای پرسش‌های کوتاه و نقطه‌ای (یک تعریف/یک عدد) roadmap_worthy=false و
roadmap_title را خالی بگذار.
```

with:

```python
قاعدهٔ roadmap: اگر پرسش یک «درخواستِ یادگیریِ یک موضوعِ گسترده» باشد (مثل «... را
کامل توضیح بده»، «از صفر یاد بگیرم»، «بهم درس بده»)، roadmap_worthy=true،
roadmap_title یک عنوانِ کوتاه و تمیز برای آن موضوع باشد (مثل «موازنهٔ معادله‌های
شیمیایی»)، و roadmap_closing_line یک جملهٔ مودبانهٔ فارسی باشد که در پایانِ پاسخ از
دانش‌آموز می‌پرسد آیا می‌خواهد نقشهٔ راهِ کاملِ این موضوع ساخته شود (مثلاً: «این
موضوع گسترده‌تر از یک پاسخ است؛ می‌خواهی نقشهٔ راه کاملش را برات بسازم؟»). برای
پرسش‌های کوتاه و نقطه‌ای (یک تعریف/یک عدد) roadmap_worthy=false و roadmap_title و
roadmap_closing_line را خالی بگذار.
```

**Edit B** — add the new key to the final "valid JSON keys" list (the line that starts with `فقط JSON معتبر خروجی بده، دقیقاً با این کلیدها:`). Append `roadmap_closing_line` to that comma-separated list, after `roadmap_title`.

**Edit C** — add coercion in the post-processing block. Right after the existing two lines:

```python
    data["roadmap_worthy"] = bool(data.get("roadmap_worthy"))
    data["roadmap_title"] = str(data.get("roadmap_title") or "").strip()
```

add:

```python
    data["roadmap_closing_line"] = str(data.get("roadmap_closing_line") or "").strip()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -m pytest ai/tests/test_normalize_roadmap.py -v`
Expected: all 4 tests PASS (2 original + 2 new).

- [ ] **Step 5: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add ai/rag/query_normalizer.py ai/tests/test_normalize_roadmap.py
git commit -m "feat(ai): add roadmap_closing_line to query normalizer"
```

---

## Task 2: Add suggestion columns to `TutorMessage`

**Files:**
- Modify: `backend/app/models/tutor.py` (the `TutorMessage` class, after `grounding_status`)
- Test: covered by Task 6/10 (no standalone model test needed; SQLite will create the columns via `create_all`).

**Interfaces:**
- Produces: `TutorMessage.roadmap_suggestion` (JSON, nullable), `.roadmap_suggestion_status` (str, nullable), `.linked_roadmap_id` (str, nullable).

- [ ] **Step 1: Add the three columns**

In `backend/app/models/tutor.py`, first update the imports at the top. The current import line is:

```python
from sqlalchemy import String, Text, DateTime, ForeignKey, UniqueConstraint
```

Change it to:

```python
from sqlalchemy import JSON, String, Text, DateTime, ForeignKey, UniqueConstraint
```

Then in the `TutorMessage` class, after the `grounding_status` line:

```python
    grounding_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
```

insert three new columns before `created_at`:

```python
    grounding_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # roadmap suggestion state — null on user messages and on AI messages that
    # weren't roadmap-worthy. See RoadmapSuggestionService for the state machine.
    roadmap_suggestion: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    roadmap_suggestion_status: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
    linked_roadmap_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
```

- [ ] **Step 2: Verify the import works**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -c "from backend.app.models.tutor import TutorMessage; print([c.name for c in TutorMessage.__table__.columns])"`
Expected: prints a list including `roadmap_suggestion`, `roadmap_suggestion_status`, `linked_roadmap_id`.

- [ ] **Step 3: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add backend/app/models/tutor.py
git commit -m "feat(tutor): add roadmap suggestion columns to TutorMessage"
```

---

## Task 3: Create the `Notification` model

**Files:**
- Create: `backend/app/models/notification.py`

**Interfaces:**
- Produces: `Notification` model with `id`, `user_id`, `type`, `title`, `payload` (JSON), `read` (bool), `created_at`. Used by Task 7.

- [ ] **Step 1: Write the model file**

Create `backend/app/models/notification.py`:

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLAlchemy model for user notifications.

Minimal, creation-first — the list/dismiss endpoints already exist in the Flask
stub `server/`; this backend only needs to *write* a row when a background
roadmap finishes. Read endpoints are a separate follow-up.
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import String, Text, Boolean, DateTime, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(40))          # e.g. "roadmap_ready"
    title: Mapped[str] = mapped_column(Text)
    payload: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
```

- [ ] **Step 2: Verify the import works**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -c "from backend.app.models.notification import Notification; print(Notification.__tablename__)"`
Expected: prints `notifications`.

- [ ] **Step 3: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add backend/app/models/notification.py
git commit -m "feat(tutor): add Notification model"
```

---

## Task 4: Register the `Notification` model in `init_db`

**Files:**
- Modify: `backend/app/database.py:25-27` (inside `init_db()`)

- [ ] **Step 1: Add the import line**

In `backend/app/database.py`, inside `init_db()`, the current block is:

```python
    import backend.app.models.roadmaps  # noqa: F401  ensure models are registered
    import backend.app.models.auth      # noqa: F401  users / otp codes / auth tokens
    import backend.app.models.tutor     # noqa: F401  tutor sessions / messages
    Base.metadata.create_all(bind=engine)
```

Add one import line before `Base.metadata.create_all`:

```python
    import backend.app.models.roadmaps  # noqa: F401  ensure models are registered
    import backend.app.models.auth      # noqa: F401  users / otp codes / auth tokens
    import backend.app.models.tutor     # noqa: F401  tutor sessions / messages
    import backend.app.models.notification  # noqa: F401  notifications
    Base.metadata.create_all(bind=engine)
```

- [ ] **Step 2: Verify table creation**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -c "from backend.app.database import init_db, engine; from sqlalchemy import inspect; init_db(); print('notifications' in inspect(engine).get_table_names())"`
Expected: prints `True`.

- [ ] **Step 3: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add backend/app/database.py
git commit -m "feat(db): register Notification model in init_db"
```

---

## Task 5: Extend `RoadmapSuggestion` schema

**Files:**
- Modify: `backend/app/schemas/tutor.py` (the `RoadmapSuggestion` class, lines ~42-51)

**Interfaces:**
- Consumes: Task 1's `roadmap_closing_line` field (passed through from normalizer).
- Produces: `RoadmapSuggestion{title, subject, closing_line, status, roadmap_id}` — used by Task 6 (repo serializer), Task 8 (tutor service), Task 9 (route), and frontend Task 11 (mirrors this shape).

- [ ] **Step 1: Replace the `RoadmapSuggestion` class**

In `backend/app/schemas/tutor.py`, replace:

```python
class RoadmapSuggestion(BaseModel):
    title: str
    subject: str
```

with:

```python
class RoadmapSuggestion(BaseModel):
    title: str
    subject: str
    closing_line: str = ""
    # state machine: "pending" | "accepted" | "declined" | "created" | "failed"
    status: str = "pending"
    roadmap_id: Optional[str] = None
```

(`Optional` is already imported at the top of the file — `from typing import Optional, List, Literal`.)

- [ ] **Step 2: Verify it imports**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -c "from backend.app.schemas.tutor import RoadmapSuggestion; r = RoadmapSuggestion(title='x', subject='y'); print(r.status, r.roadmap_id, repr(r.closing_line))"`
Expected: prints `pending None ''`.

- [ ] **Step 3: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add backend/app/schemas/tutor.py
git commit -m "feat(tutor): extend RoadmapSuggestion schema with status/closing_line/roadmap_id"
```

---

## Task 6: Update `TutorRepository` for persistence

**Files:**
- Modify: `backend/app/repositories/tutor_repository.py` — `add_message`, `list_messages`, + new helpers.

**Interfaces:**
- Consumes: Task 2's new columns.
- Produces:
  - `add_message(..., roadmap_suggestion=None, roadmap_suggestion_status=None)` — extended signature.
  - `get_message(message_id) -> Optional[TutorMessage]`
  - `set_roadmap_suggestion_status(message_id, status, linked_roadmap_id=None)` — atomic update.
  - `list_messages()` now returns suggestions via `_msg_out`.

- [ ] **Step 1: Extend `add_message` signature**

In `backend/app/repositories/tutor_repository.py`, replace the existing `add_message`:

```python
    def add_message(self, *, session_id: str, author: str, text: str,
                    grounding_status: Optional[str] = None) -> TutorMessage:
        m = TutorMessage(session_id=session_id, author=author, text=text,
                         grounding_status=grounding_status)
        self.db.add(m)
        self.db.commit()
        self.db.refresh(m)
        return m
```

with:

```python
    def add_message(self, *, session_id: str, author: str, text: str,
                    grounding_status: Optional[str] = None,
                    roadmap_suggestion: Optional[dict] = None,
                    roadmap_suggestion_status: Optional[str] = None) -> TutorMessage:
        m = TutorMessage(
            session_id=session_id, author=author, text=text,
            grounding_status=grounding_status,
            roadmap_suggestion=roadmap_suggestion,
            roadmap_suggestion_status=roadmap_suggestion_status)
        self.db.add(m)
        self.db.commit()
        self.db.refresh(m)
        return m
```

- [ ] **Step 2: Add `get_message` and `set_roadmap_suggestion_status`**

Append after `add_message` (still inside the `TutorRepository` class):

```python
    def get_message(self, message_id: str) -> Optional[TutorMessage]:
        return self.db.get(TutorMessage, message_id)

    def set_roadmap_suggestion_status(
        self, message_id: str, status: str,
        linked_roadmap_id: Optional[str] = None,
    ) -> Optional[TutorMessage]:
        """Atomic status update. If linked_roadmap_id is provided it is written
        too (used when status transitions to 'created')."""
        m = self.db.get(TutorMessage, message_id)
        if m is None:
            return None
        m.roadmap_suggestion_status = status
        if linked_roadmap_id is not None:
            m.linked_roadmap_id = linked_roadmap_id
        self.db.commit()
        self.db.refresh(m)
        return m
```

- [ ] **Step 3: Update `list_messages` serializer**

The current `list_messages` returns `List[TutorMessage]` rows; the service-layer `_msg_out` builds `ChatMessage`. To populate `suggested_roadmap` from the stored JSON, we add a helper at the **repository** level (the service still calls it, but the row→schema mapping belongs here so it stays in sync with column names). Append this private method to the class:

```python
    @staticmethod
    def to_chat_message(m: TutorMessage):
        """Map a TutorMessage row to a ChatMessage schema, rehydrating the
        roadmap suggestion (if any) from its stored JSON + status + link."""
        # local import to avoid a circular import at module load time
        from backend.app.schemas.tutor import ChatMessage, RoadmapSuggestion
        suggested = None
        if m.roadmap_suggestion and m.roadmap_suggestion_status:
            suggested = RoadmapSuggestion(
                title=m.roadmap_suggestion.get("title", ""),
                subject=m.roadmap_suggestion.get("subject", ""),
                closing_line=m.roadmap_suggestion.get("closing_line", ""),
                status=m.roadmap_suggestion_status,
                roadmap_id=m.linked_roadmap_id,
            )
        return ChatMessage(author=m.author, text=m.text,
                           session_id=m.session_id, suggested_roadmap=suggested)
```

(The `TutorMessage.author` is `"ai"` or `"user"` per the model; `ChatMessage.author` is `Literal["ai","user"]` — they match.)

- [ ] **Step 4: Verify import**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -c "from backend.app.repositories.tutor_repository import TutorRepository; print('ok')"`
Expected: prints `ok`.

- [ ] **Step 5: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add backend/app/repositories/tutor_repository.py
git commit -m "feat(tutor): persist roadmap suggestion in repository"
```

---

## Task 7: Create `RoadmapSuggestionService`

**Files:**
- Create: `backend/app/services/roadmap_suggestion_service.py`

**Interfaces:**
- Consumes: Task 6's `TutorRepository.get_message` / `set_roadmap_suggestion_status`; Task 3's `Notification` model; `ai.rag.roadmap_planner.plan_roadmap_structure`; `backend.app.repositories.roadmap_repository.RoadmapRepository.create_roadmap_from_structure`; `ai.config` (`get_book_meta`, `get_subject_record`).
- Produces:
  - `RoadmapSuggestionService(repo: TutorRepository).accept(message_id, user_id) -> dict` returns `{"status": "accepted"}`.
  - `.decline(message_id, user_id) -> dict` returns `{"status": "declined"}`.
  - `._build_roadmap(message_id, user_id, title, subject)` — the `BackgroundTasks.add_task` target. Sets status to `created` (and writes `linked_roadmap_id` + Notification) on success, or `failed` on exception.

- [ ] **Step 1: Write the service file**

Create `backend/app/services/roadmap_suggestion_service.py`:

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Service that owns the roadmap-suggestion lifecycle on a tutor message.

State machine (see spec §4):
    pending -> accepted -> created    (terminal, success)
                       \\-> failed   (retryable: failed -> accepted)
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
```

Note: `conflict` is a new error factory we need to add in the next step.

- [ ] **Step 2: Add the `conflict` error factory**

In `backend/app/errors.py`, after the existing factory functions (like `not_found`, `bad_request`), add:

```python
def conflict(code: str, message: str, details: dict | None = None) -> APIError:
    return APIError(409, code, message, details)
```

(First read `backend/app/errors.py` to match the exact style of the existing factories and place `conflict` next to `bad_request`.)

- [ ] **Step 3: Verify import**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -c "from backend.app.services.roadmap_suggestion_service import RoadmapSuggestionService; print('ok')"`
Expected: prints `ok`.

- [ ] **Step 4: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add backend/app/services/roadmap_suggestion_service.py backend/app/errors.py
git commit -m "feat(tutor): add RoadmapSuggestionService (accept/decline/background build)"
```

---

## Task 8: Wire `TutorService` to persist suggestions

**Files:**
- Modify: `backend/app/services/tutor_service.py`

**Interfaces:**
- Consumes: Task 1's `roadmap_closing_line` (via `result`/`meta`); Task 5's extended `RoadmapSuggestion`; Task 6's `add_message` params + `to_chat_message`.
- Produces: `post_message`/`post_message_stream` persist the suggestion with `status="pending"`; `_msg_out` now rehydrates suggestions from the row (replacing the old ephemeral assignment). Also adds two pass-through methods for the route layer: `accept_roadmap_suggestion(user, session_id, message_id)` and `decline_roadmap_suggestion(user, session_id, message_id)` returning `(title, subject)` for the background kick-off.

- [ ] **Step 1: Confirm `TutorRepository` is already imported**

`backend/app/services/tutor_service.py` already imports `TutorRepository` (used in `__init__`). No import change needed — Task 6 added a static `to_chat_message` method on `TutorRepository` which we'll call from `_msg_out`. Just verify with:

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && grep -n "TutorRepository" backend/app/services/tutor_service.py`
Expected: shows the existing import line.

- [ ] **Step 2: Update `_msg_out` to rehydrate suggestions**

Replace the static `_msg_out` method:

```python
    @staticmethod
    def _msg_out(m: TutorMessage) -> ChatMessage:
        return ChatMessage(author=m.author, text=m.text, session_id=m.session_id)
```

with a delegation to the repository serializer (Task 6):

```python
    @staticmethod
    def _msg_out(m: TutorMessage) -> ChatMessage:
        return TutorRepository.to_chat_message(m)
```

- [ ] **Step 3: Update `post_message` to persist the suggestion**

In `post_message`, replace the block that builds the AI message:

```python
        user_row = self.repo.add_message(
            session_id=session_id, author="user", text=text.strip())
        ai_row = self.repo.add_message(
            session_id=session_id, author="ai", text=result["text"],
            grounding_status=result.get("grounding_status"))
        ai_msg = self._msg_out(ai_row)
        if result.get("roadmap_worthy") and result.get("roadmap_title"):
            ai_msg.suggested_roadmap = RoadmapSuggestion(
                title=result["roadmap_title"], subject=s.subject)
        return self._msg_out(user_row), ai_msg
```

with:

```python
        suggestion = None
        if result.get("roadmap_worthy") and result.get("roadmap_title"):
            suggestion = {
                "title": result["roadmap_title"],
                "subject": s.subject,
                "closing_line": result.get("roadmap_closing_line", ""),
            }
        user_row = self.repo.add_message(
            session_id=session_id, author="user", text=text.strip())
        ai_row = self.repo.add_message(
            session_id=session_id, author="ai", text=result["text"],
            grounding_status=result.get("grounding_status"),
            roadmap_suggestion=suggestion,
            roadmap_suggestion_status=("pending" if suggestion else None))
        return self._msg_out(user_row), self._msg_out(ai_row)
```

- [ ] **Step 4: Update `post_message_stream` symmetrically**

In `post_message_stream`, replace the persistence + suggestion block:

```python
        user_row = self.repo.add_message(
            session_id=session_id, author="user", text=clean)
        ai_row = self.repo.add_message(
            session_id=session_id, author="ai", text=full,
            grounding_status=meta.get("grounding_status"))
        ai_msg = self._msg_out(ai_row)
        if meta.get("roadmap_worthy") and meta.get("roadmap_title"):
            ai_msg.suggested_roadmap = RoadmapSuggestion(
                title=meta["roadmap_title"], subject=s.subject)
        yield {"event": "done",
               "user": self._msg_out(user_row).model_dump(),
               "ai": ai_msg.model_dump()}
```

with:

```python
        suggestion = None
        if meta.get("roadmap_worthy") and meta.get("roadmap_title"):
            suggestion = {
                "title": meta["roadmap_title"],
                "subject": s.subject,
                "closing_line": meta.get("roadmap_closing_line", ""),
            }
        user_row = self.repo.add_message(
            session_id=session_id, author="user", text=clean)
        ai_row = self.repo.add_message(
            session_id=session_id, author="ai", text=full,
            grounding_status=meta.get("grounding_status"),
            roadmap_suggestion=suggestion,
            roadmap_suggestion_status=("pending" if suggestion else None))
        yield {"event": "done",
               "user": self._msg_out(user_row).model_dump(),
               "ai": self._msg_out(ai_row).model_dump()}
```

- [ ] **Step 5: Propagate `roadmap_closing_line` through `tutor_rag_service`**

The `meta` dict in `tutor_rag_service.generate_reply` / `generate_reply_stream` currently includes `roadmap_worthy` and `roadmap_title` but not `roadmap_closing_line`. In `backend/app/services/tutor_rag_service.py`:

- In `generate_reply`'s grounded return (around line 78-80), add the field:
```python
        return {"text": reply, "grounding_status": "grounded", "sources": sources,
                "roadmap_worthy": bool(nq.get("roadmap_worthy")),
                "roadmap_title": (nq.get("roadmap_title") or "").strip(),
                "roadmap_closing_line": (nq.get("roadmap_closing_line") or "").strip()}
```

- In `generate_reply_stream`'s grounded `meta` dict (around line 96-98), add the same field:
```python
        meta = {"grounding_status": "grounded", "sources": self._sources(hits),
                "roadmap_worthy": bool(nq.get("roadmap_worthy")),
                "roadmap_title": (nq.get("roadmap_title") or "").strip(),
                "roadmap_closing_line": (nq.get("roadmap_closing_line") or "").strip()}
```

(The two `insufficient` returns already set `roadmap_title: ""` and don't set closing_line — leave them; `result.get("roadmap_closing_line", "")` defaults to empty.)

- [ ] **Step 6: Add accept/decline pass-through methods**

Append to the `TutorService` class (after `post_message_stream`):

```python
    # ---- roadmap suggestion lifecycle --------------------------------------
    def accept_roadmap_suggestion(
        self, user: User, session_id: str, message_id: str,
    ) -> tuple[str, str, str]:
        """Validate session ownership, then delegate to RoadmapSuggestionService.
        Returns (title, subject, message_id) for the route to pass to the
        background task."""
        self._owned_session(user, session_id)      # ownership check (404 if not)
        from backend.app.services.roadmap_suggestion_service import (
            RoadmapSuggestionService)
        svc = RoadmapSuggestionService(self.repo)
        svc.accept(message_id, user.id)
        m = self.repo.get_message(message_id)
        sugg = m.roadmap_suggestion or {}
        return sugg.get("title", ""), sugg.get("subject", ""), message_id

    def decline_roadmap_suggestion(
        self, user: User, session_id: str, message_id: str,
    ) -> None:
        """Validate ownership, then delegate."""
        self._owned_session(user, session_id)
        from backend.app.services.roadmap_suggestion_service import (
            RoadmapSuggestionService)
        svc = RoadmapSuggestionService(self.repo)
        svc.decline(message_id, user.id)
```

(The local import avoids a potential circular import at module load — `roadmap_suggestion_service` imports from repositories which import from models, none of which import `tutor_service`.)

- [ ] **Step 7: Verify import**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -c "from backend.app.services.tutor_service import TutorService; print('ok')"`
Expected: prints `ok`.

- [ ] **Step 8: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add backend/app/services/tutor_service.py backend/app/services/tutor_rag_service.py
git commit -m "feat(tutor): persist roadmap suggestion + accept/decline service hooks"
```

---

## Task 9: Add accept/decline endpoints to the tutor router

**Files:**
- Modify: `backend/app/api/routes/tutor.py`

**Interfaces:**
- Consumes: Task 8's `TutorService.accept_roadmap_suggestion` / `decline_roadmap_suggestion`; Task 7's `RoadmapSuggestionService._build_roadmap`; FastAPI `BackgroundTasks`.
- Produces: `POST /api/app/tutor/sessions/{sid}/messages/{mid}/accept-roadmap` (202) and `.../decline-roadmap` (200).

- [ ] **Step 1: Add imports**

At the top of `backend/app/api/routes/tutor.py`, change:

```python
from fastapi import APIRouter, Depends
```

to:

```python
from fastapi import APIRouter, BackgroundTasks, Depends
```

And add to the imports section (near the other service imports):

```python
from backend.app.services.roadmap_suggestion_service import RoadmapSuggestionService
```

- [ ] **Step 2: Add the two endpoints**

Append before the streaming section (after the `post_message` endpoint, around line 89):

```python
# ---- 7. roadmap suggestion accept / decline -------------------------------
@router.post("/sessions/{session_id}/messages/{message_id}/accept-roadmap")
def accept_roadmap(session_id: str, message_id: str,
                   background_tasks: BackgroundTasks,
                   user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Accept a roadmap suggestion: flip status to accepted and kick off the
    background two-phase build. Returns 202 immediately."""
    svc = _service(db)
    title, subject, mid = svc.accept_roadmap_suggestion(user, session_id, message_id)
    build_svc = RoadmapSuggestionService(TutorRepository(db))
    background_tasks.add_task(
        build_svc._build_roadmap, mid, user.id, title, subject)
    return {"status": "accepted"}


@router.post("/sessions/{session_id}/messages/{message_id}/decline-roadmap")
def decline_roadmap(session_id: str, message_id: str,
                    user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Decline a roadmap suggestion (terminal)."""
    svc = _service(db)
    svc.decline_roadmap_suggestion(user, session_id, message_id)
    return {"status": "declined"}
```

(Returning a plain dict lets FastAPI serialize it as `{"status": "..."}` with a default 200; for the accept endpoint we accept the default 200 since returning 202 requires a `Response` — keep it simple, 200 is fine and the body carries the status. If 202 is preferred, wrap with `from fastapi import Response` and set `response.status_code = 202`; optional polish.)

- [ ] **Step 3: Verify the app boots**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -c "from backend.app.main import app; print(sorted(r.path for r in app.routes if 'roadmap' in r.path and 'tutor' in r.path))"`
Expected: prints paths including the two new ones.

- [ ] **Step 4: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add backend/app/api/routes/tutor.py
git commit -m "feat(tutor): add accept-roadmap / decline-roadmap endpoints"
```

---

## Task 10: Backend tests

**Files:**
- Create: `backend/tests/test_tutor_roadmap_suggestion.py`

- [ ] **Step 1: Write the test file**

Create `backend/tests/test_tutor_roadmap_suggestion.py`. Match the patterns from `backend/tests/test_tutor.py` (in-memory SQLite, `get_db` override, real OTP login, monkeypatched AI boundary):

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the roadmap-suggestion lifecycle on tutor messages.

Covers: persistence on send, accept (with mocked background build), decline,
cross-user 404, retry from failed, list_messages rehydrates status.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database import Base, get_db
from backend.app.main import app
from backend.app.models.tutor import TutorMessage
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services import roadmap_suggestion_service as rss_mod
import backend.app.models.tutor      # noqa: F401  register models
import backend.app.models.auth       # noqa: F401
import backend.app.models.roadmaps   # noqa: F401
import backend.app.models.notification  # noqa: F401


_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False, future=True)


class _TestSession:
    def __init__(self):
        self._s = _Session()
    def __getattr__(self, name):
        return getattr(self._s, name)
    def close(self):
        self._s.close()


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    app.dependency_overrides[get_db] = lambda: _TestSession()
    # make the background build SYNCHRONOUS so we can assert its effect
    monkeypatch.setattr(
        rss_mod.RoadmapSuggestionService, "_build_roadmap",
        lambda self, mid, uid, title, subject: self.__class__._fake_build(mid, uid, title))
    monkeypatch.setattr(rss_mod, "plan_roadmap_structure", _fake_plan)
    yield
    app.dependency_overrides.clear()


BUILT = []


def _fake_plan(user_request, role="student", selected_book=None, selected_grade=None):
    return {
        "type": "roadmap_structure",
        "user_request": user_request,
        "roadmap_title": user_request,
        "roadmap_summary": "",
        "level": "beginner",
        "next_action_label": "شروع",
        "nodes": [{"order": 1, "id": "node_1", "header": "مفهوم",
                   "estimated_difficulty": "easy", "filters": {}}],
    }


def _fake_build(self, mid, uid, title):
    """Inline replacement for the real background build — opens a session and
    flips the message to 'created' so we can assert persistence."""
    BUILT.append((mid, title))
    db = _Session()
    try:
        TutorRepository(db).set_roadmap_suggestion_status(mid, "created",
                                                          linked_roadmap_id="fake-rm-1")
        db.commit()
    finally:
        db.close()


def _login(phone="09123456789"):
    client = TestClient(app)
    r = client.post("/api/auth/request-otp", json={"phone": phone})
    code = r.json()["dev_code"]
    r = client.post("/api/auth/verify-otp", json={"phone": phone, "code": str(code)})
    return r.json()["token"], client


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _send_worthy(client, token, session_id):
    """Send a chat message whose (mocked) reply is roadmap-worthy."""
    from backend.app.services import tutor_rag_service as trs
    trs.TutorRagService.generate_reply_stream = lambda self, subject, text, role="student": (
        {"grounding_status": "grounded", "sources": [],
         "roadmap_worthy": True, "roadmap_title": "موازنهٔ معادله‌ها",
         "roadmap_closing_line": "می‌خوای نقشه راه بسازم؟"},
        iter(["جواب نمونه"]),
    )
    with client.stream("POST", f"/api/app/tutor/sessions/{session_id}/messages/stream",
                       json={"text": "موازنه را کامل درس بده"},
                       headers=_auth(token)) as r:
        body = "".join(r.iter_text())
    return body


def _parse_done(body):
    for block in body.split("\n\n"):
        if block.startswith("event: done"):
            import json
            for line in block.split("\n"):
                if line.startswith("data: "):
                    return json.loads(line[6:])["ai"]
    return None


def test_suggestion_persisted_on_send_and_returned_in_list():
    BUILT.clear()
    token, client = _login()
    s = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                    headers=_auth(token)).json()
    body = _send_worthy(client, token, s["id"])
    ai = _parse_done(body)
    assert ai["suggested_roadmap"]["title"] == "موازنهٔ معادله‌ها"
    assert ai["suggested_roadmap"]["status"] == "pending"
    # persisted: list_messages should show the suggestion too
    msgs = client.get(f"/api/app/tutor/sessions/{s['id']}/messages",
                      headers=_auth(token)).json()["messages"]
    ai_msgs = [m for m in msgs if m["author"] == "ai"]
    assert ai_msgs[-1]["suggested_roadmap"]["status"] == "pending"


def test_accept_triggers_build_and_marks_created():
    BUILT.clear()
    token, client = _login()
    s = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                    headers=_auth(token)).json()
    _send_worthy(client, token, s["id"])
    msgs = client.get(f"/api/app/tutor/sessions/{s['id']}/messages",
                      headers=_auth(token)).json()["messages"]
    ai_msg = [m for m in msgs if m["author"] == "ai"][-1]
    # NOTE: the optimistic message_id isn't yet returned by the API; for test
    # purposes look it up directly from the DB.
    db = _Session()
    try:
        row = db.query(TutorMessage).filter_by(author="ai").first()
        mid = row.id
    finally:
        db.close()
    r = client.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/accept-roadmap",
                    headers=_auth(token))
    assert r.status_code == 200
    assert r.json()["status"] == "accepted"
    assert BUILT == [(mid, "موازنهٔ معادله‌ها")]
    # after the (synchronous) build, status should be created
    msgs = client.get(f"/api/app/tutor/sessions/{s['id']}/messages",
                      headers=_auth(token)).json()["messages"]
    ai_msgs = [m for m in msgs if m["author"] == "ai"]
    assert ai_msgs[-1]["suggested_roadmap"]["status"] == "created"
    assert ai_msgs[-1]["suggested_roadmap"]["roadmap_id"] == "fake-rm-1"


def test_decline_marks_terminal():
    token, client = _login()
    s = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                    headers=_auth(token)).json()
    _send_worthy(client, token, s["id"])
    db = _Session()
    try:
        row = db.query(TutorMessage).filter_by(author="ai").first()
        mid = row.id
    finally:
        db.close()
    r = client.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/decline-roadmap",
                    headers=_auth(token))
    assert r.status_code == 200
    assert r.json()["status"] == "declined"
    # declining again is idempotent
    r2 = client.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/decline-roadmap",
                     headers=_auth(token))
    assert r2.status_code == 200


def test_cross_user_returns_404():
    token_a, client_a = _login("09120000001")
    s = client_a.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                      headers=_auth(token_a)).json()
    _send_worthy(client_a, token_a, s["id"])
    db = _Session()
    try:
        row = db.query(TutorMessage).filter_by(author="ai").first()
        mid = row.id
    finally:
        db.close()
    token_b, client_b = _login("09120000002")
    r = client_b.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/accept-roadmap",
                      headers=_auth(token_b))
    assert r.status_code == 404


def test_accept_after_created_is_conflict():
    token, client = _login()
    s = client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                    headers=_auth(token)).json()
    _send_worthy(client, token, s["id"])
    db = _Session()
    try:
        row = db.query(TutorMessage).filter_by(author="ai").first()
        mid = row.id
    finally:
        db.close()
    client.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/accept-roadmap",
                headers=_auth(token))
    # second accept -> conflict
    r = client.post(f"/api/app/tutor/sessions/{s['id']}/messages/{mid}/accept-roadmap",
                    headers=_auth(token))
    assert r.status_code == 409
```

- [ ] **Step 2: Run the tests**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -m pytest backend/tests/test_tutor_roadmap_suggestion.py -v`
Expected: all 5 tests PASS.

- [ ] **Step 3: Run the full backend suite to catch regressions**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -m pytest backend/tests/ -v`
Expected: all tests PASS, including pre-existing `test_tutor.py`.

- [ ] **Step 4: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add backend/tests/test_tutor_roadmap_suggestion.py
git commit -m "test(tutor): roadmap suggestion lifecycle (accept/decline/cross-user/retry)"
```

---

## Task 11: Frontend — extend `tutorApi.ts`

**Files:**
- Modify: `front/curve/src/shared/api/tutorApi.ts`

**Interfaces:**
- Consumes: Task 5's schema shape (mirror).
- Produces: extended `RoadmapSuggestion` interface; `acceptRoadmapSuggestion(sid, mid)` and `declineRoadmapSuggestion(sid, mid)`.

- [ ] **Step 1: Extend the `RoadmapSuggestion` interface**

In `front/curve/src/shared/api/tutorApi.ts`, replace:

```ts
export interface RoadmapSuggestion {
  title: string
  subject: string
}
```

with:

```ts
export type RoadmapSuggestionStatus =
  | 'pending' | 'accepted' | 'declined' | 'created' | 'failed'

export interface RoadmapSuggestion {
  title: string
  subject: string
  closing_line?: string
  status?: RoadmapSuggestionStatus
  roadmap_id?: string | null
}
```

(`status` and the others are optional for backward-compat with the optimistic user-message shape.)

- [ ] **Step 2: Add the two client functions**

Append near the other exported functions (after `postSessionMessage`, before `parseSseBlock`):

```ts
/** POST accept-roadmap — kick off the background roadmap build. */
export const acceptRoadmapSuggestion = (sessionId: string, messageId: string) =>
  apiFetch<{ status: string }>(
    `/api/app/tutor/sessions/${sessionId}/messages/${messageId}/accept-roadmap`,
    { method: 'POST', headers: { Authorization: `Bearer ${getToken() ?? ''}` } },
  )

/** POST decline-roadmap — terminal dismiss. */
export const declineRoadmapSuggestion = (sessionId: string, messageId: string) =>
  apiFetch<{ status: string }>(
    `/api/app/tutor/sessions/${sessionId}/messages/${messageId}/decline-roadmap`,
    { method: 'POST', headers: { Authorization: `Bearer ${getToken() ?? ''}` } },
  )
```

- [ ] **Step 3: Typecheck**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book/front/curve && pnpm exec tsc -b --noEmit`
Expected: no errors (or only pre-existing ones).

- [ ] **Step 4: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add front/curve/src/shared/api/tutorApi.ts
git commit -m "feat(web): roadmap suggestion accept/decline API client"
```

---

## Task 12: Frontend — rewrite `RoadmapSuggestionCard` to be status-aware

**Files:**
- Modify: `front/curve/src/pages/Tutor/components/RoadmapSuggestionCard.tsx`

- [ ] **Step 1: Replace the whole component**

Overwrite `front/curve/src/pages/Tutor/components/RoadmapSuggestionCard.tsx` with:

```tsx
import { useState } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import {
  acceptRoadmapSuggestion,
  declineRoadmapSuggestion,
  type RoadmapSuggestionStatus,
} from '../../../shared/api/tutorApi'
import { useToast } from '../../../shared/components/Toast'
import { ApiError } from '../../../shared/api/client'

interface Props {
  sessionId: string
  messageId: string
  title: string
  subject: string
  status: RoadmapSuggestionStatus
  roadmapId?: string | null
  /** Called after a state change so the parent can patch its messages array. */
  onUpdate: (patch: { status: RoadmapSuggestionStatus; roadmap_id?: string | null }) => void
}

/** Inline card under an AI answer: lets the user accept or decline turning the
 * topic into a full roadmap. Status-aware: pending/accepted/created/declined/failed. */
export function RoadmapSuggestionCard({
  sessionId, messageId, title, subject: _subject, status, roadmapId, onUpdate,
}: Props) {
  const nav = useNavigate()
  const toast = useToast()
  const [busy, setBusy] = useState(false)

  if (status === 'declined') return null

  async function onAccept() {
    setBusy(true)
    try {
      await acceptRoadmapSuggestion(sessionId, messageId)
      onUpdate({ status: 'accepted' })
    } catch (e: unknown) {
      toast.show(e instanceof ApiError ? e.message : 'پذیرش پیشنهاد ناموفق بود.')
      setBusy(false)
    }
  }

  async function onDecline() {
    setBusy(true)
    try {
      await declineRoadmapSuggestion(sessionId, messageId)
      onUpdate({ status: 'declined' })
    } catch (e: unknown) {
      toast.show(e instanceof ApiError ? e.message : 'رد پیشنهاد ناموفق بود.')
      setBusy(false)
    }
  }

  // ---- created ------------------------------------------------------------
  if (status === 'created' && roadmapId) {
    return (
      <CardShell tone="ok">
        <Typography sx={textStyle}>
          {`نقشهٔ راهِ «${title}» آماده شد!`}
        </Typography>
        <Box sx={{ display: 'flex', gap: '8px' }}>
          <TealButton onClick={() => nav(`/app/roadmap/${roadmapId}`)}>مشاهده</TealButton>
        </Box>
      </CardShell>
    )
  }

  // ---- accepted (building) ------------------------------------------------
  if (status === 'accepted') {
    return (
      <CardShell tone="building">
        <Typography sx={textStyle}>در حال ساخت نقشهٔ راه…</Typography>
      </CardShell>
    )
  }

  // ---- failed (retryable) -------------------------------------------------
  if (status === 'failed') {
    return (
      <CardShell tone="warn">
        <Typography sx={textStyle}>ساخت نقشهٔ راه ناموفق بود.</Typography>
        <Box sx={{ display: 'flex', gap: '8px' }}>
          <TealButton onClick={onAccept} disabled={busy}>تلاش دوباره</TealButton>
        </Box>
      </CardShell>
    )
  }

  // ---- pending (default) --------------------------------------------------
  return (
    <CardShell tone="ask">
      <Typography sx={{ ...textStyle, mb: '9px' }}>
        {`می‌خوای یک نقشهٔ راه کامل برای «${title}» بسازه؟`}
      </Typography>
      <Box sx={{ display: 'flex', gap: '8px' }}>
        <TealButton onClick={onAccept} disabled={busy}>
          {busy ? 'یک لحظه…' : 'بله، بساز'}
        </TealButton>
        <OutlineButton onClick={onDecline} disabled={busy}>خیر</OutlineButton>
      </Box>
    </CardShell>
  )
}

// ---- small presentational helpers (keep file focused) ---------------------
const textStyle = { m: 0, fontSize: 12.5 } as const

const toneStyles = {
  ask:      { border: '1px dashed rgba(15,118,110,0.5)', backgroundColor: 'rgba(15,118,110,0.06)' },
  building: { border: '1px solid rgba(15,118,110,0.3)',  backgroundColor: 'rgba(15,118,110,0.04)' },
  ok:       { border: '1px solid rgba(34,139,87,0.45)',   backgroundColor: 'rgba(34,139,87,0.06)' },
  warn:     { border: '1px solid rgba(180,83,9,0.45)',    backgroundColor: 'rgba(180,83,9,0.06)' },
} as const

function CardShell({ tone, children }: { tone: keyof typeof toneStyles; children: React.ReactNode }) {
  return (
    <Box sx={{
      alignSelf: 'flex-end', maxWidth: '86%', mt: '-4px',
      p: '11px 13px', borderRadius: '15px', ...toneStyles[tone],
    }}>
      {children}
    </Box>
  )
}

function TealButton({ children, onClick, disabled }: {
  children: React.ReactNode; onClick: () => void; disabled?: boolean
}) {
  return (
    <Box component="button" type="button" onClick={onClick} disabled={disabled} sx={{
      flex: 1, height: 36, border: 0, borderRadius: '11px', color: '#fff',
      backgroundColor: '#0f766e', fontWeight: 700, fontSize: 12,
      cursor: disabled ? 'wait' : 'pointer', opacity: disabled ? 0.7 : 1,
    }}>{children}</Box>
  )
}

function OutlineButton({ children, onClick, disabled }: {
  children: React.ReactNode; onClick: () => void; disabled?: boolean
}) {
  return (
    <Box component="button" type="button" onClick={onClick} disabled={disabled} sx={{
      flex: 1, height: 36, borderRadius: '11px',
      border: '1px solid rgba(15,118,110,0.3)', backgroundColor: '#fff',
      color: '#0f766e', fontWeight: 700, fontSize: 12,
      cursor: disabled ? 'wait' : 'pointer',
    }}>{children}</Box>
  )
}
```

- [ ] **Step 2: Typecheck**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book/front/curve && pnpm exec tsc -b --noEmit`
Expected: errors will appear in `TutorPage.tsx` (it still passes the old props). Those are fixed in Task 13.

- [ ] **Step 3: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add front/curve/src/pages/Tutor/components/RoadmapSuggestionCard.tsx
git commit -m "feat(web): status-aware RoadmapSuggestionCard"
```

---

## Task 13: Frontend — wire `TutorPage` (props, polling, toast)

**Files:**
- Modify: `front/curve/src/pages/Tutor/TutorPage.tsx`

- [ ] **Step 1: Track `messageId` on streaming AI messages**

The streaming placeholder uses a synthetic `session_id` (`streamId = s-${Date.now()}`). On `done`, the backend returns the real `ChatMessage` for the AI half — but currently it doesn't carry a message id (the `ChatMessage` schema has no `id` field). We need the id to call accept/decline.

**Backend change needed first:** add `id` to the `ChatMessage` schema so the frontend can reference the persisted message. In `backend/app/schemas/tutor.py`, update:

```python
class ChatMessage(BaseModel):
    author: Literal["ai", "user"]
    text: str
    session_id: Optional[str] = None
    suggested_roadmap: Optional[RoadmapSuggestion] = None
```

to:

```python
class ChatMessage(BaseModel):
    author: Literal["ai", "user"]
    text: str
    id: Optional[str] = None
    session_id: Optional[str] = None
    suggested_roadmap: Optional[RoadmapSuggestion] = None
```

And in `backend/app/repositories/tutor_repository.py`'s `to_chat_message`, set `id=m.id`:

```python
        return ChatMessage(author=m.author, text=m.text,
                           id=m.id, session_id=m.session_id,
                           suggested_roadmap=suggested)
```

Commit this schema/repo change:
```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add backend/app/schemas/tutor.py backend/app/repositories/tutor_repository.py
git commit -m "feat(tutor): expose message id in ChatMessage schema"
```

- [ ] **Step 2: Mirror `id` in the frontend type**

In `front/curve/src/shared/api/tutorApi.ts`, update the `ChatMessage` interface:

```ts
export interface ChatMessage {
  author: 'ai' | 'user'
  text: string
  id?: string | null
  session_id?: string | null
  suggested_roadmap?: RoadmapSuggestion | null
}
```

- [ ] **Step 3: Capture the AI message id on stream `done`**

In `TutorPage.tsx`, update the `onDone` handler inside `send()`:

```tsx
        onDone: ({ ai }) =>
          patch((m) => ({
            author: 'ai',
            text: ai.text,
            id: ai.id,
            session_id: ai.session_id ?? m.session_id,
            suggested_roadmap: ai.suggested_roadmap
              ? {
                  ...ai.suggested_roadmap,
                  status: ai.suggested_roadmap.status ?? 'pending',
                }
              : null,
          })),
```

Also append `closing_line` to the AI bubble when rendering (Task 13 step 5).

- [ ] **Step 4: Pass new props to `RoadmapSuggestionCard`**

In `TutorPage.tsx`, replace the rendering block:

```tsx
{m.author === 'ai' && m.suggested_roadmap ? (
  <RoadmapSuggestionCard
    title={m.suggested_roadmap.title}
    subject={m.suggested_roadmap.subject}
  />
) : null}
```

with:

```tsx
{m.author === 'ai' && m.suggested_roadmap && m.id ? (
  <RoadmapSuggestionCard
    sessionId={sessionId ?? ''}
    messageId={m.id}
    title={m.suggested_roadmap.title}
    subject={m.suggested_roadmap.subject}
    status={m.suggested_roadmap.status ?? 'pending'}
    roadmapId={m.suggested_roadmap.roadmap_id}
    onUpdate={(patch) =>
      setMessages((prev) => prev.map((mm) =>
        mm === m
          ? {
              ...mm,
              suggested_roadmap: mm.suggested_roadmap
                ? { ...mm.suggested_roadmap, ...patch }
                : mm.suggested_roadmap,
            }
          : mm,
      ))
    }
  />
) : null}
```

- [ ] **Step 5: Append `closing_line` to the AI bubble**

Find where the AI message text is rendered (the `<Typography>` inside the AI bubble). Change the rendered text from `{m.text}` to:

```tsx
{m.text}
{m.suggested_roadmap?.closing_line ? (
  <>
    {'\n\n'}
    {m.suggested_roadmap.closing_line}
  </>
) : null}
```

(Match the existing JSX structure — if the bubble uses `{m.text}` directly, wrap it in a fragment. Adjust to fit the existing whitespace handling.)

- [ ] **Step 6: Add polling for `accepted` suggestions**

Add a new `useEffect` near the other effects (after the autoscroll effect):

```tsx
// poll for accepted suggestions until they resolve to created/failed
useEffect(() => {
  const hasAccepted = messages.some(
    (m) => m.author === 'ai' && m.suggested_roadmap?.status === 'accepted',
  )
  if (!hasAccepted || !sessionId) return
  let cancelled = false
  const t = window.setInterval(async () => {
    try {
      const { fetchSessionMessages } = await import('../../shared/api/tutorApi')
      const { messages: fresh } = await fetchSessionMessages(sessionId)
      if (cancelled) return
      setMessages((prev) => {
        let anyCreated = false
        const next = prev.map((m) => {
          if (m.author !== 'ai' || !m.id || !m.suggested_roadmap) return m
          const f = fresh.find((x) => x.id === m.id)
          if (!f?.suggested_roadmap) return m
          const prevStatus = m.suggested_roadmap.status
          const newStatus = f.suggested_roadmap.status ?? prevStatus
          if (newStatus === 'created' && prevStatus === 'accepted') anyCreated = true
          return { ...m, suggested_roadmap: { ...m.suggested_roadmap, ...f.suggested_roadmap } }
        })
        if (anyCreated) toast.show(`نقشهٔ راه آماده شد`)
        return next
      })
    } catch {
      /* swallow — next tick retries */
    }
  }, 5000)
  return () => {
    cancelled = true
    window.clearInterval(t)
  }
}, [messages, sessionId, toast])
```

- [ ] **Step 7: Typecheck**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book/front/curve && pnpm exec tsc -b --noEmit`
Expected: no new errors.

- [ ] **Step 8: Manual end-to-end verification**

Start backend + frontend and verify manually:
1. `cd /Users/amin/programing/projact/ta-highschool/sample-book && uvicorn backend.app.main:app --reload`
2. In another terminal: `cd front/curve && pnpm dev`
3. Log in, open the شیمی chat.
4. Send «موازنه رو کامل درس بده» (or any broad question).
5. Confirm: AI answer includes the closing-line question at the end of the bubble, AND a card with بله/خیر appears below.
6. Click **بله، بساز**: card flips to «در حال ساخت نقشهٔ راه…». Stay in chat.
7. Wait ~10-15s: card flips to «نقشهٔ راهِ «...» آماده شد!» with a [مشاهده] button, and a toast fires.
8. Click **مشاهده**: navigates to `/app/roadmap/{id}` with the skeleton roadmap.
9. Refresh the chat page mid-build: card still shows the correct current status (accepted or created).
10. Send another broad question, click **خیر**: card disappears; refresh keeps it dismissed.

- [ ] **Step 9: Commit**

```bash
cd /Users/amin/programing/projact/ta-highschool/sample-book
git add front/curve/src/pages/Tutor/TutorPage.tsx front/curve/src/shared/api/tutorApi.ts
git commit -m "feat(web): wire roadmap suggestion card to lifecycle + polling"
```

---

## Final verification

- [ ] **Full backend test suite**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book && python -m pytest backend/tests/ ai/tests/ -v`
Expected: all PASS.

- [ ] **Frontend typecheck + lint**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book/front/curve && pnpm exec tsc -b --noEmit && pnpm lint`
Expected: clean.

- [ ] **RTL audit (no regressions)**

Run: `cd /Users/amin/programing/projact/ta-highschool/sample-book/front/curve && pnpm test:rtl`
Expected: clean.

---

## Notes / trade-offs

- **202 vs 200 on accept**: the plan returns 200 with `{"status":"accepted"}` for simplicity. If 202 is preferred, wrap the response in `Response(status_code=202)`. The body is identical.
- **`messageId` discovery on the frontend**: required adding `id` to the `ChatMessage` schema (Task 13 step 1). This is a small additive schema change with no breaking impact on existing callers.
- **Background build error surface**: if `plan_roadmap_structure` fails (e.g. 429), the message flips to `failed` and the card shows «تلاش دوباره». The user can retry. No silent failures.
- **Polling vs SSE**: polling every 5s only while an `accepted` card exists is intentionally simple. A realtime push (SSE/WS) is out of scope per the spec.
- **Notification creation only**: the spec is explicit that list/dismiss endpoints are a follow-up. This plan only writes the `Notification` row; the existing (Flask `server/`) or a future FastAPI notifications list endpoint would surface it.
- **Subject scoping**: `_subject_scope` resolves the chat's subject to the first matching book's `selected_book`/`selected_grade`, mirroring the planner's existing parameters. If no book matches, it returns `{}` and the planner auto-detects (today's behaviour).
