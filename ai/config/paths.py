#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Filesystem anchors for the ai/ package (resolved relative to this file so they
work regardless of the current working directory)."""
import os as _os

# this file lives at ai/config/paths.py -> two levels up is the ai/ directory.
# Other modules should import AI_DIR/OUTPUT_DIR/BOOKS_DIR/ENV_FILE from here instead
# of recomputing dirname(__file__) themselves, so moving a module can't break paths.
AI_DIR = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
OUTPUT_DIR = _os.path.join(AI_DIR, "output")
BOOKS_DIR = _os.path.join(AI_DIR, "books")
ENV_FILE = _os.path.join(AI_DIR, ".env")
PROMPTS_FILE = _os.path.join(AI_DIR, "config", "prompts.yaml")

# backward-compatible private alias
_AI_DIR = AI_DIR
