# StudyAI — Flask backend (`server/`)

Self-contained Flask + SQLite backend for the `front/curve` frontend. Implements
the full auth contract the client expects and one endpoint per screen, with real
persistence. The AI features (roadmap generation, lesson generation, tutor chat
replies, quiz authoring) are **stubbed but corpus-grounded** — they read the
existing textbook artifacts under `ai/output/` as plain files and never contact
an LLM, embed, or rerank service, and they never import from `ai/` or `backend/`.

Runs on **port 8000** — the frontend's `VITE_API_BASE` already points there.

## Run

From the repo root (so the `venv/` and `ai/output/` paths resolve):

```bash
source venv/bin/activate
pip install -r server/requirements.txt      # Flask, flask-cors, SQLAlchemy
python -m server                             # http://0.0.0.0:8000  (debug on)
```

The SQLite DB (`server/server.db`) and tables are created automatically on first
request. Copy `server/.env.example` → `server/.env` to tune OTP/TTL/CORS.

## The auth contract (matches the frontend exactly)

The client (`front/curve/src/shared/api/client.ts`) unwraps a uniform error
envelope `{"error": {code, message, details}}`.

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/auth/request-otp` | `{phone}` | `{sent, expires_in, dev_code}` (`dev_code` only in `OTP_DEV_MODE`) |
| POST | `/api/auth/verify-otp` | `{phone, code}` | `{token, is_new_user, user}` |
| GET | `/api/auth/me` | — (Bearer) | `{id, phone, display_name, grade, field}` |

Phone accepts Persian digits and `0`/`00`/`98` prefixes → canonical `+989xxxxxxxxx`.
OTP: 5-digit, 5-min TTL, attempt cap, per-phone/hour rate limit. Tokens are
opaque, sha256-hashed at rest, 30-day TTL.

## App endpoints (all require `Authorization: Bearer <token>`)

| Screen | Method | Path | Notes |
|---|---|---|---|
| Home | GET | `/api/app/home` | greeting + day-goal (computed) + plan + roadmap teaser |
| Roadmaps | GET | `/api/app/roadmaps?state=active\|done` | list |
| Roadmaps | POST | `/api/app/roadmaps` | `{goal}` → AI-stub plan, persisted |
| Roadmap detail | GET | `/api/app/roadmaps/{id}` | goal + metrics + steps |
| Tutor | GET | `/api/app/tutor/messages` | thread (seeds an opener) |
| Tutor | POST | `/api/app/tutor/messages` | `{text}` → `{user, ai}` |
| Quiz | GET | `/api/app/quiz/next` | next/pending or a freshly minted question |
| Quiz | POST | `/api/app/quiz/answer` | `{id, letter}` → `{correct, feedback, xpAwarded}` |
| Quiz | GET | `/api/app/quiz/result` | score + strengths/weaknesses |
| Focus | POST | `/api/app/focus/sessions` | `{topic?, minutes?}` → `{id, …}` |
| Focus | POST | `/api/app/focus/sessions/{id}/complete` | `{minutes}` → awards XP |
| Profile | GET | `/api/app/profile` | identity + level + XP + stats + badges + activity + settings |
| Profile | PATCH | `/api/app/profile` | `display_name`/`grade`/`field`/`daily_goal_minutes`/`reminders_on` |
| Notifications | GET | `/api/app/notifications` | list |
| Notifications | DELETE | `/api/app/notifications/{id}` | dismiss |
| — | GET | `/health` | `{status:"ok"}` |

New users are auto-seeded with a starter roadmap + notifications so screens
aren't empty on first login.

## How the "AI" works (and how to make it real later)

`services/corpus.py` loads `ai/output/chunks_clean.jsonl` + `glossary.json` once
into memory and exposes a book/chapter registry + token-overlap search.
`services/ai_stubs.py` implements an `AiProvider` whose methods
(`plan_roadmap`, `generate_lesson`, `chat_reply`, `make_quiz_question`) build
deterministic, grounded responses from that corpus — e.g. a roadmap cites a real
book/chapter, a chat reply quotes an actual textbook passage with its page.

To swap in the real RAG stack: implement one `AiProvider` subclass that calls
the embed/chat/rerank HTTP services described in `ai/.env`, then
`set_provider(YourProvider())` in `app.create_app`. No route or service code
changes.

## Tests

```bash
python -m pytest server/tests      # 6 smoke tests, in-process, no services
```
