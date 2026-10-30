#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mem0 plugged into this project's AI boundary.

mem0 normally builds its own OpenAI client for fact extraction and embeddings.
That would bypass `ai/rag/clients.py` — the one place retries, 429s, proxies and
the gateway's SSE-on-non-stream quirk are handled — so both are replaced here:

  ClientsLLM       mem0's `llm`             -> clients.chat()
  ClientsEmbedder  mem0's `embedding_model` -> clients.embed_texts() (BGE-M3)

mem0's config validator only accepts its built-in provider names and its
embedder factory has no registration hook, so `make_memory` builds a Memory with
an inert built-in provider and then swaps both attributes. The placeholder never
makes a call: building an OpenAI client does no I/O.

Import-time env: mem0 reads MEM0_TELEMETRY and MEM0_DIR when it is imported, so
both are defaulted before the import. Telemetry goes to PostHog, which is not
reachable from the production network and must never see learner text anyway.
"""
import os
from typing import Dict, List, Optional

from ai.config.paths import OUTPUT_DIR
from ai.rag.clients import EMBED_DIM, chat, embed_texts

MEM0_HOME = os.path.join(OUTPUT_DIR, "mem0")
os.environ.setdefault("MEM0_TELEMETRY", "False")
os.environ.setdefault("MEM0_DIR", MEM0_HOME)

from mem0 import Memory  # noqa: E402  (env above must be set first)

# Extraction output is a small JSON object; this caps a runaway reply.
_EXTRACTION_MAX_TOKENS = 1200
# `remember` and `recall` embed inside the learner's request (before `done` on
# the stream). One short attempt: a slow embedding service then costs a few
# seconds and a fallback to the DB history, not the default retry budget.
_EMBED_TIMEOUT = int(os.environ.get("MEM0_EMBED_TIMEOUT", "8"))


class ClientsLLM:
    """The only method mem0 calls on its llm is `generate_response`.

    `system_prompt` replaces mem0's own system message. mem0 2.0.5 sends its
    ADDITIVE_EXTRACTION_PROMPT (~34k characters, ~8k tokens) with every
    extraction and has no option to change it; `custom_instructions` only adds
    a section to the user message."""

    def __init__(self, system_prompt: Optional[str] = None):
        self.system_prompt = system_prompt

    def generate_response(self, messages: List[Dict], response_format=None,
                          tools=None, tool_choice: str = "auto", **_kw) -> str:
        if self.system_prompt and messages and messages[0].get("role") == "system":
            messages = [{"role": "system", "content": self.system_prompt}, *messages[1:]]
        # `response_format` is not forwarded: not every model behind the gateway
        # honours it, and the extraction prompt already demands JSON and mem0's
        # parser tolerates code fences around it.
        return chat(messages, max_tokens=_EXTRACTION_MAX_TOKENS, temperature=0.0)


class ClientsEmbedder:
    """mem0 calls `embed(text, action)` and `embed_batch(texts, action)`."""

    def embed(self, text, memory_action=None) -> List[float]:
        return embed_texts([text], timeout=_EMBED_TIMEOUT, attempts=1)[0]

    def embed_batch(self, texts, memory_action="add") -> List[List[float]]:
        texts = list(texts)
        if not texts:
            return []
        return embed_texts(texts, timeout=_EMBED_TIMEOUT, attempts=1)


def make_memory(collection_name: str, chroma_client, history_db_path: str,
                custom_instructions: Optional[str] = None,
                extraction_prompt: Optional[str] = None) -> Memory:
    """A mem0 Memory on `chroma_client` whose model calls go through clients.py."""
    memory = Memory.from_config({
        "vector_store": {"provider": "chroma",
                         "config": {"collection_name": collection_name,
                                    "client": chroma_client}},
        # inert placeholders, replaced below (see module docstring)
        "llm": {"provider": "openai", "config": {"api_key": "unused"}},
        "embedder": {"provider": "openai",
                     "config": {"api_key": "unused", "embedding_dims": EMBED_DIM}},
        "history_db_path": history_db_path,
        "custom_instructions": custom_instructions,
    })
    memory.llm = ClientsLLM(system_prompt=extraction_prompt)
    memory.embedding_model = ClientsEmbedder()
    return memory
