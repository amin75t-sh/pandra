#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Primary V2 learning: scoped evidence, lesson context, catalog and guards.

Everything here reads only the sealed Primary release within the learner's
fixed Scope; V1 stores/retrieval/planners are never consulted for primary data.
"""
from typing import Dict, Iterable, List, Optional

from ai.primary.release import open_release
from ai.primary.retrieve import search as primary_search
from ai.primary.scope import Scope, validate_scope
from ai.primary.units import Unit
from backend.app.errors import APIError
from backend.app.schemas.roadmap_coverage import (
    CoverageManifest, EvidenceGroup, SourceAnchor,
)
from backend.app.services.primary.access import (
    GRADE_LABELS, SUBJECT_LABELS, SUBJECT_SUFFIX, PrimaryDomainError,
    book_id_for, capabilities, configured_grades, load_primary_release,
    normalize_primary_subject, primary_grade_of, ready_grades, resolve_scope,
    subject_ready, user_allowed,
)

_SUFFIX_TO_SUBJECT = {v: k for k, v in SUBJECT_SUFFIX.items()}


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _request_text(request) -> str:
    if isinstance(request, str):
        return request
    for key in ("user_request", "topic", "topic_id", "query", "text"):
        value = _get(request, key)
        if value:
            return str(value)
    return ""


class PrimaryLearning:
    def __init__(self, release=None, *, user=None, settings_obj=None,
                 query_embedder=None, search_fn=None):
        self._release = release
        self.user = user
        self.settings = settings_obj
        self.query_embedder = query_embedder
        self.search_fn = search_fn

    # ---- release/user helpers --------------------------------------------
    @property
    def release(self):
        if self._release is None:
            self._release = load_primary_release(self.settings)
        return self._release

    def _require_release(self):
        release = self.release
        if release is None:
            raise PrimaryDomainError("PRIMARY_RELEASE_UNAVAILABLE", 503,
                                     "نسخه محتوای دبستان در دسترس نیست.")
        return release

    def learning_gate(self, user=None) -> Dict:
        from backend.app.config import settings as default_settings
        s = self.settings or default_settings
        target = user or self.user
        if primary_grade_of(target) is None:
            return {"is_primary": False, "active": False}
        caps = capabilities(target, settings_obj=s)
        if not getattr(s, "PRIMARY_V2_LEARNING_ENABLED", False):
            raise PrimaryDomainError(
                "PRIMARY_LEARNING_DISABLED", 403,
                "امکانات یادگیری و آزمون پایه‌های دبستان فعال نیست.")
        if not caps.get("primary_active"):
            raise PrimaryDomainError(
                "PRIMARY_DISABLED", 403,
                "دسترسی پایه‌های دبستان برای این حساب فعال نیست.")
        return {"is_primary": True, "active": True, **caps}

    def scope_for_request(self, user, request) -> Scope:
        """Resolve a fixed primary scope for a roadmap/adaptive/learning request.

        Raises a separate domain error before any reservation when primary
        learning is off, the profile is not allowed, or the requested book is
        outside the learner's grade.
        """
        self.learning_gate(user)
        book = _get(request, "book_id") or _get(request, "selected_book")
        metadata = _get(request, "metadata") or {}
        subject_token = None
        if book:
            # The requested book is checked against the learner's fixed scope;
            # client metadata never chooses another subject/grade.
            code = str(book).rsplit("_", 1)[-1]
            if len(code) == 3:
                subject_token = _SUFFIX_TO_SUBJECT.get(code[-2:])
        if not subject_token and isinstance(metadata, dict):
            subject_token = metadata.get("subject")
        if not subject_token:
            subject_token = _request_text(request)
        scope = resolve_scope(user, subject_token, settings_obj=self.settings)
        if scope is None:
            raise PrimaryDomainError("PRIMARY_SCOPE_INVALID", 403,
                                     "دامنهٔ دبستان برای این حساب معتبر نیست.")
        if book:
            code = str(book).rsplit("_", 1)[-1]
            expected = scope.book_id.rsplit("_", 1)[-1]
            if code != expected:
                raise PrimaryDomainError(
                    "PRIMARY_BOOK_OUT_OF_SCOPE", 403,
                    "این کتاب با پایه یا درس شما هم‌خوانی ندارد.")
        return scope

    def validate_session(self, user, session) -> Optional[Scope]:
        """Re-check a stored LearningSession/Roadmap scope before any work."""
        stored = getattr(session, "primary_scope", None)
        if not stored:
            if primary_grade_of(user) is not None:
                raise PrimaryDomainError(
                    "PRIMARY_SCOPE_MISMATCH", 409,
                    "این مورد با پایه دبستان هم‌خوانی ندارد.")
            return None
        self.learning_gate(user)
        release = self._require_release()
        if stored.get("release_id") != release.release_id:
            raise PrimaryDomainError(
                "PRIMARY_RELEASE_CHANGED", 409,
                "نسخهٔ محتوای دبستان تغییر کرده؛ لطفاً تازه شروع کن.")
        scope = resolve_scope(user, stored.get("subject_id"),
                              settings_obj=self.settings)
        current = scope.to_dict() if scope is not None else None
        expected = {k: stored.get(k) for k in
                    ("grade", "book_id", "subject_id", "release_id")}
        if current != expected:
            raise PrimaryDomainError(
                "PRIMARY_SCOPE_MISMATCH", 409,
                "پایه یا کتاب تغییر کرده؛ لطفاً گفتگوی تازه باز کن.")
        return scope

    def validate_job(self, job, user=None) -> Optional[Scope]:
        stored = getattr(job, "primary_scope", None)
        if not stored:
            return None
        if user is None:
            raise PrimaryDomainError("PRIMARY_SCOPE_MISMATCH", 409,
                                     "صاحب کار در دسترس نیست.")
        user_grade = primary_grade_of(user)
        if user_grade is None:
            raise PrimaryDomainError("PRIMARY_SCOPE_MISMATCH", 409,
                                     "پایه تحصیلی تغییر کرده است.")
        self.learning_gate(user)
        release = self._require_release()
        if stored.get("release_id") != release.release_id:
            raise PrimaryDomainError("PRIMARY_RELEASE_CHANGED", 409,
                                     "نسخه محتوا تغییر کرده است.")
        scope = resolve_scope(user, stored.get("subject_id"),
                              settings_obj=self.settings)
        expected = {k: stored.get(k) for k in
                    ("grade", "book_id", "subject_id", "release_id")}
        if scope is None or scope.to_dict() != expected:
            raise PrimaryDomainError("PRIMARY_SCOPE_MISMATCH", 409,
                                     "پایه یا کتاب تغییر کرده است.")
        return scope

    # ---- retrieval-backed learning context (adaptive/quiz/lesson) --------
    def _require_flags(self):
        from backend.app.config import settings as default_settings
        s = self.settings or default_settings
        if not getattr(s, "PRIMARY_V2_ENABLED", False):
            raise PrimaryDomainError("PRIMARY_DISABLED", 403,
                                     "دسترسی دبستان فعال نیست.")
        if not getattr(s, "PRIMARY_V2_LEARNING_ENABLED", False):
            raise PrimaryDomainError("PRIMARY_LEARNING_DISABLED", 403,
                                     "امکانات یادگیری دبستان فعال نیست.")
        return self._require_release()

    def session_scope(self, session) -> Optional[Scope]:
        """Return a validated Scope for a stored primary session.

        Returns None for non-primary sessions (so V1 paths stay unchanged).
        For a primary scope, validates flags, stored release, grade/book/
        subject and domain before any retrieval/generation/cost.
        """
        stored = getattr(session, "primary_scope", None)
        if not stored:
            return None
        release = self._require_flags()
        if not isinstance(stored, dict):
            raise PrimaryDomainError("PRIMARY_SCOPE_INVALID", 409,
                                     "دامنه دبستان معتبر نیست.")
        if stored.get("release_id") != release.release_id:
            raise PrimaryDomainError("PRIMARY_RELEASE_CHANGED", 409,
                                     "نسخهٔ محتوای دبستان تغییر کرده است.")
        scope = Scope(
            grade=str(stored.get("grade") or ""),
            book_id=str(stored.get("book_id") or ""),
            subject_id=str(stored.get("subject_id") or ""),
            release_id=release.release_id,
        )
        errors = validate_scope(scope, release)
        if errors:
            raise PrimaryDomainError("PRIMARY_SCOPE_INVALID", 403,
                                     "دامنه دبستان معتبر نیست.")
        return scope

    def rag_context(self, scope: Scope, query: str, *, top_k: int = 5) -> Dict:
        """Full primary chunks for lesson/quiz/roadmap generation.

        Uses only the sealed V2 release scoped by fixed grade/book/subject/
        release. Raises PRIMARY_EVIDENCE_MISSING before any model call when
        no valid evidence exists; never falls back to V1 retrieval.
        """
        release = self._require_flags()
        errors = validate_scope(scope, release)
        if errors:
            raise PrimaryDomainError("PRIMARY_SCOPE_INVALID", 403,
                                     "دامنه دبستان معتبر نیست.")
        text = str(query or "").strip()
        if not text:
            raise PrimaryDomainError("PRIMARY_EMPTY_REQUEST", 422,
                                     "موضوع درخواست خالی است.")
        if self.search_fn is not None:
            result = self.search_fn(release, scope, text)
        else:
            result = primary_search(release, scope, text,
                                    query_embedder=self.query_embedder)
        if getattr(result, "action", None) != "answer" or not getattr(result, "hits", None):
            reason = getattr(result, "reason", None) or "no_evidence"
            raise PrimaryDomainError("PRIMARY_EVIDENCE_MISSING", 409,
                                     f"شاهد معتبری در کتاب دبستان پیدا نشد ({reason}).")
        chunks: List[Dict] = []
        seen_ids = set()
        for hit in result.hits[:top_k]:
            if hit.unit_id in seen_ids:
                continue
            unit = release.unit(hit.unit_id)
            if unit is None or unit.kind == "section":
                continue
            if (str(unit.grade) != scope.grade or unit.subject_id != scope.subject_id
                    or (scope.book_id and unit.book_id != scope.book_id)):
                continue
            if unit.printed_page is None:
                continue
            seen_ids.add(unit.unit_id)
            chunks.append({
                "chunk_id": unit.unit_id,
                "book": unit.book_id,
                "book_id": unit.book_id,
                "grade": str(unit.grade),
                "subject": unit.subject_id,
                "chapter": unit.chapter_id,
                "lesson": unit.lesson_id,
                "section_title": unit.section,
                "page_start": unit.printed_page,
                "page_end": unit.printed_page,
                "type": unit.kind,
                "source_kind": "primary_v2",
                "authority_rank": 100,
                "is_official": True,
                "score": round(float(getattr(hit, "score", 0.0) or 0.0), 4),
                "text": unit.raw_text or "",
                "search_text": unit.search_text or "",
                "figure_ids": list(unit.figure_ids or []),
                "requires_visual": bool(unit.requires_visual),
                "span_pdf_page": unit.pdf_page,
                "printed_page": unit.printed_page,
                "scope": scope.to_dict(),
            })
        if not chunks:
            raise PrimaryDomainError("PRIMARY_EVIDENCE_MISSING", 409,
                                     "شاهد معتبری در کتاب دبستان پیدا نشد.")
        return {
            "retrieval_status": "sufficient",
            "retrieval_method": "primary_v2_hybrid",
            "queries_used": [text],
            "filters_used": {"scope": scope.to_dict(), "_mode": "primary_v2"},
            "chunks": chunks,
        }

    # ---- evidence / context ----------------------------------------------
    def evidence(self, scope: Scope, request) -> CoverageManifest:
        release = self._require_release()
        errors = validate_scope(scope, release)
        if errors:
            raise APIError(422, "PRIMARY_SCOPE_INVALID", "دامنه جست‌وجوی دبستان معتبر نیست.",
                           {"errors": errors})
        text = _request_text(request).strip()
        if not text:
            raise APIError(422, "PRIMARY_EMPTY_REQUEST", "موضوع درخواست خالی است.")
        if self.search_fn is not None:
            result = self.search_fn(release, scope, text)
        else:
            result = primary_search(release, scope, text,
                                    query_embedder=self.query_embedder)
        anchors: List[SourceAnchor] = []
        for hit in result.hits:
            unit = release.unit(hit.unit_id)
            if unit is None or unit.kind == "section":
                continue
            if (str(unit.grade) != scope.grade or unit.subject_id != scope.subject_id
                    or (scope.book_id and unit.book_id != scope.book_id)):
                continue
            if unit.printed_page is None:
                continue
            anchors.append(SourceAnchor(
                chunk_id=unit.unit_id,
                content_hash=unit.content_hash,
                text=unit.raw_text,
                subject=SUBJECT_LABELS.get(scope.subject_id, scope.subject_id),
                book_id=unit.book_id,
                book=unit.book_id,
                grade=str(unit.grade),
                chapter=unit.chapter_id,
                section_title=unit.section,
                page_start=unit.printed_page,
                page_end=unit.printed_page,
                chunk_type=unit.kind,
                is_official=True,
                dense_score=float(hit.score or 0.0),
                lexical_score=float(hit.score or 0.0),
            ))
        groups: List[EvidenceGroup] = []
        for idx, anchor in enumerate(anchors, start=1):
            groups.append(EvidenceGroup(
                id=f"primary_group_{idx}",
                canonical_topic=text[:120],
                book_id=anchor.book_id, book=anchor.book,
                grade=anchor.grade, chapter=anchor.chapter,
                chunk_ids=[anchor.chunk_id], coverage_score=0.9,
                coverage_status="supported",
            ))
        return CoverageManifest(
            subject=SUBJECT_LABELS.get(scope.subject_id, scope.subject_id),
            requested_topic=text[:200], anchors=anchors,
            evidence_groups=groups,
        )

    def context(self, scope: Scope, source_ids: Iterable[str]) -> List[Dict]:
        """Full stored records for allowed source ids (never another scope)."""
        release = self._require_release()
        errors = validate_scope(scope, release)
        if errors:
            raise APIError(422, "PRIMARY_SCOPE_INVALID", "دامنه جست‌وجوی دبستان معتبر نیست.")
        allowed = set()
        for unit in release.units(book_id=scope.book_id, subject_id=scope.subject_id):
            if unit.kind != "section" and str(unit.grade) == scope.grade:
                allowed.add(unit.unit_id)
        out: List[Dict] = []
        for source_id in source_ids:
            if source_id not in allowed:
                continue
            unit = release.unit(source_id)
            if unit is None:
                continue
            record = unit.to_dict()
            record["chunk_id"] = unit.unit_id
            record["text"] = unit.raw_text
            record["source_scope"] = scope.to_dict()
            record["figures"] = [release.figure(fid) for fid in unit.figure_ids
                                 if release.figure(fid) is not None]
            out.append(record)
        return out

    # ---- catalog ----------------------------------------------------------
    def catalog_books(self) -> List[Dict]:
        """Catalog rows for the learner's grade; empty when learning is off."""
        try:
            self.learning_gate(self.user)
        except PrimaryDomainError:
            return []
        from backend.app.config import settings as default_settings
        s = self.settings or default_settings
        release = load_primary_release(s)
        if release is None or self.user is None:
            return []
        grade = primary_grade_of(self.user)
        if grade is None:
            return []
        configured = configured_grades(s)
        if grade not in configured or grade not in ready_grades(release):
            return []
        books: List[Dict] = []
        for subject_id, label in SUBJECT_LABELS.items():
            if not subject_ready(release, grade, subject_id):
                continue
            book_id = book_id_for(grade, subject_id)
            chapters_map: Dict[str, str] = {}
            structure_error = None
            try:
                for unit in release.units(book_id=book_id, subject_id=subject_id):
                    if unit.kind != "section" and unit.chapter_id:
                        chapters_map.setdefault(str(unit.chapter_id),
                                                f"فصل {unit.chapter_id}")
            except Exception as exc:  # noqa: BLE001 -- never invent chapter 1
                chapters_map = {}
                structure_error = type(exc).__name__
            if structure_error:
                # Catalog still lists the book, but has no fabricated chapter.
                continue
            books.append({
                "book_id": book_id, "book": label, "subject": label,
                "grade": grade, "grade_label": GRADE_LABELS.get(grade, grade),
                "publisher": None, "is_official": True,
                "chapters": [{"chapter_id": cid, "title": title}
                             for cid, title in sorted(chapters_map.items())],
            })
        return books
