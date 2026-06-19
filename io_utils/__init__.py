#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Small I/O helpers."""
import json
from typing import List

def write_jsonl(path: str, records: List[dict]):
    with open(path, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
