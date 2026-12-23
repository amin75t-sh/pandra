#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Path contract for Primary V2.

All V2 output is confined to ``ai/output/primary_v2/``; every path built from
an identifier or relative manifest entry is validated against traversal and
escaping symlinks before use.
"""
from pathlib import Path
from typing import Union

from ai.config.paths import BOOKS_DIR, OUTPUT_DIR

PRIMARY_BOOKS_ROOT = Path(BOOKS_DIR) / "primary" / "1405-1406"
PRIMARY_OUTPUT_ROOT = Path(OUTPUT_DIR) / "primary_v2"
MANIFEST_NAME = "manifest.json"
LOCKED_CONTENT_KINDS = ("staging", "releases", "reports", "snapshots")

# The four pilot titles (one per grade): science 3, math 4, farsi 5, social 6.
PILOT_CODES = ("306", "405", "503", "607")


class PathEscapeError(ValueError):
    """A path or identifier would leave its allowed root."""


def is_within(path: Path, root: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except (ValueError, OSError):
        return False


def safe_join(root: Union[str, Path], *parts: str) -> Path:
    """Join `parts` under `root`, rejecting absolute, '..' and escaping links."""
    root_path = Path(root)
    root_resolved = root_path.resolve()
    for part in parts:
        text = str(part)
        if not text or text.startswith("/") or "\\" in text:
            raise PathEscapeError(f"unsafe path component: {part!r}")
        if ".." in Path(text).parts:
            raise PathEscapeError(f"path traversal rejected: {part!r}")
    candidate = root_path.joinpath(*parts)
    resolved = candidate.resolve()
    if not is_within(resolved, root_resolved):
        raise PathEscapeError(f"path escapes root: {candidate}")
    # A symlink inside the tree that points outside is caught by resolve();
    # also refuse a symlink component in the leaf itself.
    if candidate.is_symlink() and not is_within(candidate.resolve(), root_resolved):
        raise PathEscapeError(f"symlink escapes root: {candidate}")
    return candidate


def safe_run_dir(kind: str, run_id: str, root: Union[str, Path, None] = None) -> Path:
    """Return `<root>/<kind>/<run_id>` only for an allowed kind and safe id."""
    if kind not in LOCKED_CONTENT_KINDS:
        raise ValueError(f"unknown content directory kind: {kind!r}")
    from ai.primary.evaluation import validate_run_id
    validate_run_id(run_id)
    base = Path(root) if root is not None else PRIMARY_OUTPUT_ROOT
    resolved_base = base.resolve()
    target = base / kind / run_id
    if not is_within(target.resolve(), resolved_base):
        raise PathEscapeError("run directory escapes primary v2 root")
    return target


def ensure_within(path: Union[str, Path], root: Union[str, Path]) -> Path:
    resolved = Path(path).resolve()
    if not is_within(resolved, Path(root)):
        raise PathEscapeError(f"{path} is outside {root}")
    return resolved
