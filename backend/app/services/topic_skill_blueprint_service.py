#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build stable, per-node skill identities from a planner structure."""
import hashlib
import re
import unicodedata


def _skill_id(topic_id: str, node_key: str, label: str) -> str:
    identity = f"{node_key}\n{label}"
    normalized = unicodedata.normalize("NFKC", identity).strip().lower()
    normalized = re.sub(r"\s+", " ", normalized)
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:12]
    return f"{topic_id}:{digest}"


def build_topic_skill_blueprint(structure: dict, topic_id: str) -> list[dict]:
    raw_nodes = structure.get("nodes") or []
    skills: list[dict] = []
    previous_skill_id = None
    for index, raw in enumerate(raw_nodes, start=1):
        label = str(raw.get("header") or f"مرحله {index}").strip()
        node_key = str(raw.get("id") or f"node_{index}")
        target_skill_id = _skill_id(topic_id, node_key, label)
        prerequisites = [previous_skill_id] if previous_skill_id else []
        skills.append({
            "node_key": node_key,
            "label": label,
            "target_skill_id": target_skill_id,
            "prerequisite_skill_ids": prerequisites,
        })
        previous_skill_id = target_skill_id
    return skills
