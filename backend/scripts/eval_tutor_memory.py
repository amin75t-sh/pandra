#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Replay real tutor chats through the mem0 memory and show what it remembers.

Run before switching TUTOR_MEMORY=mem0, to judge on real Persian conversations
whether the extracted facts are worth having. Read-only against the app DB: the
chats are replayed into a throwaway mem0 store under --out (never the live one
in ai/output/mem0), with the real chat gateway and embedding service from ai/.env.

For each chat it prints, at its last message:
  legacy history  what the tutor sees today (last N messages)
  mem0 facts      everything extracted from the whole chat
  mem0 recall     the facts recalled for the last student message

Run from the PROJECT ROOT, against the same DATABASE_URL the API uses:

    python -m backend.scripts.eval_tutor_memory                  # 5 longest chats
    python -m backend.scripts.eval_tutor_memory --chats 10 --min-messages 20
    python -m backend.scripts.eval_tutor_memory --session <id>

Costs one extraction LLM call per exchange plus embeddings — keep --chats small.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile

from sqlalchemy import func, select

from backend.app.database import SessionLocal, init_db
from backend.app.models.tutor import TutorMessage, TutorSession
from backend.app.repositories.tutor_repository import TutorRepository
from backend.app.services.tutor_memory import LegacyMemory, Mem0Memory
from backend.app.services.tutor_memory.mem0_store import FACT_INSTRUCTIONS
from backend.app.services.tutor_service import MAX_HISTORY_TURNS


def _longest_chats(db, limit: int, min_messages: int) -> list[str]:
    count = func.count(TutorMessage.id)
    rows = db.execute(
        select(TutorSession.id).join(TutorMessage)
        .group_by(TutorSession.id).having(count >= min_messages)
        .order_by(count.desc()).limit(limit)).all()
    return [r[0] for r in rows]


def _replay(repo, sid: str, out_dir: str) -> None:
    import chromadb

    from ai.rag.mem0_adapters import make_memory

    client = chromadb.PersistentClient(path=os.path.join(out_dir, "chroma"))
    turns = make_memory(f"eval_turns_{sid[:8]}", client,
                        os.path.join(out_dir, f"{sid}_turns.db"))
    facts = make_memory(f"eval_facts_{sid[:8]}", client,
                        os.path.join(out_dir, f"{sid}_facts.db"),
                        custom_instructions=FACT_INSTRUCTIONS)
    # inline extraction: the facts must be there before they are printed
    memory = Mem0Memory(repo, turns=turns, facts=facts, run_async=lambda fn: fn())

    rows = repo.list_messages(sid)
    pending_user = ""
    for m in rows:
        if m.author == "user":
            pending_user = m.text
            memory.remember(sid, "user", m.text)
        else:
            memory.remember(sid, "assistant", m.text)
            memory.extract(sid, pending_user, m.text)
            pending_user = ""

    last_user = next((m.text for m in reversed(rows) if m.author == "user"), "")
    print(f"\n=== chat {sid} — {len(rows)} messages ===")
    print(f"\n-- legacy history (last {MAX_HISTORY_TURNS}) --")
    for h in LegacyMemory(repo).recent(sid, MAX_HISTORY_TURNS):
        print(f"[{h['role']}] {h['content'][:160]}")
    print("\n-- mem0 facts (whole chat) --")
    for f in facts.get_all(filters={"run_id": sid}, top_k=200)["results"]:
        print(f"• {f['memory']}")
    print(f"\n-- mem0 recall for the last message: «{last_user[:80]}» --")
    for note in memory.recall(sid, last_user, MAX_HISTORY_TURNS) or ["(nothing)"]:
        print(f"• {note}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--session", help="replay this one chat id")
    ap.add_argument("--chats", type=int, default=5, help="how many longest chats")
    ap.add_argument("--min-messages", type=int, default=12)
    ap.add_argument("--out", help="scratch dir for the throwaway mem0 store "
                                  "(default: a new temp dir)")
    args = ap.parse_args(argv)

    out_dir = args.out or tempfile.mkdtemp(prefix="eval_tutor_memory_")
    init_db()
    db = SessionLocal()
    try:
        repo = TutorRepository(db)
        sids = [args.session] if args.session else _longest_chats(
            db, args.chats, args.min_messages)
        if not sids:
            print("no chats match", file=sys.stderr)
            return 1
        for sid in sids:
            _replay(repo, sid, out_dir)
        print(f"\nthrowaway store: {out_dir}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
