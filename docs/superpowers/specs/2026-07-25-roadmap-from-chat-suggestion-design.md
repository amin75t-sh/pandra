# Roadmap-from-Chat Suggestion — Design Spec

**Date:** 2026-07-25
**Status:** Approved (brainstorm)
**Topic:** Auto-detect broad questions in tutor chat, ask the user, and create a roadmap in the background.

---

## 1. Problem & Goal

When a student asks a broad question in tutor chat (e.g. «موازنهٔ معادله‌ها را از صفر یاد بگیرم»), a single chat answer cannot teach the whole topic. The app should:

1. Have the **LLM detect** that the question is roadmap-worthy.
2. Have the **LLM ask the user**, in its own answer text, whether they want a roadmap.
3. Show a **card** under the AI bubble with بله/خیر (yes/no).
4. On **yes**: create a roadmap **in the background** (skeleton + lazy hydration), keep the user in chat, and notify when ready.
5. Persist everything so refresh keeps state.

### Current State (verified)

The feature **partially exists** today:
- ✅ `query_normalizer` sets `roadmap_worthy` + `roadmap_title` (single LLM call with typo-fix).
- ✅ Backend attaches `RoadmapSuggestion{title, subject}` to AI message in SSE `done` event.
- ✅ Frontend renders `RoadmapSuggestionCard` with بله/خیر.
- ✅ بله calls `generateRoadmapStructure({ user_request: title })` and navigates to `/app/roadmap/{id}`.

### Gaps (this spec addresses)

| Gap | Severity |
|---|---|
| Suggestion is **ephemeral** — lost on page refresh | 🔴 Major |
| `subject` is collected but **dropped** on roadmap creation | 🟡 Bug |
| No link between chat session and created roadmap (`session_id` supported but not passed) | 🟡 Minor |
| "Ask the user" is only a UI card — LLM doesn't phrase the question in its answer text | 🟡 UX |
| بله navigates away — user can't keep chatting | 🟡 UX |
| No record of user declining — refresh re-suggests | 🟡 UX |
| Sequential latency (answer streams → suggestion → roadmap) | 🟢 Future |

---

## 2. Decisions (from brainstorm)

| Decision | Choice |
|---|---|
| How LLM asks the user | LLM includes a Persian closing question in answer text **and** a card is shown |
| When user clicks بله | Background creation + notification; user stays in chat |
| Persistence | Full — suggestion, status, and roadmap link all stored in DB |
| Roadmap detail level | Skeleton-first, hydrate per-node on click (existing two-phase planner) |
| Subject scoping | Pass `subject` from chat session to planner |
| Architecture approach | **A** — JSON columns on `TutorMessage` + FastAPI `BackgroundTasks` |

---

## 3. Architecture

```
┌─────────────────────────────────────────────────────────────┐
│ FRONTEND (React)                                            │
│                                                             │
│  TutorPage                                                  │
│   ├─ AI bubble (text includes closing_line)                 │
│   └─ RoadmapSuggestionCard (status-aware)                   │
│       ├─ pending  → [بله] [خیر]                            │
│       ├─ accepted → spinner "در حال ساخت..."               │
│       ├─ created  → "آماده شد!" [مشاهده]                    │
│       ├─ declined → hidden                                  │
│       └─ failed   → "ناموفق" [تلاش دوباره]                  │
│                                                             │
│  Polling: while any card is `accepted`, poll messages 5s    │
└────────────┬────────────────────────────────────────────────┘
             │
             ▼  HTTP
┌─────────────────────────────────────────────────────────────┐
│ BACKEND (FastAPI)                                           │
│                                                             │
│  POST /sessions/{sid}/messages/{mid}/accept-roadmap         │
│    → sets status=accepted                                   │
│    → BackgroundTasks: plan_roadmap_structure(subject, ...)  │
│    → on success: status=created, linked_roadmap_id=X        │
│                 + create Notification                        │
│    → on failure: status=failed                              │
│    → returns 202 immediately                                │
│                                                             │
│  POST /sessions/{sid}/messages/{mid}/decline-roadmap        │
│    → sets status=declined                                   │
│                                                             │
│  GET  /sessions/{sid}/messages                              │
│    → includes suggested_roadmap with current status         │
└────────────┬────────────────────────────────────────────────┘
             │
             ▼
┌─────────────────────────────────────────────────────────────┐
│ AI LAYER                                                    │
│                                                             │
│  query_normalizer.normalize_query()                         │
│    → adds roadmap_title + roadmap_closing_line (when worthy)│
│                                                             │
│  roadmap_planner.plan_roadmap_structure(subject, request)   │
│    → existing two-phase skeleton planner, now subject-scoped│
└─────────────────────────────────────────────────────────────┘
```

---

## 4. Data Model

### `TutorMessage` — three new columns

```python
# backend/app/models/tutor.py
class TutorMessage(Base):
    __tablename__ = "tutor_messages"
    id: str (PK)
    session_id: str (FK → tutor_sessions.id)
    author: str                    # "ai" | "user"
    text: str
    grounding_status: Optional[str]
    created_at: datetime

    # ── NEW ──────────────────────────────────────────────────
    roadmap_suggestion: Optional[JSON]        # {"title","subject","closing_line"} | null
    roadmap_suggestion_status: Optional[str]  # null | "pending"|"accepted"|"declined"|"created"|"failed"
    linked_roadmap_id: Optional[str]          # set when status="created"
    # ────────────────────────────────────────────────────────
```

### Status state machine

```
                  (message created with roadmap_worthy=true)
                                 │
                                 ▼
                              pending
                              │     │
                   accept    │     │  decline
                  ┌──────────┘     └──────────┐
                  ▼                           ▼
              accepted                     declined  (terminal)
                  │
        planner   │
       succeeds   │  fails
          ┌───────┘  └──────┐
          ▼               ▼
        created         failed  (retryable → accepted)
        (terminal)
```

**Invariants:**
- `roadmap_suggestion` is null ⇔ `roadmap_suggestion_status` is null ⇔ not a suggestion message.
- `status="created"` ⇒ `linked_roadmap_id` is non-null.
- `status="declined"`/`"created"` are terminal (no further transitions).
- `status="failed"` may transition back to `accepted` via retry.

### Migration

Project uses SQLAlchemy `create_all` via `init_db` on SQLite. For existing dev databases the columns are nullable / default-null, so a drop-and-recreate of the local SQLite file is acceptable. No Alembic migration is required for this codebase's conventions; if a migration is preferred, a single `ALTER TABLE` adding three columns suffices.

---

## 5. AI Layer Changes

### `ai/rag/query_normalizer.py`

**Sys prompt addition** (inside the existing `_build_sys()` rule block, alongside the existing roadmap rule):

> اگر `roadmap_worthy=true` است، علاوه بر `roadmap_title`، یک فیلد `roadmap_closing_line` هم تولید کن: یک جملهٔ فارسیِ مودبانه که در پایانِ پاسخ از دانش‌آموز می‌پرسد آیا می‌خواهد نقشهٔ راهِ کاملِ این موضوع ساخته شود. مثال: «این موضوع گسترده‌تر از یک پاسخ است؛ می‌خواهی نقشهٔ راه کاملش را برات بسازم؟». اگر `roadmap_worthy=false`، `roadmap_closing_line` را خالی بگذار.

**Output schema** (additive — same single LLM call):

```json
{
  "corrected_query": "...",
  "retrieval_queries": ["..."],
  "answer_prefix": "...",
  "roadmap_worthy": true,
  "roadmap_title": "موازنهٔ معادله‌های شیمیایی",
  "roadmap_closing_line": "این موضوع گسترده‌تر از یک پاسخ است؛ می‌خواهی نقشهٔ راه کاملش را برات بسازم؟"
}
```

**Post-processing** (mirrors existing lines 121-122):

```python
data["roadmap_worthy"] = bool(data.get("roadmap_worthy"))
data["roadmap_title"] = str(data.get("roadmap_title") or "").strip()
data["roadmap_closing_line"] = str(data.get("roadmap_closing_line") or "").strip()
```

**Failure mode:** if LLM call fails, `data={}` ⇒ all three fields falsy (unchanged behavior).

### `ai/rag/roadmap_planner.py`

**No new function.** `plan_roadmap_structure(user_request, role, selected_book, selected_grade)` already accepts subject-scoping parameters. The backend will resolve `subject` (e.g. `"chemistry"`) to `selected_book`/`selected_grade` constraints via the existing `CFG` subject→books mapping before calling the planner.

---

## 6. Backend Changes

### 6.1 `backend/app/schemas/tutor.py`

```python
class RoadmapSuggestion(BaseModel):
    title: str
    subject: str
    closing_line: str
    status: Literal["pending", "accepted", "declined", "created", "failed"]
    roadmap_id: Optional[str] = None

class ChatMessage(BaseModel):
    author: Literal["ai", "user"]
    text: str
    session_id: Optional[str] = None
    suggested_roadmap: Optional[RoadmapSuggestion] = None
```

### 6.2 `backend/app/repositories/tutor_repository.py`

- `add_message(...)` gains optional params `roadmap_suggestion`, `roadmap_suggestion_status`. Default null.
- `list_messages(...)` returns `ChatMessage` including `suggested_roadmap` (constructed from the stored JSON + current status + `linked_roadmap_id`).
- New: `set_roadmap_suggestion_status(message_id, status, linked_roadmap_id=None)` — atomic update.

### 6.3 `backend/app/services/tutor_service.py`

Both `post_message` and `post_message_stream`:
- When `result.roadmap_worthy` is true, store `roadmap_suggestion = {title, subject, closing_line}` and `status="pending"` on the AI message row.
- The `done` SSE event (streaming) and return value (blocking) carry the full `RoadmapSuggestion` with `status="pending"`.

### 6.4 New: `backend/app/services/roadmap_suggestion_service.py`

```python
class RoadmapSuggestionService:
    def accept(self, message_id, user_id) -> str:
        """Transition pending → accepted, kick off background creation.
        Returns "accepted". Raises NotFound / Forbidden / Conflict on bad state."""

    def decline(self, message_id, user_id) -> str:
        """Transition pending → declined. Idempotent."""

    def _build_roadmap(self, message_id, title, subject):
        """Runs in BackgroundTask. Calls plan_roadmap_structure, persists roadmap,
        updates message status → created (or failed). Creates Notification."""
```

Subject → `selected_book`/`selected_grade` resolution uses the existing `CFG.subjects` mapping (see `ai/config/subjects.py`); pick the most authoritative available book for the subject.

### 6.5 `backend/app/api/routes/tutor.py`

Two new endpoints (all require `get_current_user` + session ownership check via existing `tutor_service`):

```
POST /api/app/tutor/sessions/{session_id}/messages/{message_id}/accept-roadmap
  → 202 { status: "accepted" }
  → kicks off BackgroundTask
  → 404 if message/session not found or not owned
  → 409 if suggestion status not "pending" (or "failed" for retry)

POST /api/app/tutor/sessions/{session_id}/messages/{message_id}/decline-roadmap
  → 200 { status: "declined" }
  → 404 / 403 as above
  → 409 if suggestion status terminal
```

### 6.6 Notification

Reuse the existing `Notification` concept. If FastAPI backend has no `Notification` model yet (it exists in the `server/` stub only), add a minimal model:

```python
class Notification(Base):
    id: str (PK)
    user_id: str (FK)
    type: str            # "roadmap_ready"
    title: str           # "نقشه راه «...» آماده شد"
    payload: Optional[JSON]   # {"roadmap_id", "message_id", "session_id"}
    read: bool = False
    created_at: datetime
```

(The Notification list/dismiss endpoints already exist in the stub `server/`; if the FastAPI backend doesn't yet expose them, that's a separate follow-up — this spec only requires *creating* the notification row.)

---

## 7. Frontend Changes

### 7.1 `front/curve/src/shared/api/tutorApi.ts`

```ts
export interface RoadmapSuggestion {
  title: string
  subject: string
  closing_line: string
  status: 'pending' | 'accepted' | 'declined' | 'created' | 'failed'
  roadmap_id?: string | null
}

export const acceptRoadmapSuggestion = (sid: string, mid: string) =>
  apiFetch<{ status: string }>(
    `/api/app/tutor/sessions/${sid}/messages/${mid}/accept-roadmap`,
    { method: 'POST', headers: authHeader() }
  )

export const declineRoadmapSuggestion = (sid: string, mid: string) =>
  apiFetch<{ status: string }>(
    `/api/app/tutor/sessions/${sid}/messages/${mid}/decline-roadmap`,
    { method: 'POST', headers: authHeader() }
  )
```

### 7.2 `RoadmapSuggestionCard.tsx` — status-aware render

| `status` | Render |
|---|---|
| `pending` | Title + `[بله، بساز]` `[خیر]` |
| `accepted` | Spinner + «در حال ساخت نقشه راه...» |
| `created` | ✅ «نقشه راه آماده شد!» + `[مشاهده]` → nav `/app/roadmap/{roadmap_id}` |
| `declined` | Hidden (or tiny «باشه، بعداً») |
| `failed` | ⚠️ «ساخت ناموفق بود» + `[تلاش دوباره]` → calls accept again |

**بله handler:**
```ts
async function onAccept() {
  setBusy(true)
  try {
    await acceptRoadmapSuggestion(sessionId, messageId)
    // optimistic: card flips to "accepted" locally
    onUpdate({ status: 'accepted' })
  } catch (e) { toast.show(...); setBusy(false) }
}
```

The card no longer calls `generateRoadmapStructure` directly — backend owns the lifecycle.

### 7.3 Closing line in AI bubble

`TutorPage.tsx` `onDone` handler appends `roadmap_closing_line` as a trailing paragraph of the AI message text when rendering (not stored in `text` — stored only as the suggestion JSON's `closing_line`). Render-time concatenation keeps `text` clean.

### 7.4 Polling

When at least one AI message has `suggested_roadmap.status === 'accepted'`, start a 5-second interval refetching `GET /sessions/{sid}/messages`. Stop when no card is in `accepted` state. On transition `accepted → created`, fire a Toast: «✅ نقشه راهِ «{title}» آماده شد» and the card flips to show `[مشاهده]`.

Implementation: a small `useEffect` in `TutorPage` keyed on the presence of any `accepted` suggestion.

---

## 8. Testing

### 8.1 AI tests (`ai/tests/`)

- Broad question («موازنه معادله‌ها را از صفر یاد بگیرم») ⇒ `roadmap_worthy=true`, non-empty `roadmap_title`, non-empty `roadmap_closing_line`.
- Point question («فرمول آب چیست؟») ⇒ `roadmap_worthy=false`, empty title and closing line.

### 8.2 Backend tests (`backend/tests/`)

- `accept-roadmap`: ownership OK, status `pending → accepted`, planner invoked (mocked), notification created, final status `created`.
- `decline-roadmap`: ownership OK, status `pending → declined`.
- Cross-user: user A cannot accept user B's suggestion ⇒ 404.
- Idempotency: calling accept twice on a `pending` message ⇒ second call 409 (or no-op) and only one roadmap created.
- Persistence: `list_messages` returns `suggested_roadmap` with correct current status.
- Retry: `failed → accepted` on retry allowed.

### 8.3 Frontend tests

- `RoadmapSuggestionCard` renders correctly for each of the 5 statuses.
- بله click calls `acceptRoadmapSuggestion` with correct `sessionId` + `messageId` (no direct `generateRoadmapStructure` call).
- Closing line appended to AI bubble text.

### 8.4 Edge cases

- Planner failure ⇒ `status=failed`, card shows retry.
- User closes tab during `accepted` ⇒ next chat open sees `created` (or still `accepted` if pending).
- Two suggestions on different messages ⇒ independent.
- Network failure during accept ⇒ toast error, status stays `pending`.
- Refresh during `pending` ⇒ card re-renders from server state.

---

## 9. Out of Scope

- Realtime push (SSE/WebSocket) for status updates — polling is sufficient for now.
- Parallelizing roadmap creation with answer streaming (concurrent kickoff) — sequential is acceptable; can be optimized later.
- Notification list/dismiss endpoints in FastAPI backend (only creation required here).
- Pre-fetching all node details eagerly — skeleton + lazy hydration is the chosen model.

---

## 10. File-by-file change summary

| File | Change |
|---|---|
| `ai/rag/query_normalizer.py` | Add `roadmap_closing_line` to prompt + output + post-process |
| `ai/tests/test_query_normalizer.py` (or existing) | 2 new cases |
| `backend/app/models/tutor.py` | +3 columns on `TutorMessage`; optional `Notification` model |
| `backend/app/schemas/tutor.py` | Extend `RoadmapSuggestion` (+ `closing_line`, `status`, `roadmap_id`) |
| `backend/app/repositories/tutor_repository.py` | `add_message` gains suggestion params; `list_messages` returns suggestion; new `set_roadmap_suggestion_status` |
| `backend/app/services/tutor_service.py` | Persist suggestion with status=`pending`; include in `done` event |
| `backend/app/services/roadmap_suggestion_service.py` | **NEW** — accept/decline/background-build |
| `backend/app/api/routes/tutor.py` | +2 endpoints (accept/decline) |
| `backend/tests/` | New test files for accept/decline/persistence |
| `front/curve/src/shared/api/tutorApi.ts` | Extend `RoadmapSuggestion`; +2 client functions |
| `front/curve/src/pages/Tutor/components/RoadmapSuggestionCard.tsx` | Status-aware render; calls new endpoints |
| `front/curve/src/pages/Tutor/TutorPage.tsx` | Append closing_line; polling effect; toast on created |

---

## 11. Open question (non-blocking)

The `Notification` model exists in the `server/` Flask stub but may not exist in the `backend/app/` FastAPI layer. The plan should confirm and, if absent, add the minimal model above (creation only — list/dismiss endpoints are a separate follow-up).
