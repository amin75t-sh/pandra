# Tutor Image Analysis Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a student attach one image (chart, textbook page, or exercise) to a Tutor message, have the system read it once with a vision model, confirm that reading with the student, and then answer through the existing corpus-grounded text pipeline.

**Architecture:** The image is a *question input*, not an answer source. `ai/rag/vision.py` turns an image into a validated structured reading (JSON). The backend persists that reading on a pending AI message and waits. On confirmation the reading becomes the effective question text and the existing `TutorRagService` answers it — no parallel answering path is built. Corrections re-derive the reading with a cheap **text-only** LLM pass; the image is never sent twice.

**Tech Stack:** FastAPI, SQLAlchemy (declarative models + `Base.metadata.create_all`, no Alembic), Pydantic schemas, Pillow, pytest + `TestClient` + in-memory SQLite, React + TypeScript (Vite) on the frontend.

**Spec:** `docs/superpowers/specs/2026-09-18-tutor-image-analysis-design.md`

## Global Constraints

- **No answer without corpus backing.** If retrieval returns nothing, the existing `grounding_status: "insufficient"` path answers. Never invent an `image_only` status.
- **Vision runs exactly once per image.** Corrections and follow-ups are text-only.
- **`finish_reason` must be `"stop"`.** Any other value means the reading is discarded (one retry, then a Persian error). Never consume a truncated reading.
- **`verbatim` must be non-empty** for any `kind` other than `unreadable`.
- **`VISION_MODEL` is a separate env var** from `MODEL_NAME`. Never fall back to `MODEL_NAME` for vision.
- **Every prompt lives in `ai/config/prompts.yaml`**, never inline in Python. Load via `ai.config.prompts.get_prompt` / `render_prompt`.
- **On vision failure nothing is persisted** — not the user message either. This keeps the frontend's optimistic-bubble rollback correct.
- **All user-facing copy is Persian.** Errors included.
- **One image per message** in this version.
- **Image files are deleted 30 days after upload.** The message, its reading and its answer stay; only the file goes, and `attachment_url` then serialises as `null`.
- Image files live under `output/uploads/` (already bind-mounted at `./output:/app/output` in `docker-compose.yml`, so no compose change is needed for persistence).
- Run tests with `python -m pytest backend/tests/... -v` from the repo root.

---

### Task 1: Gateway vision probe (decision gate)

This whole plan rests on one unverified assumption: that the gateway's vision route
actually forwards the image. Project history records a route on this same gateway
returning a fluent, entirely fabricated page with `finish_reason: "stop"`. **Do not
start Task 2 until this passes.**

This task writes no production code and makes no commit to `backend/` or `ai/`.

**Files:**
- Create: `.scratch/vision-probe/probe.py` (throwaway; `.scratch/` is for local notes)
- Create: `.scratch/vision-probe/RESULT.md`

- [ ] **Step 1: Collect three real test images**

Put them in `.scratch/vision-probe/`:
- `chart.jpg` — a graph with readable axis labels and at least three legible numbers
- `page.jpg` — a photo of a Persian textbook page
- `handwriting.jpg` — a handwritten Persian/math exercise

Photograph them with a phone, as a student would. Do not use clean digital renders —
those hide exactly the failure mode being tested.

- [ ] **Step 2: Write the probe script**

```python
# .scratch/vision-probe/probe.py
"""Throwaway probe: does the gateway's vision route really see the image?"""
import base64, json, os, sys, urllib.request

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))
from ai.rag.clients import CHAT_URL, CHAT_API_KEY  # noqa: E402

MODEL = os.environ.get("VISION_MODEL", "ag/gemini-3.6-flash-high")
PROMPT = (
    "تصویر را بخوان. خروجی فقط JSON با این کلیدها:\n"
    '{"kind":"chart|problem|textbook_page|other|unreadable",'
    '"reading":"...","verbatim":["..."]}\n'
    "verbatim باید عیناً برچسب‌ها و عددهای خوانده‌شده از تصویر باشد."
)


def probe(path: str) -> dict:
    b64 = base64.b64encode(open(path, "rb").read()).decode()
    payload = {
        "model": MODEL, "max_tokens": 1200, "temperature": 0.0,
        "reasoning_effort": "none",
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url",
             "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}],
    }
    hdrs = {"Content-Type": "application/json"}
    if CHAT_API_KEY:
        hdrs["Authorization"] = f"Bearer {CHAT_API_KEY}"
    req = urllib.request.Request(
        CHAT_URL, data=json.dumps(payload).encode(), headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=180) as r:
        body = json.loads(r.read().decode())
    choice = body["choices"][0]
    return {"finish_reason": choice.get("finish_reason"),
            "content": choice["message"].get("content") or ""}


if __name__ == "__main__":
    for name in sys.argv[1:]:
        out = probe(name)
        print(f"\n=== {name} ===")
        print("finish_reason:", out["finish_reason"])
        print(out["content"][:2000])
```

- [ ] **Step 3: Run it against all three images**

```bash
python .scratch/vision-probe/probe.py \
  .scratch/vision-probe/chart.jpg \
  .scratch/vision-probe/page.jpg \
  .scratch/vision-probe/handwriting.jpg
```

- [ ] **Step 4: Judge the output against these gates**

Write `.scratch/vision-probe/RESULT.md` recording, per image:

1. `finish_reason` is `"stop"` — anything else is a fail.
2. Every string in `verbatim` is **actually visible in the image**. Open the image
   and check character by character. A plausible-looking number that is not in the
   picture is the fabrication failure, and it is a hard fail.
3. `kind` matches the image.

**If any image fails gate 2, STOP.** Report it and do not proceed — the confirmation
card cannot rescue a model that invents content, because a fabricated reading that
looks reasonable will be confirmed by students. Try other routes available on the
gateway and record which one passes; the winning route becomes `VISION_MODEL`.

- [ ] **Step 5: Record the chosen route**

Append to `RESULT.md` the exact model id that passed all three gates. Every later
task uses it as the `VISION_MODEL` default.

---

### Task 2: `ai/rag/vision.py` — the vision reading boundary

**Files:**
- Create: `ai/rag/vision.py`
- Modify: `ai/config/prompts.yaml` (append a top-level `image_reader:` key)
- Test: `backend/tests/test_vision_reader.py`

**Interfaces:**
- Consumes: `ai.rag.clients` (`CHAT_URL`, `CHAT_API_KEY`, `RateLimitError`, `_post`), `ai.config.prompts.render_prompt`
- Produces:
  - `read_image(image_b64: str, *, mime: str = "image/jpeg", subject: str = "", user_text: str = "") -> dict`
  - `revise_reading(previous: dict, correction: str, *, subject: str = "") -> dict`
  - `class VisionError(RuntimeError)`
  - `KINDS: frozenset[str]`
  - Both functions return a dict with keys `kind`, `reading`, `subject`, `data`, `verbatim`, `query`, `unclear`.

- [ ] **Step 1: Add the prompts to `ai/config/prompts.yaml`**

Append at the end of the file (top-level key, same level as `retrieve:` and `quiz_generator:`):

```yaml
image_reader:
  system: |
    تو یک دستیار درسی فارسی هستی که تصویر ارسالی دانش‌آموز را می‌خوانی.
    وظیفهٔ تو «توضیح دادن» نیست — فقط استخراج دقیق آنچه در تصویر هست.

    خروجی فقط و فقط یک شیء JSON با این کلیدها، بدون هیچ متن دیگری:
    {{
      "kind": "chart | problem | textbook_page | other | unreadable",
      "reading": "توضیح کوتاه فارسی از آنچه در تصویر دیدی، برای نمایش به دانش‌آموز",
      "subject": "درسی که تصویر به آن مربوط است (فارسی)، یا رشتهٔ خالی",
      "data": {{}},
      "verbatim": [],
      "query": "عبارت جست‌وجو برای یافتن این مطلب در کتاب درسی",
      "unclear": []
    }}

    قواعد سخت‌گیرانه:
    - «verbatim» باید عیناً برچسب‌ها، واحدها و عددهایی باشد که در تصویر می‌بینی.
      چیزی که در تصویر نیست را ننویس. حدس نزن.
    - اگر تصویر تار است یا متن خوانا نیست، kind را "unreadable" بگذار و
      verbatim را خالی رها کن. حدس زدن ممنوع است.
    - «data» بسته به kind:
      chart → {{"x_axis":..., "y_axis":..., "units":..., "points":[...], "trend":...}}
      problem → {{"statement":..., "given":[...], "asked":...}}
      textbook_page → {{"text":...}}
      other → {{}}
    - «query» باید کلیدواژه‌های درسی باشد، نه توصیف تصویر.
    - هیچ توضیح، مقدمه، یا بلوک کد ننویس. فقط JSON.

    درس این گفتگو: {subject}
    متن دانش‌آموز: {user_text}

  revise_system: |
    این خوانشِ قبلی از یک تصویر است:
    {previous}

    دانش‌آموز آن را اصلاح کرده است:
    {correction}

    خوانش را بر اساس اصلاح دانش‌آموز بازنویسی کن. همان ساختار JSON را با همان
    کلیدها برگردان.

    قواعد:
    - اصلاح دانش‌آموز مرجع است. اگر با خوانش قبلی تناقض دارد، اصلاح برنده است.
    - «query» را حتماً بر اساس اصلاح از نو بساز — این مهم‌ترین بخش کار توست.
      اگر query قدیمی با اصلاح نمی‌خواند، دور بریز و از نو بنویس.
    - «kind»، «subject» و «data» را هم در صورت لزوم به‌روز کن.
    - «verbatim» را از خوانش قبلی نگه دار مگر اینکه دانش‌آموز صریحاً بگوید
      عددی اشتباه خوانده شده.
    - هیچ توضیح یا بلوک کد ننویس. فقط JSON.

    درس این گفتگو: {subject}
```

Note the `{{` / `}}` escaping — `render_prompt` runs `str.format()`, so literal
braces must be doubled. `{subject}`, `{user_text}`, `{previous}` and `{correction}`
stay single: they are the placeholders.

- [ ] **Step 2: Write the failing tests**

```python
# backend/tests/test_vision_reader.py
"""Unit tests for the vision reading boundary. No network: the gateway call is
patched, so every safety gate is proven without credentials."""
import json
import pytest

from ai.rag import vision


def _gateway_reply(content, finish="stop"):
    """Shape of the OpenAI-compatible chat response vision.py consumes."""
    return {"choices": [{"finish_reason": finish,
                         "message": {"content": content}}]}


GOOD = json.dumps({
    "kind": "chart",
    "reading": "نمودار سرعت بر حسب زمان",
    "subject": "فیزیک",
    "data": {"x_axis": "زمان (s)", "y_axis": "سرعت (m/s)", "points": [[0, 0], [2, 10]]},
    "verbatim": ["زمان (s)", "سرعت (m/s)", "10"],
    "query": "نمودار سرعت زمان شتاب ثابت",
    "unclear": [],
}, ensure_ascii=False)


def test_valid_reading_is_returned(monkeypatch):
    monkeypatch.setattr(vision, "_post_chat", lambda payload: _gateway_reply(GOOD))
    out = vision.read_image("Zm9v", subject="فیزیک", user_text="توضیحش بده")
    assert out["kind"] == "chart"
    assert out["verbatim"] == ["زمان (s)", "سرعت (m/s)", "10"]
    assert out["query"] == "نمودار سرعت زمان شتاب ثابت"


def test_truncated_finish_reason_is_rejected(monkeypatch):
    calls = []

    def fake(payload):
        calls.append(payload)
        return _gateway_reply(GOOD, finish="length")

    monkeypatch.setattr(vision, "_post_chat", fake)
    with pytest.raises(vision.VisionError):
        vision.read_image("Zm9v")
    assert len(calls) == 2, "must retry exactly once before giving up"


def test_malformed_json_is_rejected(monkeypatch):
    monkeypatch.setattr(vision, "_post_chat", lambda payload: _gateway_reply("نه JSON"))
    with pytest.raises(vision.VisionError):
        vision.read_image("Zm9v")


def test_code_fenced_json_is_accepted(monkeypatch):
    fenced = f"```json\n{GOOD}\n```"
    monkeypatch.setattr(vision, "_post_chat", lambda payload: _gateway_reply(fenced))
    assert vision.read_image("Zm9v")["kind"] == "chart"


def test_unreadable_is_a_valid_outcome_with_empty_verbatim(monkeypatch):
    body = json.dumps({"kind": "unreadable", "reading": "تصویر تار است",
                       "subject": "", "data": {}, "verbatim": [],
                       "query": "", "unclear": ["کل تصویر"]}, ensure_ascii=False)
    monkeypatch.setattr(vision, "_post_chat", lambda payload: _gateway_reply(body))
    assert vision.read_image("Zm9v")["kind"] == "unreadable"


def test_empty_verbatim_on_a_readable_kind_is_rejected(monkeypatch):
    body = json.loads(GOOD)
    body["verbatim"] = []
    payload = json.dumps(body, ensure_ascii=False)
    monkeypatch.setattr(vision, "_post_chat", lambda p: _gateway_reply(payload))
    with pytest.raises(vision.VisionError):
        vision.read_image("Zm9v")


def test_unknown_kind_is_rejected(monkeypatch):
    body = json.loads(GOOD)
    body["kind"] = "diagram"
    payload = json.dumps(body, ensure_ascii=False)
    monkeypatch.setattr(vision, "_post_chat", lambda p: _gateway_reply(payload))
    with pytest.raises(vision.VisionError):
        vision.read_image("Zm9v")


def test_image_is_sent_as_a_data_url_content_part(monkeypatch):
    seen = {}

    def fake(payload):
        seen.update(payload)
        return _gateway_reply(GOOD)

    monkeypatch.setattr(vision, "_post_chat", fake)
    vision.read_image("QUJD", mime="image/png")
    parts = seen["messages"][0]["content"]
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"] == "data:image/png;base64,QUJD"


def test_revise_reading_sends_no_image(monkeypatch):
    seen = {}
    revised = json.loads(GOOD)
    revised["query"] = "آونگ ساده دورهٔ تناوب"

    def fake(payload):
        seen.update(payload)
        return _gateway_reply(json.dumps(revised, ensure_ascii=False))

    monkeypatch.setattr(vision, "_post_chat", fake)
    out = vision.revise_reading(json.loads(GOOD), "این آونگ است نه فنر",
                                subject="فیزیک")
    content = seen["messages"][0]["content"]
    assert isinstance(content, str), "revision is text-only; no content parts"
    assert out["query"] == "آونگ ساده دورهٔ تناوب"
```

- [ ] **Step 3: Run the tests to verify they fail**

```bash
python -m pytest backend/tests/test_vision_reader.py -v
```

Expected: collection error — `ModuleNotFoundError: No module named 'ai.rag.vision'`.

- [ ] **Step 4: Implement `ai/rag/vision.py`**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Vision reading boundary: an image in, a validated structured reading out.

This module is the ONLY place that sends an image to the chat gateway. It is
deliberately paranoid, because every failure mode here looks like success:
a truncated reply still parses, and a fabricated reading still reads fluently.
See docs/superpowers/specs/2026-09-18-tutor-image-analysis-design.md.

No DB, no FastAPI — pure AI boundary, so the whole safety contract is unit
testable with no network.
"""
import json
import os
import re
from typing import Any, Dict

from ai.common.logging import get_logger
from ai.config.prompts import render_prompt
from ai.rag.clients import CHAT_API_KEY, CHAT_URL, _post

log = get_logger("ai.rag.vision")

KINDS = frozenset({"chart", "problem", "textbook_page", "other", "unreadable"})

# Pinned SEPARATELY from MODEL_NAME on purpose: a route that answers text well
# may drop the image entirely and fabricate a fluent reading with
# finish_reason="stop". Changing the chat model must never silently change the
# vision route. Task 1's probe decides this value.
VISION_MODEL = os.environ.get("VISION_MODEL", "ag/gemini-3.6-flash-high")
VISION_MAX_TOKENS = int(os.environ.get("VISION_MAX_TOKENS", "1500"))
VISION_TIMEOUT_S = int(os.environ.get("VISION_TIMEOUT_S", "180"))

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$")
_REQUIRED = ("kind", "reading", "subject", "data", "verbatim", "query", "unclear")


class VisionError(RuntimeError):
    """The gateway returned something we refuse to consume: a truncated reply,
    unparseable JSON, an unknown kind, or a readable kind with no verbatim
    evidence. Callers surface a Persian retry message."""


def _post_chat(payload: dict) -> dict:
    """Seam for tests. The only network call in this module."""
    headers = {}
    if CHAT_API_KEY:
        headers["Authorization"] = f"Bearer {CHAT_API_KEY}"
    return _post(CHAT_URL, payload, headers=headers, timeout=VISION_TIMEOUT_S)


def _payload(messages: list) -> dict:
    return {"model": VISION_MODEL, "messages": messages,
            "max_tokens": VISION_MAX_TOKENS, "temperature": 0.0,
            "reasoning_effort": "none"}


def _extract(resp: dict) -> str:
    """Return the content string, or raise if the reply was not a clean stop.

    A non-"stop" finish means the model was cut off mid-JSON. The ocr_* tools
    learned this the expensive way: partial pages were spliced into the corpus
    because nobody checked.
    """
    choice = (resp.get("choices") or [{}])[0]
    finish = choice.get("finish_reason")
    if finish != "stop":
        raise VisionError(f"vision reply finish_reason={finish!r}, refusing to use it")
    return (choice.get("message") or {}).get("content") or ""


def _parse(content: str) -> Dict[str, Any]:
    body = _FENCE.sub("", content.strip())
    try:
        data = json.loads(body)
    except (ValueError, TypeError) as e:
        raise VisionError(f"vision reply is not JSON: {e}") from e
    if not isinstance(data, dict):
        raise VisionError("vision reply is not a JSON object")
    return data


def _validate(data: Dict[str, Any]) -> Dict[str, Any]:
    kind = data.get("kind")
    if kind not in KINDS:
        raise VisionError(f"unknown kind {kind!r}")
    out = {
        "kind": kind,
        "reading": str(data.get("reading") or "").strip(),
        "subject": str(data.get("subject") or "").strip(),
        "data": data.get("data") if isinstance(data.get("data"), dict) else {},
        "verbatim": [str(v) for v in (data.get("verbatim") or []) if str(v).strip()],
        "query": str(data.get("query") or "").strip(),
        "unclear": [str(u) for u in (data.get("unclear") or []) if str(u).strip()],
    }
    # An image with nothing to quote has nothing to extract. Requiring verbatim
    # is what makes a fabricated reading visible to the student in the card.
    if out["kind"] != "unreadable" and not out["verbatim"]:
        raise VisionError(f"kind={out['kind']} with empty verbatim")
    if out["kind"] != "unreadable" and not out["reading"]:
        raise VisionError(f"kind={out['kind']} with empty reading")
    assert set(out) == set(_REQUIRED)
    return out


def _attempt(messages: list) -> Dict[str, Any]:
    return _validate(_parse(_extract(_post_chat(_payload(messages)))))


def _with_one_retry(messages: list, what: str) -> Dict[str, Any]:
    """One retry, then give up. Transient truncation and the odd malformed reply
    recover on a second pass; a route that does not forward images never will,
    so retrying harder only burns the student's time."""
    try:
        return _attempt(messages)
    except VisionError as first:
        log.warning("%s: first attempt rejected (%s); retrying once", what, first)
        try:
            return _attempt(messages)
        except VisionError as second:
            log.error("%s: retry rejected too (%s)", what, second)
            raise


def read_image(image_b64: str, *, mime: str = "image/jpeg", subject: str = "",
               user_text: str = "") -> Dict[str, Any]:
    """Read one image into a validated reading. Runs exactly once per image in
    the product flow — corrections go through `revise_reading` instead.

    Raises VisionError on a reply we refuse to consume, RateLimitError on 429,
    URLError when the gateway is unreachable.
    """
    system = render_prompt("image_reader.system", subject=subject or "نامشخص",
                           user_text=user_text or "(بدون متن)")
    messages = [{"role": "user", "content": [
        {"type": "text", "text": system},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
    ]}]
    return _with_one_retry(messages, "read_image")


def revise_reading(previous: Dict[str, Any], correction: str, *,
                   subject: str = "") -> Dict[str, Any]:
    """Re-derive a reading from the student's correction. TEXT ONLY — the image
    is not resent.

    This rebuilds `query` as well as `reading`. Leaving `query` stale is the bug
    that would make the whole confirmation gate decorative: a student who
    corrects «فنر» to «آونگ» would still get springs retrieved, and the answer
    would be fluent, sourced, and wrong.
    """
    system = render_prompt(
        "image_reader.revise_system",
        previous=json.dumps(previous, ensure_ascii=False),
        correction=correction.strip(), subject=subject or "نامشخص")
    return _with_one_retry([{"role": "user", "content": system}], "revise_reading")
```

- [ ] **Step 5: Run the tests to verify they pass**

```bash
python -m pytest backend/tests/test_vision_reader.py -v
```

Expected: 9 passed.

- [ ] **Step 6: Commit**

```bash
git add -f ai/rag/vision.py ai/config/prompts.yaml backend/tests/test_vision_reader.py
git commit -m "feat: add vision reading boundary with truncation and fabrication gates"
```

---

### Task 3: Data model — attachments table and the reading columns

**Files:**
- Create: `backend/app/models/tutor_attachment.py`
- Modify: `backend/app/models/tutor.py` (add two columns to `TutorMessage`)
- Modify: `backend/app/database.py:131-143` (register the new model in `init_db`)
- Test: `backend/tests/test_tutor_attachment_model.py`

**Interfaces:**
- Produces: `backend.app.models.tutor_attachment.TutorAttachment` with columns
  `id, user_id, message_id, mime, bytes, width, height, sha256, created_at`;
  `TutorMessage.image_reading` (JSON) and `TutorMessage.image_reading_status` (String(12)).

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_tutor_attachment_model.py
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
import backend.app.models.auth  # noqa: F401  users (FK target)
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.models.tutor_attachment import TutorAttachment


def _db() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool, future=True)
    Base.metadata.create_all(bind=engine)
    return Session(bind=engine, future=True)


def _user(db) -> str:
    from backend.app.models.auth import User
    u = User(phone="09120000000")
    db.add(u)
    db.commit()
    return u.id


def test_attachment_round_trips():
    db = _db()
    uid = _user(db)
    a = TutorAttachment(user_id=uid, mime="image/jpeg", bytes=1234,
                        width=1600, height=900, sha256="a" * 64)
    db.add(a)
    db.commit()
    got = db.get(TutorAttachment, a.id)
    assert got.message_id is None, "an upload is unlinked until a message uses it"
    assert got.width == 1600
    assert isinstance(got.created_at, datetime)


def test_message_carries_a_reading_and_status():
    db = _db()
    uid = _user(db)
    s = TutorSession(user_id=uid, subject="فیزیک")
    db.add(s)
    db.commit()
    m = TutorMessage(session_id=s.id, author="ai", text="",
                     image_reading={"kind": "chart", "verbatim": ["10"]},
                     image_reading_status="pending")
    db.add(m)
    db.commit()
    got = db.get(TutorMessage, m.id)
    assert got.image_reading["kind"] == "chart"
    assert got.image_reading_status == "pending"


def test_deleting_a_session_cascades_to_its_attachments():
    db = _db()
    uid = _user(db)
    s = TutorSession(user_id=uid, subject="فیزیک")
    db.add(s)
    db.commit()
    m = TutorMessage(session_id=s.id, author="user", text="این چیه؟")
    db.add(m)
    db.commit()
    a = TutorAttachment(user_id=uid, message_id=m.id, mime="image/jpeg",
                        bytes=10, width=10, height=10, sha256="b" * 64)
    db.add(a)
    db.commit()
    aid = a.id
    db.delete(s)
    db.commit()
    assert db.get(TutorAttachment, aid) is None
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
python -m pytest backend/tests/test_tutor_attachment_model.py -v
```

Expected: `ModuleNotFoundError: No module named 'backend.app.models.tutor_attachment'`.

- [ ] **Step 3: Create the model**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One image a student attached to a Tutor message.

The row is created by the upload endpoint with `message_id` still NULL — the
student may pick an image and never send it. A periodic sweep removes rows (and
files) that stayed unlinked for 24h. Once linked, the attachment lives and dies
with its message, and therefore with its session.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TutorAttachment(Base):
    __tablename__ = "tutor_attachments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # NULL until the upload is actually used by a message.
    message_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("tutor_messages.id", ondelete="CASCADE"), nullable=True, index=True)
    mime: Mapped[str] = mapped_column(String(40))
    bytes: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
```

- [ ] **Step 4: Add the two columns to `TutorMessage`**

In `backend/app/models/tutor.py`, directly after the `quiz` / `quiz_status` pair:

```python
    # image reading state — the same shape as the quiz pair above.
    # `image_reading` holds the validated reading from ai/rag/vision.py;
    # `image_reading_status` runs pending -> confirmed | corrected | skipped.
    # While the newest AI message is "pending", the student's next message is
    # read as a CORRECTION of the reading rather than as a fresh question.
    image_reading: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    image_reading_status: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)
```

- [ ] **Step 5: Register the model in `init_db`**

In `backend/app/database.py`, inside `init_db()`, next to the other model imports:

```python
    import backend.app.models.tutor_attachment  # noqa: F401  tutor image attachments
```

**Correction made during execution:** the FK's `ondelete="CASCADE"` is INERT in
this app — `backend/app/database.py` never enables `PRAGMA foreign_keys=ON`, and
`tutor_repository.delete_session` documents exactly that. The cascade must be an
ORM relationship instead: `TutorMessage.attachments` with
`cascade="all, delete-orphan"` plus the matching `TutorAttachment.message`
back-reference, mirroring `TutorSession.messages`. Keep the FK's `ondelete` as
correct-but-inert DDL. Any test for this must go through
`TutorRepository.delete_session` and must NOT enable the pragma itself — doing so
makes the test pass under a configuration production never uses.

`_sync_missing_columns` then adds `image_reading` / `image_reading_status` to any
existing database automatically — both are nullable, which is exactly what that
helper is allowed to do.

- [ ] **Step 6: Run the tests to verify they pass**

```bash
python -m pytest backend/tests/test_tutor_attachment_model.py backend/tests/test_db_migrate.py -v
```

Expected: all pass. `test_db_migrate.py` is included because Step 5 touches `init_db`.

- [ ] **Step 7: Commit**

```bash
git add -f backend/app/models/tutor_attachment.py backend/app/models/tutor.py \
  backend/app/database.py backend/tests/test_tutor_attachment_model.py
git commit -m "feat: add tutor_attachments table and message image-reading columns"
```

---

### Task 4: Attachment store — save, sanitize, sign, serve

**Files:**
- Create: `backend/app/services/attachment_store.py`
- Modify: `backend/app/config.py` (add the settings below)
- Modify: `backend/requirements.txt` (add `Pillow`)
- Test: `backend/tests/test_attachment_store.py`

**Interfaces:**
- Produces:
  - `save_upload(user_id: str, raw: bytes) -> dict` → `{"id", "mime", "bytes", "width", "height", "sha256"}`; raises `UploadRejected`
  - `path_for(attachment_id: str) -> str`
  - `read_bytes(attachment_id: str) -> bytes`
  - `delete_file(attachment_id: str) -> None`
  - `signed_path(attachment_id: str, ttl: int | None = None) -> str` → `/api/app/tutor/attachments/<id>?exp=<int>&sig=<hex>`
  - `verify(attachment_id: str, exp: str, sig: str) -> bool`
  - `class UploadRejected(ValueError)` with a Persian `.message`

- [ ] **Step 1: Add settings**

In `backend/app/config.py`, inside `Settings`:

```python
    # ---- Tutor image attachments -------------------------------------------
    # Under ./output, which docker-compose already bind-mounts, so uploads
    # survive a container rebuild without a new volume.
    ATTACHMENT_DIR: str = "./output/uploads"
    ATTACHMENT_MAX_BYTES: int = 5 * 1024 * 1024      # 5MB, matched by nginx
    ATTACHMENT_MAX_EDGE: int = 1600                  # server-side downscale cap
    ATTACHMENT_URL_TTL_SECONDS: int = 60 * 30        # signed <img> URL lifetime
    ATTACHMENT_RETENTION_DAYS: int = 30              # then the file is deleted
    # Empty means "generate a random one per process": signed URLs then stop
    # working after a restart, which is a harmless re-fetch, never an open door.
    ATTACHMENT_URL_SECRET: str = ""
```

- [ ] **Step 2: Add Pillow**

Append `Pillow>=10.0` to `backend/requirements.txt`, then `pip install -r backend/requirements.txt`.

- [ ] **Step 3: Write the failing tests**

```python
# backend/tests/test_attachment_store.py
import io
import time

import pytest
from PIL import Image

from backend.app.config import settings
from backend.app.services import attachment_store as store


@pytest.fixture(autouse=True)
def _tmp_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ATTACHMENT_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ATTACHMENT_URL_SECRET", "test-secret")
    yield


def _png(w=2400, h=1200) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 120, 90)).save(buf, format="PNG")
    return buf.getvalue()


def test_saves_and_normalizes_to_jpeg():
    meta = store.save_upload("u1", _png())
    assert meta["mime"] == "image/jpeg"
    assert len(meta["sha256"]) == 64
    assert store.read_bytes(meta["id"])[:2] == b"\xff\xd8", "stored file is a JPEG"


def test_downscales_the_long_edge():
    meta = store.save_upload("u1", _png(2400, 1200))
    assert meta["width"] == settings.ATTACHMENT_MAX_EDGE
    assert meta["height"] == settings.ATTACHMENT_MAX_EDGE // 2


def test_small_image_is_not_upscaled():
    meta = store.save_upload("u1", _png(400, 300))
    assert (meta["width"], meta["height"]) == (400, 300)


def test_rejects_a_non_image():
    with pytest.raises(store.UploadRejected):
        store.save_upload("u1", b"not an image at all, just bytes")


def test_rejects_oversized_input(monkeypatch):
    monkeypatch.setattr(settings, "ATTACHMENT_MAX_BYTES", 100)
    with pytest.raises(store.UploadRejected):
        store.save_upload("u1", _png())


def test_exif_is_dropped():
    """Re-encoding must not carry EXIF through — student photos can hold GPS."""
    buf = io.BytesIO()
    img = Image.new("RGB", (800, 600), (1, 2, 3))
    exif = img.getexif()
    exif[271] = "TestCamera"
    img.save(buf, format="JPEG", exif=exif)
    meta = store.save_upload("u1", buf.getvalue())
    stored = Image.open(io.BytesIO(store.read_bytes(meta["id"])))
    assert not dict(stored.getexif()), "EXIF must not survive the re-encode"


def test_signed_url_round_trips():
    meta = store.save_upload("u1", _png(400, 300))
    url = store.signed_path(meta["id"])
    assert url.startswith(f"/api/app/tutor/attachments/{meta['id']}?exp=")
    qs = dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&"))
    assert store.verify(meta["id"], qs["exp"], qs["sig"]) is True


def test_signature_for_another_attachment_is_rejected():
    a = store.save_upload("u1", _png(400, 300))
    b = store.save_upload("u1", _png(400, 300))
    qs = dict(p.split("=", 1)
              for p in store.signed_path(a["id"]).split("?", 1)[1].split("&"))
    assert store.verify(b["id"], qs["exp"], qs["sig"]) is False


def test_expired_signature_is_rejected():
    meta = store.save_upload("u1", _png(400, 300))
    past = str(int(time.time()) - 5)
    sig = store._sign(meta["id"], past)
    assert store.verify(meta["id"], past, sig) is False


def test_delete_removes_the_file():
    meta = store.save_upload("u1", _png(400, 300))
    store.delete_file(meta["id"])
    with pytest.raises(FileNotFoundError):
        store.read_bytes(meta["id"])
```

- [ ] **Step 4: Run the tests to verify they fail**

```bash
python -m pytest backend/tests/test_attachment_store.py -v
```

Expected: `ModuleNotFoundError: No module named 'backend.app.services.attachment_store'`.

- [ ] **Step 5: Implement the store**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Filesystem store for Tutor image attachments.

Two jobs, both security-shaped:

1. **Sanitize.** Whatever the client sends is decoded by Pillow and re-encoded as
   a fresh JPEG. That verifies it really is an image (a renamed .exe dies here,
   not at the extension check), drops every EXIF tag including GPS coordinates —
   these are photos minors take at home — and bounds the pixel size.
2. **Sign.** An <img> tag cannot send `Authorization: Bearer`, and the whole app
   authenticates that way. Serving from an unguessable static path would make a
   leaked URL a permanent grant, so the URL carries a short-lived HMAC instead.
"""
import hashlib
import hmac
import io
import os
import secrets
import time
from typing import Dict

from PIL import Image, UnidentifiedImageError

from backend.app.config import settings

_URL_PREFIX = "/api/app/tutor/attachments"


class UploadRejected(ValueError):
    """The upload is not something we will store. `.message` is Persian and
    safe to show the student directly."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _secret() -> bytes:
    configured = (settings.ATTACHMENT_URL_SECRET or "").strip()
    if configured:
        return configured.encode()
    # Per-process fallback: signed URLs stop verifying after a restart, so the
    # frontend re-fetches the message and gets fresh ones. Fails closed.
    global _EPHEMERAL_SECRET
    if not _EPHEMERAL_SECRET:
        _EPHEMERAL_SECRET = secrets.token_hex(32)
    return _EPHEMERAL_SECRET.encode()


_EPHEMERAL_SECRET = ""


def _dir() -> str:
    os.makedirs(settings.ATTACHMENT_DIR, exist_ok=True)
    return settings.ATTACHMENT_DIR


def path_for(attachment_id: str) -> str:
    # The id is a server-generated uuid4, never client input, so no traversal.
    return os.path.join(_dir(), f"{attachment_id}.jpg")


def save_upload(user_id: str, raw: bytes) -> Dict:
    """Sanitize, downscale, store. Returns the metadata row fields."""
    if not raw:
        raise UploadRejected("فایلی دریافت نشد.")
    if len(raw) > settings.ATTACHMENT_MAX_BYTES:
        mb = settings.ATTACHMENT_MAX_BYTES // (1024 * 1024)
        raise UploadRejected(f"حجم عکس بیشتر از {mb} مگابایت است.")
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError, ValueError) as e:
        raise UploadRejected("فایل ارسالی یک عکس معتبر نیست.") from e

    img = img.convert("RGB")  # also flattens alpha / palette modes
    cap = settings.ATTACHMENT_MAX_EDGE
    if max(img.size) > cap:
        scale = cap / max(img.size)
        img = img.resize((round(img.width * scale), round(img.height * scale)),
                         Image.LANCZOS)

    out = io.BytesIO()
    # No `exif=` argument: the re-encode writes none, which is the point.
    img.save(out, format="JPEG", quality=85, optimize=True)
    data = out.getvalue()

    attachment_id = secrets.token_hex(16)
    with open(path_for(attachment_id), "wb") as f:
        f.write(data)
    return {"id": attachment_id, "mime": "image/jpeg", "bytes": len(data),
            "width": img.width, "height": img.height,
            "sha256": hashlib.sha256(data).hexdigest()}


def read_bytes(attachment_id: str) -> bytes:
    with open(path_for(attachment_id), "rb") as f:
        return f.read()


def delete_file(attachment_id: str) -> None:
    try:
        os.remove(path_for(attachment_id))
    except FileNotFoundError:
        pass


def _sign(attachment_id: str, exp: str) -> str:
    return hmac.new(_secret(), f"{attachment_id}:{exp}".encode(),
                    hashlib.sha256).hexdigest()


def signed_path(attachment_id: str, ttl: int | None = None) -> str:
    exp = str(int(time.time()) + (ttl or settings.ATTACHMENT_URL_TTL_SECONDS))
    return f"{_URL_PREFIX}/{attachment_id}?exp={exp}&sig={_sign(attachment_id, exp)}"


def verify(attachment_id: str, exp: str, sig: str) -> bool:
    try:
        if int(exp) < int(time.time()):
            return False
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(_sign(attachment_id, exp), sig or "")
```

- [ ] **Step 6: Run the tests to verify they pass**

```bash
python -m pytest backend/tests/test_attachment_store.py -v
```

Expected: 10 passed.

- [ ] **Step 7: Commit**

```bash
git add -f backend/app/services/attachment_store.py backend/app/config.py \
  backend/requirements.txt backend/tests/test_attachment_store.py
git commit -m "feat: add sanitizing attachment store with signed short-lived URLs"
```

---

### Task 5: Upload and serve endpoints

**Files:**
- Modify: `backend/app/api/routes/tutor.py` (two new endpoints)
- Modify: `backend/app/schemas/tutor.py` (add `UploadResponse`)
- Modify: `backend/app/repositories/tutor_repository.py` (attachment methods)
- Modify: `front/curve/nginx.conf:20-35` (raise the body-size cap)
- Test: `backend/tests/test_tutor_upload_api.py`

**Interfaces:**
- Consumes: `attachment_store.save_upload/verify/read_bytes/signed_path`, `TutorAttachment`
- Produces:
  - `POST /api/app/tutor/uploads` → `{"attachment_id", "url", "width", "height"}`
  - `GET /api/app/tutor/attachments/{attachment_id}?exp=&sig=` → `image/jpeg` bytes
  - `TutorRepository.add_attachment(user_id, meta) -> TutorAttachment`
  - `TutorRepository.get_attachment(attachment_id) -> TutorAttachment | None`
  - `TutorRepository.link_attachment(attachment_id, message_id) -> None`
  - `TutorRepository.sweep_orphan_attachments(older_than_hours: int = 24) -> list[str]`
  - `TutorRepository.sweep_expired_attachments(older_than_days: int = 30) -> list[str]`

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/test_tutor_upload_api.py
import io

import pytest
from PIL import Image

from backend.app.config import settings


def _png(w=800, h=600) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (30, 90, 60)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _tmp_upload_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ATTACHMENT_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ATTACHMENT_URL_SECRET", "test-secret")
    yield


def test_upload_returns_a_signed_url(client, auth_headers):
    res = client.post("/api/app/tutor/uploads",
                      files={"file": ("x.png", _png(), "image/png")},
                      headers=auth_headers)
    assert res.status_code == 200
    body = res.json()
    assert body["width"] == 800
    assert body["url"].startswith(f"/api/app/tutor/attachments/{body['attachment_id']}?")


def test_upload_requires_auth(client):
    res = client.post("/api/app/tutor/uploads",
                      files={"file": ("x.png", _png(), "image/png")})
    assert res.status_code == 401


def test_upload_rejects_a_non_image_with_persian_copy(client, auth_headers):
    res = client.post("/api/app/tutor/uploads",
                      files={"file": ("x.png", b"definitely not an image", "image/png")},
                      headers=auth_headers)
    assert res.status_code == 400
    assert "عکس" in res.json()["detail"]["message"]


def test_signed_url_serves_the_image_without_a_bearer_token(client, auth_headers):
    body = client.post("/api/app/tutor/uploads",
                       files={"file": ("x.png", _png(), "image/png")},
                       headers=auth_headers).json()
    res = client.get(body["url"])  # no headers: an <img> tag sends none
    assert res.status_code == 200
    assert res.headers["content-type"] == "image/jpeg"
    assert res.content[:2] == b"\xff\xd8"


def test_unsigned_fetch_is_rejected(client, auth_headers):
    body = client.post("/api/app/tutor/uploads",
                       files={"file": ("x.png", _png(), "image/png")},
                       headers=auth_headers).json()
    res = client.get(f"/api/app/tutor/attachments/{body['attachment_id']}")
    assert res.status_code in (401, 403, 422)


def test_tampered_signature_is_rejected(client, auth_headers):
    body = client.post("/api/app/tutor/uploads",
                       files={"file": ("x.png", _png(), "image/png")},
                       headers=auth_headers).json()
    res = client.get(body["url"][:-1] + ("0" if body["url"][-1] != "0" else "1"))
    assert res.status_code == 403
```

If `backend/tests/` has no shared `client` / `auth_headers` fixtures, copy the
setup used by `backend/tests/test_daily_challenge_api.py` into this file rather
than inventing a new one — match the suite.

- [ ] **Step 2: Run the tests to verify they fail**

```bash
python -m pytest backend/tests/test_tutor_upload_api.py -v
```

Expected: 404s — the endpoints do not exist yet.

- [ ] **Step 3: Add the repository methods**

Append to `backend/app/repositories/tutor_repository.py`:

```python
    # ---- attachments --------------------------------------------------------
    def add_attachment(self, *, user_id: str, meta: dict) -> "TutorAttachment":
        from backend.app.models.tutor_attachment import TutorAttachment
        a = TutorAttachment(id=meta["id"], user_id=user_id, mime=meta["mime"],
                            bytes=meta["bytes"], width=meta["width"],
                            height=meta["height"], sha256=meta["sha256"])
        self.db.add(a)
        self.db.commit()
        self.db.refresh(a)
        return a

    def get_attachment(self, attachment_id: str):
        from backend.app.models.tutor_attachment import TutorAttachment
        return self.db.get(TutorAttachment, attachment_id)

    def link_attachment(self, attachment_id: str, message_id: str) -> None:
        a = self.get_attachment(attachment_id)
        if a is not None:
            a.message_id = message_id
            self.db.commit()

    def attachment_for_message(self, message_id: str):
        from backend.app.models.tutor_attachment import TutorAttachment
        return (self.db.query(TutorAttachment)
                .filter(TutorAttachment.message_id == message_id).first())

    def sweep_expired_attachments(self, older_than_days: int = 30) -> List[str]:
        """Ids of attachments past their retention window. The ROW is deleted so
        `attachment_url` serialises as null, but the message, its reading and its
        answer are untouched — the conversation stays readable, only the photo
        goes."""
        from datetime import timedelta
        from backend.app.models.tutor_attachment import TutorAttachment
        cutoff = _now() - timedelta(days=older_than_days)
        rows = (self.db.query(TutorAttachment)
                .filter(TutorAttachment.created_at < cutoff).all())
        ids = [r.id for r in rows]
        for r in rows:
            self.db.delete(r)
        self.db.commit()
        return ids

    def sweep_orphan_attachments(self, older_than_hours: int = 24) -> List[str]:
        """Ids of uploads that were never attached to a message. The caller
        deletes the files; this only clears the rows."""
        from datetime import timedelta
        from backend.app.models.tutor_attachment import TutorAttachment
        cutoff = _now() - timedelta(hours=older_than_hours)
        rows = (self.db.query(TutorAttachment)
                .filter(TutorAttachment.message_id.is_(None),
                        TutorAttachment.created_at < cutoff).all())
        ids = [r.id for r in rows]
        for r in rows:
            self.db.delete(r)
        self.db.commit()
        return ids
```

- [ ] **Step 4: Add the schema**

In `backend/app/schemas/tutor.py`:

```python
class UploadResponse(BaseModel):
    attachment_id: str
    url: str
    width: int
    height: int
```

- [ ] **Step 5: Add the endpoints**

In `backend/app/api/routes/tutor.py` — imports first:

```python
from fastapi import File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from backend.app.services import attachment_store
from backend.app.schemas.tutor import UploadResponse
```

Then the endpoints:

```python
# ---- 8. upload an image ------------------------------------------------------
@router.post("/uploads", response_model=UploadResponse)
def upload_image(file: UploadFile = File(...), user=Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Store one image and hand back a short-lived signed URL for it. The row is
    unlinked until a message actually uses it; the sweep collects the rest."""
    raw = file.file.read()
    try:
        meta = attachment_store.save_upload(user.id, raw)
    except attachment_store.UploadRejected as e:
        raise HTTPException(status_code=400,
                            detail={"code": "UPLOAD_REJECTED", "message": e.message})
    TutorRepository(db).add_attachment(user_id=user.id, meta=meta)
    return UploadResponse(attachment_id=meta["id"],
                          url=attachment_store.signed_path(meta["id"]),
                          width=meta["width"], height=meta["height"])


# ---- 9. serve an image (signature IS the auth: <img> sends no headers) --------
@router.get("/attachments/{attachment_id}")
def serve_attachment(attachment_id: str, exp: str = Query(...), sig: str = Query(...)):
    if not attachment_store.verify(attachment_id, exp, sig):
        raise HTTPException(status_code=403,
                            detail={"code": "BAD_SIGNATURE",
                                    "message": "لینک تصویر منقضی شده است."})
    path = attachment_store.path_for(attachment_id)
    if not os.path.exists(path):
        raise HTTPException(status_code=404,
                            detail={"code": "NOT_FOUND", "message": "تصویر یافت نشد."})
    return FileResponse(path, media_type="image/jpeg")
```

Add `import os` at the top of the route module if it is not already imported.

- [ ] **Step 6: Raise the nginx body cap**

In `front/curve/nginx.conf`, inside the `location /api/ { ... }` block:

```nginx
        # Tutor image uploads. Without this the default 1m rejects every phone
        # photo with a bare 413 before FastAPI ever sees it.
        client_max_body_size 8m;
```

- [ ] **Step 7: Run the tests to verify they pass**

```bash
python -m pytest backend/tests/test_tutor_upload_api.py -v
```

Expected: 6 passed.

- [ ] **Step 8: Commit**

```bash
git add -f backend/app/api/routes/tutor.py backend/app/schemas/tutor.py \
  backend/app/repositories/tutor_repository.py front/curve/nginx.conf \
  backend/tests/test_tutor_upload_api.py
git commit -m "feat: add tutor image upload and signed attachment serving"
```

---

### Task 6: `ImageReadingService` — image message produces a pending reading

**Files:**
- Create: `backend/app/services/image_reading_service.py`
- Modify: `backend/app/services/tutor_service.py` (`post_message` gains an image branch)
- Modify: `backend/app/schemas/tutor.py` (`PostMessageRequest`, `ChatMessage`)
- Modify: `backend/app/repositories/tutor_repository.py` (`add_message`, `to_chat_message`)
- Test: `backend/tests/test_image_reading_service.py`

**Interfaces:**
- Consumes: `ai.rag.vision.read_image/revise_reading/VisionError`, `attachment_store.read_bytes`
- Produces:
  - `ImageReadingService.read(attachment, *, subject: str, user_text: str) -> dict`
  - `ImageReadingService.revise(previous: dict, correction: str, *, subject: str) -> dict`
  - `class ImageUnreadable(Exception)` with Persian `.message`
  - `TutorService.post_message(user, session_id, text, attachment_id=None, background_tasks=None)`
  - `TutorMessage.image_reading` serialized as `ChatMessage.image_reading`, plus
    `ChatMessage.attachment_url`

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/test_image_reading_service.py
import pytest

from ai.rag import vision
from backend.app.services.image_reading_service import (
    ImageReadingService, ImageUnreadable)

READING = {"kind": "chart", "reading": "نمودار سرعت-زمان", "subject": "فیزیک",
           "data": {"x_axis": "زمان"}, "verbatim": ["زمان (s)", "10"],
           "query": "نمودار سرعت زمان", "unclear": []}


class _Attachment:
    id = "abc123"
    mime = "image/jpeg"


def test_read_passes_base64_and_subject_through(monkeypatch):
    seen = {}

    def fake_read_image(b64, *, mime, subject, user_text):
        seen.update(b64=b64, mime=mime, subject=subject, user_text=user_text)
        return dict(READING)

    monkeypatch.setattr("backend.app.services.image_reading_service."
                        "attachment_store.read_bytes", lambda _id: b"ABC")
    monkeypatch.setattr(
        "backend.app.services.image_reading_service.vision.read_image",
        fake_read_image)
    out = ImageReadingService().read(_Attachment(), subject="فیزیک",
                                     user_text="توضیحش بده")
    assert out["kind"] == "chart"
    assert seen["b64"] == "QUJD"           # base64 of b"ABC"
    assert seen["subject"] == "فیزیک"


def test_unreadable_kind_raises_a_persian_error(monkeypatch):
    unreadable = dict(READING, kind="unreadable", verbatim=[],
                      reading="تصویر تار است")
    monkeypatch.setattr("backend.app.services.image_reading_service."
                        "attachment_store.read_bytes", lambda _id: b"ABC")
    monkeypatch.setattr(
        "backend.app.services.image_reading_service.vision.read_image",
        lambda *a, **k: unreadable)
    with pytest.raises(ImageUnreadable) as e:
        ImageReadingService().read(_Attachment(), subject="فیزیک", user_text="")
    assert "خوانا" in e.value.message


def test_vision_error_propagates(monkeypatch):
    monkeypatch.setattr("backend.app.services.image_reading_service."
                        "attachment_store.read_bytes", lambda _id: b"ABC")

    def boom(*a, **k):
        raise vision.VisionError("finish_reason='length'")

    monkeypatch.setattr(
        "backend.app.services.image_reading_service.vision.read_image", boom)
    with pytest.raises(vision.VisionError):
        ImageReadingService().read(_Attachment(), subject="فیزیک", user_text="")


def test_revise_rebuilds_the_query(monkeypatch):
    revised = dict(READING, query="آونگ ساده دورهٔ تناوب", reading="آونگ ساده")
    monkeypatch.setattr(
        "backend.app.services.image_reading_service.vision.revise_reading",
        lambda prev, corr, *, subject: revised)
    out = ImageReadingService().revise(READING, "این آونگ است نه فنر",
                                       subject="فیزیک")
    assert out["query"] == "آونگ ساده دورهٔ تناوب"
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
python -m pytest backend/tests/test_image_reading_service.py -v
```

Expected: `ModuleNotFoundError: No module named 'backend.app.services.image_reading_service'`.

- [ ] **Step 3: Implement the service**

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Orchestrates the vision boundary for the Tutor: bytes off disk, reading back.

Thin on purpose. Every safety gate lives in ai/rag/vision.py, which is unit
tested without a network; this layer only turns a stored attachment into the
base64 that boundary wants, and turns an `unreadable` verdict into a Persian
message the student can act on.
"""
import base64

from ai.rag import vision
from backend.app.services import attachment_store

_UNREADABLE_MSG = ("عکس خوانا نیست — نورش را بهتر کن یا از نزدیک‌تر بگیر و "
                   "دوباره بفرست.")


class ImageUnreadable(Exception):
    """The model looked and honestly reported it could not read the image.
    Distinct from VisionError, which means the reply itself was unusable."""

    def __init__(self, message: str = _UNREADABLE_MSG):
        super().__init__(message)
        self.message = message


class ImageReadingService:
    def read(self, attachment, *, subject: str, user_text: str) -> dict:
        """Read an attachment once. Raises ImageUnreadable, VisionError,
        RateLimitError or URLError — the caller maps each to its own response."""
        b64 = base64.b64encode(attachment_store.read_bytes(attachment.id)).decode()
        reading = vision.read_image(b64, mime=attachment.mime or "image/jpeg",
                                    subject=subject, user_text=user_text)
        if reading["kind"] == "unreadable":
            raise ImageUnreadable()
        return reading

    def revise(self, previous: dict, correction: str, *, subject: str) -> dict:
        """Re-derive a reading from the student's correction. Text only."""
        return vision.revise_reading(previous, correction, subject=subject)
```

- [ ] **Step 4: Widen the schemas**

In `backend/app/schemas/tutor.py`:

```python
class ImageReading(BaseModel):
    kind: str = "other"
    reading: str = ""
    subject: str = ""
    data: dict = Field(default_factory=dict)
    verbatim: List[str] = Field(default_factory=list)
    query: str = ""
    unclear: List[str] = Field(default_factory=list)
    # pending | confirmed | corrected | skipped
    status: str = "pending"
```

Replace `PostMessageRequest` wholesale. `text` currently carries
`Field(min_length=1)`, so an image sent with no caption would 422 before the
service ever ran — and an image with no caption is the main case («توضیحش بده»):

```python
class PostMessageRequest(BaseModel):
    text: str = ""
    attachment_id: Optional[str] = None

    @model_validator(mode="after")
    def _needs_text_or_image(self):
        if not self.text.strip() and not self.attachment_id:
            raise ValueError("پیام خالی است.")
        return self
```

Import it: `from pydantic import BaseModel, Field, model_validator`.

On `ChatMessage`, add:

```python
    attachment_url: Optional[str] = None
    image_reading: Optional[ImageReading] = None
```

- [ ] **Step 5: Widen `add_message` and `to_chat_message`**

In `backend/app/repositories/tutor_repository.py`, add to `add_message`'s keyword
arguments and to the `TutorMessage(...)` construction:

```python
                    image_reading: Optional[dict] = None,
                    image_reading_status: Optional[str] = None,
```

```python
            image_reading=image_reading,
            image_reading_status=image_reading_status,
```

In `to_chat_message`, after the quiz rehydration, add:

```python
        from backend.app.services import attachment_store
        reading = None
        if m.image_reading and m.image_reading_status:
            reading = ImageReading(**m.image_reading, status=m.image_reading_status)
        attachment = self.attachment_for_message(m.id)
        attachment_url = (attachment_store.signed_path(attachment.id)
                          if attachment else None)
```

`to_chat_message` is currently a `@staticmethod`. Turn it into a normal method
(`def to_chat_message(self, m)`) so it can look the attachment up, and update its
call sites — grep for `to_chat_message(` and add `self.`/`repo.` as appropriate.
Import `ImageReading` alongside the other schema imports already inside the method.

- [ ] **Step 6: Add the image branch to `post_message`**

In `backend/app/services/tutor_service.py`, change the signature:

```python
    def post_message(self, user: User, session_id: str, text: str,
                     attachment_id: str | None = None,
                     background_tasks=None) -> Tuple[ChatMessage, ChatMessage]:
```

and insert this block immediately after `s = self._owned_session(user, session_id)`
and `clean = text.strip()`, **before** the pending-quiz grading call:

```python
        if attachment_id:
            # An image never grades a pending quiz — a photo is not an answer to
            # a multiple-choice question. Retire the quiz and treat the image as
            # a new question.
            pending_quiz = self._pending_quiz(session_id)
            if pending_quiz is not None:
                self.repo.set_quiz_status(pending_quiz.id, "skipped")
            return self._post_image_message(user, s, clean, attachment_id,
                                            background_tasks)
```

and add the branch itself:

```python
    def _post_image_message(self, user: User, s: TutorSession, clean: str,
                            attachment_id: str, background_tasks):
        """Read the image, then persist user message + pending reading together.

        Nothing is written before the reading succeeds: a provider failure must
        leave the conversation exactly as it was, so the frontend's optimistic
        bubble rolls back cleanly.
        """
        attachment = self.repo.get_attachment(attachment_id)
        if attachment is None or attachment.user_id != user.id:
            raise ValueError("attachment not found")
        if attachment.message_id is not None:
            raise ValueError("attachment already used")
        reading = ImageReadingService().read(
            attachment, subject=s.subject, user_text=clean)

        user_row = self.repo.add_message(
            session_id=s.id, author="user", text=clean)
        self.repo.link_attachment(attachment_id, user_row.id)
        self._ensure_title(s, clean or reading["reading"], background_tasks)
        ai_row = self.repo.add_message(
            session_id=s.id, author="ai",
            text=self._reading_card_text(reading),
            image_reading=reading, image_reading_status="pending")
        return self._msg_out(user_row), self._msg_out(ai_row)

    @staticmethod
    def _reading_card_text(reading: dict) -> str:
        """Plain-text fallback for the card, so history stays readable in any
        client that does not render `image_reading`."""
        quoted = "، ".join(reading.get("verbatim") or [])
        lines = [f"از تصویر خواندم: {reading['reading']}"]
        if quoted:
            lines.append(f"عیناً خواندم: {quoted}")
        lines.append("درست است؟ اگر جایی اشتباه است، همین‌جا بنویس.")
        return "\n\n".join(lines)

    @staticmethod
    def subject_mismatch(reading: dict, session_subject: str) -> str:
        """Persian note when the image looks like a different subject than the
        chat is locked to. Surfaced on the card so the student decides, rather
        than having retrieval quietly search the wrong corpus slice."""
        guess = (reading.get("subject") or "").strip()
        if guess and session_subject and guess != session_subject:
            return f"این تصویر به نظر «{guess}» است، نه «{session_subject}»."
        return ""
```

Add the imports at the top of the module:

```python
from backend.app.services.image_reading_service import (
    ImageReadingService, ImageUnreadable)
```

- [ ] **Step 7: Route the new argument and map the new errors**

In `backend/app/api/routes/tutor.py`, in `post_message`, pass the id through and
map the two new failures:

```python
        user_msg, ai_msg = svc.post_message(
            user, session_id, req.text, attachment_id=req.attachment_id,
            background_tasks=background_tasks)
```

and add these `except` clauses **above** the existing `except (ValueError, TypeError)`:

```python
    except ImageUnreadable as e:
        raise HTTPException(status_code=422,
                            detail={"code": "IMAGE_UNREADABLE", "message": e.message})
    except VisionError as e:
        raise llm_error(f"خواندن تصویر ناموفق بود: {e}")
```

with imports:

```python
from ai.rag.vision import VisionError
from backend.app.services.image_reading_service import ImageUnreadable
```

- [ ] **Step 8: Run the tests to verify they pass**

```bash
python -m pytest backend/tests/test_image_reading_service.py backend/tests/test_tutor.py -v
```

Expected: the new file passes and the existing tutor suite still passes. If
`to_chat_message` call sites were missed in Step 5, the existing suite catches it
here — fix the call sites, do not revert the change.

- [ ] **Step 9: Commit**

```bash
git add -f backend/app/services/image_reading_service.py \
  backend/app/services/tutor_service.py backend/app/schemas/tutor.py \
  backend/app/repositories/tutor_repository.py backend/app/api/routes/tutor.py \
  backend/tests/test_image_reading_service.py
git commit -m "feat: read an attached image into a pending tutor reading"
```

---

### Task 7: Confirm and correct — the reading becomes the question

**Files:**
- Modify: `backend/app/services/tutor_service.py`
- Modify: `backend/app/api/routes/tutor.py`
- Test: `backend/tests/test_tutor_image_flow.py`

**Interfaces:**
- Produces:
  - `POST /api/app/tutor/sessions/{sid}/messages/{mid}/confirm-reading` →
    `PostMessageResponse` (NOT streamed — it mirrors `post_message`, not
    `post_message_stream`; the streaming path stays text-only)
  - `POST /api/app/tutor/sessions/{sid}/messages/{mid}/skip-reading` → `{"status": "skipped"}`
  - `TutorService.confirm_reading(user, session_id, message_id, background_tasks=None)`
  - `TutorService._pending_reading(session_id) -> TutorMessage | None`
  - `TutorService._effective_question(reading, user_text) -> str`

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/test_tutor_image_flow.py
"""End-to-end behaviour of the confirm / correct fork, with the RAG boundary
and the vision boundary both stubbed."""
import pytest

READING = {"kind": "chart", "reading": "نمودار فنر", "subject": "فیزیک",
           "data": {}, "verbatim": ["زمان (s)", "10"],
           "query": "نمودار نیروی فنر", "unclear": []}


def test_confirming_answers_from_the_reading_query(client, auth_headers,
                                                   session_id, stub_rag, stub_vision):
    stub_vision.reading = dict(READING)
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "توضیحش بده",
                               "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    assert posted["ai"]["image_reading"]["status"] == "pending"
    assert posted["user"]["attachment_url"], "the image renders in history"

    mid = posted["ai"]["id"]
    res = client.post(
        f"/api/app/tutor/sessions/{session_id}/messages/{mid}/confirm-reading",
        headers=auth_headers)
    assert res.status_code == 200
    assert "نمودار نیروی فنر" in stub_rag.last_query


def test_correcting_rebuilds_the_query_before_retrieval(
        client, auth_headers, session_id, stub_rag, stub_vision):
    """The load-bearing case: a wrong reading corrected by the student must not
    leave retrieval searching for the wrong thing."""
    stub_vision.reading = dict(READING)
    stub_vision.revised = dict(READING, reading="آونگ ساده",
                               query="آونگ ساده دورهٔ تناوب")
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                json={"text": "", "attachment_id": up["attachment_id"]},
                headers=auth_headers)
    client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                json={"text": "این آونگ است نه فنر"}, headers=auth_headers)
    assert "آونگ" in stub_rag.last_query
    assert "فنر" not in stub_rag.last_query


def test_any_text_while_pending_is_a_correction_not_a_new_question(
        client, auth_headers, session_id, stub_rag, stub_vision):
    """A corrective sentence names a topic and would classify as a standalone
    question. The pending card must claim it regardless."""
    stub_vision.reading = dict(READING)
    stub_vision.revised = dict(READING, reading="آونگ ساده",
                               query="آونگ ساده دورهٔ تناوب")
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]
    client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                json={"text": "این آونگ است نه فنر"}, headers=auth_headers)
    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    card = next(m for m in msgs if m["id"] == mid)
    assert card["image_reading"]["status"] == "corrected"


def test_dismissing_a_card_marks_it_skipped(
        client, auth_headers, session_id, stub_rag, stub_vision):
    stub_vision.reading = dict(READING)
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]
    client.post(
        f"/api/app/tutor/sessions/{session_id}/messages/{mid}/skip-reading",
        headers=auth_headers)
    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    card = next(m for m in msgs if m["id"] == mid)
    assert card["image_reading"]["status"] == "skipped"


def test_an_image_never_grades_a_pending_quiz(
        client, auth_headers, session_id, stub_rag, stub_vision, pending_quiz):
    stub_vision.reading = dict(READING)
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    assert posted["ai"]["image_reading"] is not None, "not graded as a quiz answer"
    # Read the status from the DB rather than guessing the serializer's shape:
    # grep `to_chat_message` for how quiz_status is exposed before asserting on
    # the JSON, and keep this assertion on the row itself.
    from backend.app.repositories.tutor_repository import TutorRepository
    row = TutorRepository(db_session).get_message(pending_quiz)
    assert row.quiz_status == "skipped"


def test_no_corpus_hit_means_no_explanation(
        client, auth_headers, session_id, stub_rag, stub_vision):
    """A chart with no textbook backing is refused, not explained from the image."""
    stub_vision.reading = dict(READING)
    stub_rag.hits = []
    up = client.post("/api/app/tutor/uploads",
                     files={"file": ("x.png", stub_vision.png, "image/png")},
                     headers=auth_headers).json()
    posted = client.post(f"/api/app/tutor/sessions/{session_id}/messages",
                         json={"text": "", "attachment_id": up["attachment_id"]},
                         headers=auth_headers).json()
    mid = posted["ai"]["id"]
    client.post(
        f"/api/app/tutor/sessions/{session_id}/messages/{mid}/confirm-reading",
        headers=auth_headers)
    msgs = client.get(f"/api/app/tutor/sessions/{session_id}/messages",
                      headers=auth_headers).json()["messages"]
    answer = msgs[-1]
    assert answer["answer_meta"]["grounding_status"] == "insufficient"
```

Build the `stub_rag`, `stub_vision`, `session_id` and `pending_quiz` fixtures in
this file. `stub_rag` records the query it was handed and returns a canned result
(`{"text", "grounding_status", "evidence", "answer_meta"}`); `stub_vision` patches
`ai.rag.vision.read_image` / `revise_reading` to return its `.reading` / `.revised`
attributes, and carries a small PNG as `.png`. Copy the app/client/auth wiring from
`backend/tests/test_daily_challenge_api.py`.

- [ ] **Step 2: Run the tests to verify they fail**

```bash
python -m pytest backend/tests/test_tutor_image_flow.py -v
```

Expected: 404 on `confirm-reading`, and the correction test fails because the next
message is still classified as a fresh question.

- [ ] **Step 3: Add the pending-reading fork to `post_message`**

In `tutor_service.py`, add the lookup (mirroring `_pending_quiz`):

```python
    def _pending_reading(self, session_id: str):
        """The newest AI message if it is still waiting on the student to confirm
        its image reading, else None. Mirrors `_pending_quiz`."""
        rows = self.repo.list_messages(session_id)
        for m in reversed(rows):
            if m.author != "ai":
                continue
            if m.image_reading and m.image_reading_status == "pending":
                return m
            return None
        return None
```

Then, in `post_message` (in the non-image path, right after the pending-quiz
grading), add:

```python
        # A pending card claims the next message, exactly as an open quiz does.
        # No intent classification: the router's «followup» means a rephrase or
        # a simplification request, and a bare correction like «این آونگ است نه
        # فنر» classifies as a standalone question — which would skip the card
        # and answer the wrong topic, fluently and with sources. The student
        # dismisses a card they no longer want with the explicit button instead
        # (Step 6), so this branch never has to guess.
        pending_reading = self._pending_reading(session_id)
        if pending_reading is not None:
            return self._apply_reading_correction(user, s, pending_reading, clean,
                                                  background_tasks)
```

and the handler:

```python
    def _apply_reading_correction(self, user: User, s: TutorSession, pending,
                                  clean: str, background_tasks):
        """The student answered a pending reading card. Re-derive the whole
        reading from their correction — `query` included — then answer.

        Rebuilding `query` is the point. Updating only the display text would
        leave retrieval searching for whatever the model first misread, and the
        answer would come back fluent, sourced, and about the wrong topic.
        """
        revised = ImageReadingService().revise(
            pending.image_reading, clean, subject=s.subject)
        self.repo.set_image_reading(pending.id, revised, "corrected")
        user_row = self.repo.add_message(session_id=s.id, author="user", text=clean)
        return self._answer_from_reading(user, s, revised, user_row,
                                         background_tasks)
```

- [ ] **Step 4: Add the shared answering path**

```python
    @staticmethod
    def _effective_question(reading: dict, user_text: str) -> str:
        """Turn a confirmed reading into the text the existing pipeline answers.

        This is the whole architecture in one function: after confirmation the
        image is gone and only text moves forward.
        """
        parts = []
        if user_text.strip():
            parts.append(user_text.strip())
        parts.append(f"محتوای تصویر: {reading.get('reading', '')}")
        quoted = "، ".join(reading.get("verbatim") or [])
        if quoted:
            parts.append(f"داده‌های خوانده‌شده از تصویر: {quoted}")
        data = reading.get("data") or {}
        if data:
            parts.append(f"جزئیات: {json.dumps(data, ensure_ascii=False)}")
        return "\n".join(parts)

    @staticmethod
    def _retrieval_query(reading: dict) -> str:
        """What retrieval searches for, per the spec's routing table.

        A photographed textbook page is the one case where the page's own text
        beats a keyword guess: it is literally corpus text, so matching it
        directly lands on the right chunks. Every other kind searches the
        concept keywords the reader derived.
        """
        if reading.get("kind") == "textbook_page":
            page_text = (reading.get("data") or {}).get("text") or ""
            if page_text.strip():
                return page_text.strip()
        return reading.get("query") or ""

    def _answer_from_reading(self, user: User, s: TutorSession, reading: dict,
                             user_row, background_tasks):
        """Answer a confirmed reading through the ordinary grounded path.

        Retrieval runs on `reading['query']`; the model additionally sees the
        image's own numbers via `original_text`. When retrieval comes back empty
        the existing «not found in the books» reply stands — an image is never a
        licence to answer ungrounded.
        """
        history = self._history_for(s.id)
        question = self._effective_question(reading, user_row.text)
        query = self._retrieval_query(reading) or question
        result = self.rag.generate_reply(s.subject, query, history=history,
                                         plan=None, original_text=question)
        result = self._decorate_result(result, {})
        ai_row = self.repo.add_message(
            session_id=s.id, author="ai", text=result["text"],
            grounding_status=result.get("grounding_status"),
            answer_meta=result.get("answer_meta"),
            evidence=result.get("evidence"),
            next_actions=result.get("next_actions"))
        return self._msg_out(user_row), self._msg_out(ai_row)
```

Add `import json` at the top of the module if absent, and this repository method:

```python
    def set_image_reading(self, message_id: str, reading: Optional[dict],
                          status: str) -> None:
        m = self.db.get(TutorMessage, message_id)
        if m is None:
            return
        if reading is not None:
            m.image_reading = reading
        m.image_reading_status = status
        self.db.commit()
```

- [ ] **Step 5: Add `confirm_reading` and its endpoint**

Service:

```python
    def confirm_reading(self, user: User, session_id: str, message_id: str,
                        background_tasks=None):
        """The student said the reading is right. Answer from it."""
        s = self._owned_session(user, session_id)
        m = self.repo.get_message(message_id)
        if m is None or m.session_id != s.id or not m.image_reading:
            raise ValueError("reading not found")
        if m.image_reading_status != "pending":
            raise ValueError("reading is not pending")
        self.repo.set_image_reading(message_id, None, "confirmed")
        # The caption lives on the user message just before the card.
        rows = self.repo.list_messages(s.id)
        user_row = next((r for r in reversed(rows)
                         if r.author == "user"), None)
        return self._answer_from_reading(user, s, m.image_reading, user_row,
                                         background_tasks)
```

Route:

```python
@router.post("/sessions/{session_id}/messages/{message_id}/confirm-reading",
             response_model=PostMessageResponse)
def confirm_reading(session_id: str, message_id: str,
                    background_tasks: BackgroundTasks,
                    user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Confirm an image reading and get the grounded answer built from it."""
    svc = _service(db)
    try:
        user_msg, ai_msg = svc.confirm_reading(
            user, session_id, message_id, background_tasks=background_tasks)
    except RateLimitError:
        raise rate_limited(_RATE_LIMIT_MSG)
    except URLError as e:
        raise retriever_error(f"retriever/LLM provider unreachable: {e}")
    except (ValueError, TypeError) as e:
        raise llm_error(f"tutor answer generation failed: {e}")
    return PostMessageResponse(user=user_msg, ai=ai_msg)
```

- [ ] **Step 6: Let the student dismiss a card explicitly**

Step 3 gives every message while a card is pending to the correction path. A
student who has moved on needs a way out that does not depend on guessing their
intent, so give them a button.

Service:

```python
    def skip_reading(self, user: User, session_id: str, message_id: str) -> None:
        """The student dropped the card without confirming it. Terminal."""
        s = self._owned_session(user, session_id)
        m = self.repo.get_message(message_id)
        if m is None or m.session_id != s.id or not m.image_reading:
            raise ValueError("reading not found")
        if m.image_reading_status == "pending":
            self.repo.set_image_reading(message_id, None, "skipped")
```

Route:

```python
@router.post("/sessions/{session_id}/messages/{message_id}/skip-reading")
def skip_reading(session_id: str, message_id: str,
                 user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Drop a pending image reading without answering from it."""
    _service(db).skip_reading(user, session_id, message_id)
    return {"status": "skipped"}
```

- [ ] **Step 7: Run the tests to verify they pass**

```bash
python -m pytest backend/tests/test_tutor_image_flow.py backend/tests/test_tutor.py -v
```

Expected: all pass.

- [ ] **Step 8: Commit**

```bash
git add -f backend/app/services/tutor_service.py backend/app/api/routes/tutor.py \
  backend/app/repositories/tutor_repository.py backend/tests/test_tutor_image_flow.py
git commit -m "feat: confirm or correct an image reading, then answer from it"
```

---

### Task 8: Attachment sweeps — orphans at 24h, retention at 30 days

**Files:**
- Modify: `backend/app/main.py` (startup hook)
- Test: `backend/tests/test_attachment_sweep.py`

**Interfaces:**
- Consumes: `TutorRepository.sweep_orphan_attachments`, `TutorRepository.sweep_expired_attachments`, `attachment_store.delete_file`
- Produces: `backend.app.main.sweep_orphan_uploads(db=None) -> int`, `backend.app.main.sweep_expired_uploads(db=None) -> int`

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_attachment_sweep.py
import io
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image

from backend.app.config import settings
from backend.app.main import sweep_expired_uploads, sweep_orphan_uploads
from backend.app.services import attachment_store


@pytest.fixture(autouse=True)
def _tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ATTACHMENT_DIR", str(tmp_path))
    yield


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (0, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


def test_sweep_removes_old_unlinked_uploads_and_their_files(db_session, user_id):
    from backend.app.repositories.tutor_repository import TutorRepository
    repo = TutorRepository(db_session)
    meta = attachment_store.save_upload(user_id, _png())
    row = repo.add_attachment(user_id=user_id, meta=meta)
    row.created_at = datetime.now(timezone.utc) - timedelta(hours=48)
    db_session.commit()

    assert sweep_orphan_uploads(db_session) == 1
    assert repo.get_attachment(meta["id"]) is None
    with pytest.raises(FileNotFoundError):
        attachment_store.read_bytes(meta["id"])


def test_sweep_keeps_a_recent_upload(db_session, user_id):
    from backend.app.repositories.tutor_repository import TutorRepository
    repo = TutorRepository(db_session)
    meta = attachment_store.save_upload(user_id, _png())
    repo.add_attachment(user_id=user_id, meta=meta)
    assert sweep_orphan_uploads(db_session) == 0
    assert repo.get_attachment(meta["id"]) is not None


def test_retention_sweep_deletes_a_linked_image_after_30_days(
        db_session, user_id, linked_message_id):
    from backend.app.repositories.tutor_repository import TutorRepository
    repo = TutorRepository(db_session)
    meta = attachment_store.save_upload(user_id, _png())
    row = repo.add_attachment(user_id=user_id, meta=meta)
    repo.link_attachment(meta["id"], linked_message_id)
    row.created_at = datetime.now(timezone.utc) - timedelta(days=31)
    db_session.commit()

    assert sweep_expired_uploads(db_session) == 1
    with pytest.raises(FileNotFoundError):
        attachment_store.read_bytes(meta["id"])
    # The conversation survives its photo.
    assert repo.get_message(linked_message_id) is not None


def test_retention_sweep_keeps_an_image_inside_the_window(
        db_session, user_id, linked_message_id):
    from backend.app.repositories.tutor_repository import TutorRepository
    repo = TutorRepository(db_session)
    meta = attachment_store.save_upload(user_id, _png())
    row = repo.add_attachment(user_id=user_id, meta=meta)
    repo.link_attachment(meta["id"], linked_message_id)
    row.created_at = datetime.now(timezone.utc) - timedelta(days=29)
    db_session.commit()
    assert sweep_expired_uploads(db_session) == 0
    assert repo.get_attachment(meta["id"]) is not None
```

Add `db_session`, `user_id` and `linked_message_id` fixtures locally, matching the
model test in Task 3. `linked_message_id` creates a session plus one user message
and yields that message's id.

- [ ] **Step 2: Run the test to verify it fails**

```bash
python -m pytest backend/tests/test_attachment_sweep.py -v
```

Expected: `ImportError: cannot import name 'sweep_orphan_uploads'`.

- [ ] **Step 3: Implement the sweep**

In `backend/app/main.py`:

```python
def sweep_orphan_uploads(db=None) -> int:
    """Delete uploads that were never attached to a message.

    A student can pick an image and never send it; without this the directory
    grows forever with files no conversation references.
    """
    from backend.app.database import SessionLocal
    from backend.app.repositories.tutor_repository import TutorRepository
    from backend.app.services import attachment_store

    own = db is None
    db = db or SessionLocal()
    try:
        ids = TutorRepository(db).sweep_orphan_attachments(older_than_hours=24)
        for attachment_id in ids:
            attachment_store.delete_file(attachment_id)
        return len(ids)
    finally:
        if own:
            db.close()
```

```python
def sweep_expired_uploads(db=None) -> int:
    """Delete image files past the 30-day retention window.

    Only the file and its row go. The message, the reading extracted from it and
    the answer all stay, so the conversation remains readable — `attachment_url`
    simply serialises as null and the client shows a placeholder. These are
    photos minors took at home; keeping them forever is not something the
    feature needs.
    """
    from backend.app.config import settings
    from backend.app.database import SessionLocal
    from backend.app.repositories.tutor_repository import TutorRepository
    from backend.app.services import attachment_store

    own = db is None
    db = db or SessionLocal()
    try:
        ids = TutorRepository(db).sweep_expired_attachments(
            older_than_days=settings.ATTACHMENT_RETENTION_DAYS)
        for attachment_id in ids:
            attachment_store.delete_file(attachment_id)
        return len(ids)
    finally:
        if own:
            db.close()
```

and call both once on startup, beside the existing `init_db()` call:

```python
    sweep_orphan_uploads()
    sweep_expired_uploads()
```

Startup-only is enough at this scale: the backend restarts on every deploy, and a
file surviving a few extra days breaks nothing. If the process ever runs for
months, move both calls onto the existing daily-challenge cron instead.

- [ ] **Step 4: Run the test to verify it passes**

```bash
python -m pytest backend/tests/test_attachment_sweep.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add -f backend/app/main.py backend/tests/test_attachment_sweep.py
git commit -m "feat: sweep orphaned and expired tutor uploads on startup"
```

---

### Task 9: Frontend — attach, downscale, upload

**Files:**
- Create: `front/curve/src/utils/downscaleImage.ts`
- Modify: `front/curve/src/shared/api/tutorApi.ts`
- Test: manual (this repo has no frontend test runner configured)

**Interfaces:**
- Produces:
  - `downscaleImage(file: File, maxEdge?: number): Promise<Blob>`
  - `uploadTutorImage(file: File): Promise<TutorUpload>` where
    `TutorUpload = { attachment_id: string; url: string; width: number; height: number }`
  - `ChatMessage.attachment_url?: string | null`, `ChatMessage.image_reading?: ImageReading | null`
  - `confirmReading(sessionId: string, messageId: string): Promise<{ user: ChatMessage; ai: ChatMessage }>`

- [ ] **Step 1: Write the downscale helper**

```typescript
// front/curve/src/utils/downscaleImage.ts

/**
 * Shrink an image to `maxEdge` on its long side and re-encode it as JPEG.
 *
 * This does three jobs at once, and all three matter:
 *  - a 12MP phone photo becomes a few hundred KB, which is the difference
 *    between a usable and an unusable upload on a mobile connection;
 *  - an iPhone HEIC becomes a JPEG the backend can read, because the browser
 *    decodes it for us on the way into the canvas;
 *  - the canvas re-encode drops every EXIF tag, GPS coordinates included. These
 *    are photos teenagers take at home.
 */
export async function downscaleImage(file: File, maxEdge = 1600): Promise<Blob> {
  const bitmap = await createImageBitmap(file)
  const scale = Math.min(1, maxEdge / Math.max(bitmap.width, bitmap.height))
  const width = Math.round(bitmap.width * scale)
  const height = Math.round(bitmap.height * scale)

  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('canvas unavailable')
  ctx.drawImage(bitmap, 0, 0, width, height)
  bitmap.close()

  return await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error('encode failed'))),
      'image/jpeg',
      0.85,
    )
  })
}
```

- [ ] **Step 2: Extend the API module**

In `front/curve/src/shared/api/tutorApi.ts`:

```typescript
/** What the vision boundary read out of an attached image, plus where the
 * student left it. `pending` means the card is still waiting on them. */
export interface ImageReading {
  kind: 'chart' | 'problem' | 'textbook_page' | 'other' | 'unreadable'
  reading: string
  subject: string
  data: Record<string, unknown>
  verbatim: string[]
  query: string
  unclear: string[]
  status: 'pending' | 'confirmed' | 'corrected' | 'skipped'
}

export interface TutorUpload {
  attachment_id: string
  url: string
  width: number
  height: number
}

/** Upload one image. The caller downscales first — see downscaleImage(). */
export async function uploadTutorImage(file: File): Promise<TutorUpload> {
  const blob = await downscaleImage(file)
  const body = new FormData()
  body.append('file', blob, 'image.jpg')
  const res = await fetch(`${BASE}/api/app/tutor/uploads`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${getToken() ?? ''}` },
    body, // no Content-Type: the browser sets the multipart boundary
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => null)
    throw new Error(detail?.detail?.message ?? 'آپلود عکس ناموفق بود.')
  }
  return (await res.json()) as TutorUpload
}

/** Confirm a pending reading and receive the grounded answer. */
export const confirmReading = (sessionId: string, messageId: string) =>
  apiFetch<{ user: ChatMessage; ai: ChatMessage }>(
    `/api/app/tutor/sessions/${sessionId}/messages/${messageId}/confirm-reading`,
    { method: 'POST' },
  )

/** Drop a pending reading without answering from it. */
export const skipReading = (sessionId: string, messageId: string) =>
  apiFetch<{ status: string }>(
    `/api/app/tutor/sessions/${sessionId}/messages/${messageId}/skip-reading`,
    { method: 'POST' },
  )
```

Add to the existing `ChatMessage` interface:

```typescript
  attachment_url?: string | null
  image_reading?: ImageReading | null
```

and add `sendMessage`'s optional attachment argument so the existing caller keeps
working:

```typescript
export const sendMessage = (sessionId: string, text: string, attachmentId?: string) =>
  apiFetch<{ user: ChatMessage; ai: ChatMessage }>(
    `/api/app/tutor/sessions/${sessionId}/messages`,
    { method: 'POST', body: JSON.stringify({ text, attachment_id: attachmentId }) },
  )
```

Import the helper at the top: `import { downscaleImage } from '../../utils/downscaleImage'`.

- [ ] **Step 3: Type-check**

```bash
cd front/curve && pnpm exec tsc -b --noEmit
```

Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add -f front/curve/src/utils/downscaleImage.ts front/curve/src/shared/api/tutorApi.ts
git commit -m "feat: add tutor image upload and downscale helpers to the frontend"
```

---

### Task 10: Frontend — the composer, the image bubble, the reading card

**Files:**
- Create: `front/curve/src/pages/Tutor/ImageReadingCard.tsx`
- Modify: `front/curve/src/pages/Tutor/TutorPage.tsx`
- Test: manual, in the running app

**Interfaces:**
- Consumes: `uploadTutorImage`, `confirmReading`, `ImageReading`, `ChatMessage.attachment_url`

- [ ] **Step 1: Build the reading card**

```tsx
// front/curve/src/pages/Tutor/ImageReadingCard.tsx
import type { ImageReading } from '../../shared/api/tutorApi'

/**
 * What the model read out of the student's image, shown before any answer.
 *
 * The verbatim quotes are the point of this card, not decoration: a wrong
 * summary reads plausibly, but a number that is not in the picture is obvious
 * to the person who took the photo. This is the system's main defence against
 * a confidently fabricated reading, so it must stay visible and readable.
 */
export function ImageReadingCard({
  reading,
  sessionSubject,
  onConfirm,
  onSkip,
  busy,
}: {
  reading: ImageReading
  sessionSubject: string
  onConfirm: () => void
  onSkip: () => void
  busy: boolean
}) {
  // The chat is locked to one subject; an image from another one would send
  // retrieval into the wrong corpus slice. Say so and let the student decide.
  const subjectMismatch =
    reading.subject && sessionSubject && reading.subject !== sessionSubject
      ? `این تصویر به نظر «${reading.subject}» است، نه «${sessionSubject}».`
      : ''
  const pending = reading.status === 'pending'
  return (
    <div className="tutor-reading-card">
      <p className="tutor-reading-card__lead">از تصویر خواندم:</p>
      <p className="tutor-reading-card__body">{reading.reading}</p>

      {reading.verbatim.length > 0 && (
        <ul className="tutor-reading-card__verbatim">
          {reading.verbatim.map((v) => (
            <li key={v}>{v}</li>
          ))}
        </ul>
      )}

      {reading.unclear.length > 0 && (
        <p className="tutor-reading-card__unclear">
          خوانا نبود: {reading.unclear.join('، ')}
        </p>
      )}

      {subjectMismatch && (
        <p className="tutor-reading-card__mismatch">{subjectMismatch}</p>
      )}

      {pending ? (
        <div className="tutor-reading-card__actions">
          <button type="button" onClick={onConfirm} disabled={busy}>
            درست است
          </button>
          <button type="button" onClick={onSkip} disabled={busy}>
            بی‌خیال
          </button>
          <span className="tutor-reading-card__hint">
            اگر جایی اشتباه است، همین‌جا برایم بنویس.
          </span>
        </div>
      ) : (
        <p className="tutor-reading-card__status">
          {reading.status === 'corrected'
            ? 'با اصلاح تو به‌روز شد.'
            : reading.status === 'skipped'
              ? 'تأیید نشد.'
              : 'تأیید شد.'}
        </p>
      )}
    </div>
  )
}
```

- [ ] **Step 2: Wire the composer**

In `TutorPage.tsx`:

1. Add state: `const [pendingImage, setPendingImage] = useState<TutorUpload | null>(null)`
   and `const [uploading, setUploading] = useState(false)`.
2. Add a hidden file input plus an attach button in the composer row:

```tsx
<input
  ref={fileInputRef}
  type="file"
  accept="image/*"
  hidden
  onChange={async (e) => {
    const file = e.target.files?.[0]
    e.target.value = '' // let the same file be picked twice
    if (!file) return
    setUploading(true)
    try {
      setPendingImage(await uploadTutorImage(file))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'آپلود عکس ناموفق بود.')
    } finally {
      setUploading(false)
    }
  }}
/>
<button type="button" onClick={() => fileInputRef.current?.click()} disabled={uploading}>
  افزودن عکس
</button>
```

3. Show a thumbnail of `pendingImage.url` above the input with a remove button
   while one is staged.
4. When sending, pass the id and clear it:
   `await sendMessage(sessionId, text, pendingImage?.attachment_id)` then
   `setPendingImage(null)`.
5. Allow sending with an empty text box when `pendingImage` is set — an image with
   no caption means «توضیحش بده».

**Do not route an image through the streaming send path.** The reading is short,
structured JSON, and `post_message` (non-streaming) is what returns the pending
card. Keep `streamSessionMessage` for text-only sends.

- [ ] **Step 3: Render the image and the card in the transcript**

In the message map, for a user message:

```tsx
{m.attachment_url ? (
  <img className="tutor-bubble__image" src={m.attachment_url} alt="عکس ارسالی" />
) : m.image_reading || wasImageMessage(m) ? (
  // Retention removed the file after 30 days; the reading and answer remain.
  <p className="tutor-bubble__image-gone">تصویر پس از ۳۰ روز حذف شده است.</p>
) : null}
```

A user message carries no `image_reading` of its own, so detect the placeholder
case from the AI card that follows it: when the next message in the list has an
`image_reading`, this user message had an image. Implement `wasImageMessage` as a
lookup over the already-fetched `messages` array — no extra request.

and for an AI message, before the markdown body:

```tsx
{m.image_reading && (
  <ImageReadingCard
    reading={m.image_reading}
    sessionSubject={session?.subject ?? ''}
    busy={confirming === m.id}
    onSkip={async () => {
      await skipReading(sessionId, m.id)
      await reloadMessages()
    }}
    onConfirm={async () => {
      setConfirming(m.id)
      try {
        const res = await confirmReading(sessionId, m.id)
        // The card's own status changed server-side, so refetch rather than
        // patching two messages by hand.
        await reloadMessages()
        void res
      } finally {
        setConfirming(null)
      }
    }}
  />
)}
```

- [ ] **Step 4: Style the card**

Follow the existing Tutor styles in the page's stylesheet. The card is a bordered
inset inside the AI bubble; `verbatim` items render as small monospace chips so a
number that is not in the image stands out. Respect the RTL layout and both
schemes (light deep-green, dark blaze-orange) — do not hard-code colors that only
work in one.

- [ ] **Step 5: Type-check and run the app**

```bash
cd front/curve && pnpm exec tsc -b --noEmit && pnpm dev
```

Then, by hand: attach a chart photo, confirm the reading, check the answer cites
book sources; attach a second one, correct the reading, confirm the answer follows
the correction; attach a blurry photo and check the Persian retry message; reload
the page and confirm the image still renders from history.

- [ ] **Step 6: Commit**

```bash
git add -f front/curve/src/pages/Tutor/ImageReadingCard.tsx \
  front/curve/src/pages/Tutor/TutorPage.tsx
git commit -m "feat: attach images in the tutor and confirm the reading before answering"
```

---

## Verification

Before calling this done:

```bash
python -m pytest backend/tests -q
cd front/curve && pnpm exec tsc -b --noEmit
```

Both must pass with no new failures. Then re-run the Task 1 probe images through
the real, assembled flow in the running app — the unit tests all stub the gateway,
so they prove the gates, not the model.
