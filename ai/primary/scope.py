#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Server-validated educational scopes for Primary V2 retrieval."""
from dataclasses import dataclass
from typing import List, Optional

PRIMARY_GRADES = ("3", "4", "5", "6")
HIGH_SCHOOL_GRADES = ("10", "11", "12")


@dataclass(frozen=True)
class Scope:
    grade: str
    book_id: Optional[str]
    subject_id: str
    release_id: str

    def __post_init__(self):
        object.__setattr__(self, "grade", str(self.grade))
        object.__setattr__(self, "subject_id", str(self.subject_id))
        object.__setattr__(self, "release_id", str(self.release_id))
        if self.book_id is not None:
            object.__setattr__(self, "book_id", str(self.book_id))

    def is_primary(self) -> bool:
        return self.grade in PRIMARY_GRADES

    def to_dict(self):
        return {
            "grade": self.grade, "book_id": self.book_id,
            "subject_id": self.subject_id, "release_id": self.release_id,
        }


def validate_scope(scope: Scope, release=None) -> List[str]:
    """Return validation errors; an invalid scope must never widen to V1."""
    errors: List[str] = []
    if not isinstance(scope, Scope):
        return ["scope_type_invalid"]
    if scope.grade not in PRIMARY_GRADES:
        errors.append("grade_not_primary")
    if not scope.subject_id:
        errors.append("subject_missing")
    if scope.release_id and release is not None and scope.release_id != release.release_id:
        errors.append("release_mismatch")
    if release is not None:
        books = set(release.books())
        if scope.book_id:
            if books and scope.book_id not in books:
                errors.append("book_not_in_release")
        else:
            errors.append("book_missing")
        collections = release.manifest.get("collections") or {}
        if scope.subject_id not in collections:
            errors.append("subject_not_in_release")
    return errors
