#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Loads ai/config/prompts.yaml — the single source for every system prompt
used by the live tutoring pipeline (ai/rag/*.py). Edit the YAML to tune prompt
wording; this module only needs to change when a call site needs a new
{placeholder}."""
import functools

import yaml

from .paths import PROMPTS_FILE


@functools.lru_cache(maxsize=1)
def _load() -> dict:
    with open(PROMPTS_FILE, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_prompt(dotted_key: str):
    """Fetch a raw prompt value (str/dict/list) by dotted path, e.g.
    'retrieve.answer_system' or 'quiz_generator.schema_hint'."""
    node = _load()
    for part in dotted_key.split("."):
        node = node[part]
    return node


def render_prompt(dotted_key: str, **kwargs) -> str:
    """Fetch a prompt template and str.format() it. A YAML value uses the same
    {name} / {{literal}} escaping rules as an f-string."""
    return get_prompt(dotted_key).format(**kwargs)
