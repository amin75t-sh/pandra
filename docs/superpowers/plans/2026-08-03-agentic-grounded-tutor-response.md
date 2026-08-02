# Agentic Grounded Tutor Response Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** پاسخ‌های چت همدرس را تطبیقی، واقعاً مبتنی بر محتوای کتاب و دارای قدم بعدی و پیشنهاد قابل‌اعتماد Roadmap کنیم و تمام chunkهای نهایی retrieval را در قرارداد مستقل پیام به فرانت برگردانیم.

**Architecture:** مرز فعلی intent router به Turn Planner ساختاریافته گسترش می‌یابد؛ query normalizer فقط جست‌وجو را آماده می‌کند؛ پاسخ‌ساز بر اساس plan و منابع rerank‌شده Markdown آموزشی تولید می‌کند. بک‌اند evidence، answer metadata و next actions را مستقل از متن ذخیره و در API/SSE برمی‌گرداند.

**Tech Stack:** Python 3، FastAPI، Pydantic، SQLAlchemy JSON، OpenAI-compatible chat/SSE، React 19، TypeScript، MUI.

## Global Constraints

- طبق درخواست کاربر هیچ تست جدیدی نوشته و هیچ test suiteای اجرا نمی‌شود.
- فقط type-check، compile check و diff check به‌عنوان بررسی غیرتستی مجاز است.
- `evidence.sources[].content` باید متن کامل chunk نهایی باشد.
- provenance و relevance score فقط از retriever/reranker می‌آیند، نه از LLM.
- پیام‌های قبلی باید با فیلدهای nullable/default سازگار بمانند.

---

### Task 1: Turn Planner و جداسازی query normalization

**Files:**
- Modify: `ai/rag/intent_router.py`
- Modify: `ai/rag/query_normalizer.py`

**Interfaces:**
- Produces: `classify(message, history, subject) -> {intent, standalone_query, question_type, answer_depth, learning_signals, next_action_types, roadmap, ...}`
- Preserves: intentهای `rag_question|followup|roadmap_request|off_subject|unrelated` برای سازگاری orchestration.

- [ ] پرامپت router را به Turn Planner تبدیل کن و schema جدید را با مقادیر محدود اضافه کن.
- [ ] grounding قطعی برای type/depth/actions/roadmap بساز تا JSON ناقص باعث توقف چت نشود.
- [ ] درخواست صریح Roadmap را همچنان قطعی تشخیص بده و به حالت پذیرش مستقیم بفرست.
- [ ] مسئولیت roadmap را از query normalizer حذف کن و خروجی‌های legacy آن را false/empty نگه دار.
- [ ] با `python -m compileall ai/rag/intent_router.py ai/rag/query_normalizer.py` syntax را بررسی کن.

### Task 2: پاسخ‌ساز تطبیقی و evidence کامل

**Files:**
- Modify: `ai/rag/retrieve.py`
- Modify: `backend/app/services/tutor_rag_service.py`

**Interfaces:**
- Consumes: plan تولیدشده در Task 1.
- Produces: result شامل `text`, `answer_meta`, `evidence`, `sources`, و grounding status.

- [ ] امتیاز reranker را روی hit نهایی با کلید `rerank_score` حفظ کن.
- [ ] system prompt پاسخ grounded را با قواعد synthesis، قالب تطبیقی، مثال و `[منبع N]` جایگزین کن.
- [ ] plan را به مسیرهای sync و stream پاسخ‌ساز عبور بده.
- [ ] `_sources` را به evidence کامل شامل metadata، متن کامل `normalized_text` و score واقعی تبدیل کن.
- [ ] مسیرهای insufficient/direct/guard را با قرارداد خالی و سازگار برگردان.
- [ ] با `python -m compileall ai/rag/retrieve.py backend/app/services/tutor_rag_service.py` syntax را بررسی کن.

### Task 3: قرارداد API، persistence و orchestration Agent

**Files:**
- Modify: `backend/app/models/tutor.py`
- Modify: `backend/app/schemas/tutor.py`
- Modify: `backend/app/repositories/tutor_repository.py`
- Modify: `backend/app/services/tutor_service.py`

**Interfaces:**
- Produces: `ChatMessage.answer_meta`, `ChatMessage.evidence`, `ChatMessage.next_actions`.
- Uses: schema migration افزایشی موجود در `backend/app/database.py`.

- [ ] مدل‌ها و schemaهای Pydantic را با سه فیلد JSON nullable/default گسترش بده.
- [ ] repository را برای ذخیره و rehydrate فیلدهای جدید تغییر بده.
- [ ] plan را در تمام routeهای orchestration به RAG/direct پاسخ بده و result را با next actions کنترل‌شده تزئین کن.
- [ ] پیشنهاد Roadmap را از `decision.roadmap` بساز، dedupe اخیر را اعمال کن و درخواست صریح را accepted نگه دار.
- [ ] sync و stream persistence را هم‌شکل کن و event نهایی را کامل نگه دار.
- [ ] با `python -m compileall backend/app/models/tutor.py backend/app/schemas/tutor.py backend/app/repositories/tutor_repository.py backend/app/services/tutor_service.py` syntax را بررسی کن.

### Task 4: قرارداد TypeScript و نمایش قدم‌های بعدی

**Files:**
- Modify: `front/curve/src/shared/api/tutorApi.ts`
- Modify: `front/curve/src/pages/Tutor/TutorPage.tsx`

**Interfaces:**
- Consumes: فیلدهای جدید `ChatMessage` از Task 3.
- Produces: دکمه‌های next action که prompt کنترل‌شده را به همان session ارسال می‌کنند؛ evidence فقط در type/API نگهداری می‌شود و UI منابع به درخواست آتی فرانت واگذار می‌گردد.

- [ ] TypeScript interfaceهای `AnswerMeta`, `EvidenceSource`, `Evidence`, `NextAction` را اضافه کن.
- [ ] placeholder streaming را هنگام `done` با تمام metadata پاسخ AI patch کن.
- [ ] حداکثر دو next action را زیر bubble AI با کنترل disabled هنگام ارسال نمایش بده.
- [ ] کلیک action را از مسیر موجود `send(prompt)` عبور بده.
- [ ] با `pnpm exec tsc --noEmit` type-check فرانت را اجرا کن.

### Task 5: بررسی نهایی غیرتستی و commit

**Files:**
- Review: تمام فایل‌های Tasks 1 تا 4.

- [ ] `git diff --check` را اجرا کن.
- [ ] `python -m compileall ai/rag backend/app` را اجرا کن.
- [ ] `pnpm exec tsc --noEmit` را در `front/curve` اجرا کن.
- [ ] diff را از نظر نشت provenance به LLM، از دست‌رفتن metadata در SSE و ناسازگاری پیام‌های قدیمی بازبینی کن.
- [ ] فقط فایل‌های مرتبط را commit کن با پیام `feat: make tutor responses grounded and agentic`.
