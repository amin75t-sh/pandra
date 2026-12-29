#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tutor memory on mem0 (TUTOR_MEMORY=mem0).

Two mem0 stores on one Chroma client, both keyed by `run_id=session_id`:

  turns  every message, raw (`infer=False`), with a `seq` for ordering.
         `recent` reads it; follow-up chips depend on it being complete.
  facts  what the extraction LLM distils from each exchange (`infer=True`).
         `recall` searches it once a chat outgrows the `recent` window.

They are separate collections rather than one split by `agent_id`: mem0 treats
an `agent_id` scope as "facts about the assistant" and switches its extraction
prompt, and `recent` would otherwise have to page through every fact too.

`tutor_messages` stays the record of the chat. It is read here only to import a
chat that predates mem0 and to notice when mem0 missed a message — in both cases
the follow-up must still see the real last answer.
"""
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timezone
from typing import Dict, List

from backend.app.services.tutor_memory.legacy import LegacyMemory

log = logging.getLogger("tutor.memory")

# mem0's get_all defaults to 20 rows in no particular order; a chat is read
# whole and sorted here.
_TURN_LIMIT = 10000
_RECALL_TOP_K = 5
# forget_session re-lists until a chat is empty; a bound so a store that never
# empties (a delete silently failing) cannot spin forever.
_FORGET_MAX_ROUNDS = 20

# The facts store's whole system prompt, in place of mem0's own (see
# ClientsLLM). The output shape is what mem0's parser reads: {"memory": [...]}
# with `text` and `attributed_to` per item.
FACT_EXTRACTION_PROMPT = """\
تو حافظهٔ گفتگوی یک دانش‌آموز (دبستان یا دبیرستان) با معلم خصوصی‌اش (پاندرابات) را می‌نویسی.
در ورودی «Last k Messages» پیش‌زمینه است، «Existing Memories» چیزهایی است که قبلاً
ثبت شده و «New Messages» تبادل تازه است. فقط از «New Messages» چیزهایی را بیرون بکش
که در ادامهٔ همین گفتگو به کار می‌آیند؛ هر کدام یک جملهٔ کوتاه و مستقل به فارسی:
- صورت مسئله‌ای که دانش‌آموز مطرح کرده، با همهٔ عددها و واحدهایش، عیناً.
- موضوع یا فصل درسی که الان درباره‌اش حرف می‌زنند.
- اشتباه مفهومی یا بدفهمی‌ای که دانش‌آموز نشان داده.
- سبک توضیحی که خواسته (مثلاً «ساده‌تر»، «با مثال روزمره»، «مرحله‌به‌مرحله»).
- جوابی که به آن رسیده‌اند یا قدمی که در حل مسئله تمام شده.
احوال‌پرسی، تعارف، متن کتاب که در جواب معلم آمده و هر چیزی را که در «Existing Memories»
هست دوباره ننویس. اگر چیزی ارزش نگه‌داشتن ندارد، {"memory": []} بده.

خروجی فقط یک شیء JSON است، بدون هیچ متن دیگری:
{"memory": [{"id": "0", "text": "...", "attributed_to": "user"}]}
attributed_to برای چیزی که دانش‌آموز گفته "user" و برای چیزی که معلم داده "assistant" است.
"""

# How much of a tutor answer extraction sees: its end, where the result or the
# finished step is. mem0 sends the new exchange whole (an answer runs up to 2000
# tokens); older turns it cuts to 300 characters itself. `turns` keeps the
# whole answer for follow-ups.
_EXTRACT_ANSWER_CHARS = 800


class _Seq:
    """Strictly increasing ordering keys, even for two writes in the same ns."""

    def __init__(self):
        self._lock = threading.Lock()
        self._last = 0

    def next(self) -> int:
        with self._lock:
            self._last = max(time.time_ns(), self._last + 1)
            return self._last


_SEQ = _Seq()
# One worker: extraction for a chat runs in the order its turns happened, and the
# gateway never sees more than one extraction call at a time from this process.
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tutor-memory")


class Mem0Memory:
    def __init__(self, repo, *, turns, facts, run_async=None):
        self.repo = repo
        self._turns = turns
        self._facts = facts
        self._legacy = LegacyMemory(repo)
        self._run_async = run_async or _EXECUTOR.submit

    # ---- reads ----------------------------------------------------------------
    def recent(self, session_id: str, n: int) -> List[Dict[str, str]]:
        if n <= 0:
            return []
        try:
            from backend.app.services.tutor_scope import parse_memory_scope
            sid, rev = parse_memory_scope(session_id)
            target_rev = rev if rev is not None else 0
            try:
                db_rows = self.repo.list_messages(sid, subject_revision=target_rev) or []
            except TypeError:
                db_rows = self.repo.list_messages(sid) or []
            if not db_rows:
                return []
            rows = self._turn_rows(session_id)
            if not rows:
                rows = self._import(session_id, db_rows[-n:])
            elif rows[-1]["memory"] != db_rows[-1].text:
                log.warning("tutor memory: mem0 is behind the DB for session %s, "
                            "using the DB for this turn", session_id)
                return self._legacy.recent(session_id, n)
            return [{"role": r.get("role") or "user", "content": r["memory"]}
                    for r in rows[-n:]]
        except Exception:
            log.exception("tutor memory: recent failed for session %s", session_id)
            return self._legacy.recent(session_id, n)

    def recall(self, session_id: str, query: str, window: int = 8) -> List[str]:
        try:
            # Within the window everything is already in `recent`: skip the
            # search and its embedding call.
            if len(self._turn_rows(session_id)) <= window:
                return []
            hits = self._facts.search(query, filters={"run_id": session_id},
                                      top_k=_RECALL_TOP_K)["results"]
            return [h["memory"] for h in hits if h.get("memory")]
        except Exception:
            log.exception("tutor memory: recall failed for session %s", session_id)
            return []

    # ---- writes ---------------------------------------------------------------
    def remember(self, session_id: str, role: str, text: str) -> None:
        if not (text or "").strip():
            return
        try:
            self._add_turn(session_id, role, text, _SEQ.next())
        except Exception:
            log.exception("tutor memory: remember failed for session %s", session_id)

    def extract(self, session_id: str, user_text: str, ai_text: str) -> None:
        ai_text = ai_text or ""
        if len(ai_text) > _EXTRACT_ANSWER_CHARS:
            ai_text = "…" + ai_text[-_EXTRACT_ANSWER_CHARS:]
        messages = [{"role": role, "content": text}
                    for role, text in (("user", user_text), ("assistant", ai_text))
                    if (text or "").strip()]
        if not messages:
            return

        def job():
            try:
                self._facts.add(messages, run_id=session_id, infer=True)
            except Exception:
                log.exception("tutor memory: extraction failed for session %s",
                              session_id)

        try:
            self._run_async(job)
        except Exception:
            log.exception("tutor memory: could not schedule extraction")

    def forget_session(self, session_id: str, *, max_revision: int = 0) -> None:
        """Remove the chat (and every subject-switch segment) from Chroma AND
        from mem0's SQLite side tables.

        mem0's own delete leaves the text behind: `messages` keeps the last
        turns of every scope as extraction context, and `history` records each
        ADD and DELETE with the full text. A deleted chat must not survive on
        disk, so both are purged here.

        Queued behind any extraction still pending for this chat (the worker is
        FIFO), so a late extraction cannot write the chat back after the purge.
        `recent` already returns nothing once the chat's DB rows are gone."""
        from backend.app.services.tutor_scope import memory_scope_key
        keys = [memory_scope_key(session_id, r) for r in range(0, max(0, int(max_revision or 0)) + 1)]
        try:
            self._run_async(lambda: [self._forget_now(k) for k in keys])
        except Exception:
            log.exception("tutor memory: could not schedule forget for %s", session_id)

    def _forget_now(self, session_id: str) -> None:
        for store in (self._turns, self._facts):
            try:
                ids = set()
                for _ in range(_FORGET_MAX_ROUNDS):
                    rows = store.get_all(filters={"run_id": session_id},
                                         top_k=_TURN_LIMIT)["results"]
                    if not rows:
                        break
                    for r in rows:
                        ids.add(r["id"])
                        store.delete(r["id"])
                _purge_sqlite(store.db, session_id, ids)
            except Exception:
                log.exception("tutor memory: forget failed for session %s", session_id)

    # ---- helpers --------------------------------------------------------------
    def _turn_rows(self, session_id: str) -> List[dict]:
        rows = self._turns.get_all(filters={"run_id": session_id},
                                   top_k=_TURN_LIMIT)["results"]
        return sorted(rows, key=lambda r: (r.get("metadata") or {}).get("seq", 0))

    def _add_turn(self, session_id: str, role: str, text: str, seq: int) -> None:
        self._turns.add([{"role": role, "content": text}], run_id=session_id,
                        infer=False, metadata={"seq": seq})

    def _import(self, session_id: str, db_rows) -> List[dict]:
        """Copy a pre-mem0 chat's last messages in, ordered by when they were said."""
        for m in db_rows:
            if (m.text or "").strip():
                # SQLite hands back the stored UTC time without a zone; read as
                # local time it would land hours off from the live `seq`s.
                at = m.created_at
                if at.tzinfo is None:
                    at = at.replace(tzinfo=timezone.utc)
                seq = int(at.timestamp() * 1_000_000_000)
                self._add_turn(session_id, "assistant" if m.author == "ai" else "user",
                               m.text, seq)
        log.info("tutor memory: imported %d messages for session %s",
                 len(db_rows), session_id)
        return self._turn_rows(session_id)


def _purge_sqlite(db, session_id: str, memory_ids) -> None:
    """Delete a chat's rows from mem0's SQLiteManager (`db`).

    Uses mem0's own lock and BEGIN/COMMIT pattern. `messages` is keyed by the
    session scope string mem0 builds (`run_id=<id>` for a run-only scope);
    `history` has no session column, so it is keyed by the deleted memory ids."""
    ids = list(memory_ids)
    with db._lock:
        try:
            db.connection.execute("BEGIN")
            db.connection.execute("DELETE FROM messages WHERE session_scope = ?",
                                  (f"run_id={session_id}",))
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                db.connection.execute(
                    f"DELETE FROM history WHERE memory_id IN ({','.join('?' * len(chunk))})",
                    chunk)
            db.connection.execute("COMMIT")
        except Exception:
            db.connection.execute("ROLLBACK")
            raise


# ---- the process-wide stores ------------------------------------------------------
_stores_lock = threading.Lock()
_stores = None
_start_error = None


def _shared_stores():
    """(turns, facts), built once per process on the persistent volume.

    A failed start is remembered and re-raised, so a broken install is logged
    once instead of being retried (and logged) on every chat message."""
    global _stores, _start_error
    with _stores_lock:
        if _start_error is not None:
            raise _start_error
        if _stores is None:
            try:
                _stores = _build_stores()
            except Exception as e:
                _start_error = e
                raise
        return _stores


def _build_stores():
    # imported here so TUTOR_MEMORY=legacy never needs mem0 installed
    import chromadb

    from ai.rag.mem0_adapters import MEM0_HOME, make_memory

    os.makedirs(MEM0_HOME, exist_ok=True)
    client = chromadb.PersistentClient(path=os.path.join(MEM0_HOME, "chroma"))
    turns = make_memory("tutor_turns", client,
                        os.path.join(MEM0_HOME, "turns_history.db"))
    facts = make_facts_memory("tutor_facts", client,
                              os.path.join(MEM0_HOME, "facts_history.db"))
    return turns, facts


def make_facts_memory(collection_name: str, chroma_client, history_db_path: str):
    from ai.rag.mem0_adapters import make_memory

    return make_memory(collection_name, chroma_client, history_db_path,
                       extraction_prompt=FACT_EXTRACTION_PROMPT)
