#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only access to a sealed Primary V2 release.

`open_release(release_id)` validates the id and paths, requires release.json +
seal.json + context.sqlite3, and reads full unit/figure records from SQLite.
Chroma collections are opened lazily with get_collection only — a runtime never
creates collections and never reaches into V1 storage.
"""
import json
import re
import sqlite3
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional

from ai.primary.paths import PRIMARY_OUTPUT_ROOT, is_within
from ai.primary.units import Unit

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_UNIT_FIELDS = (
    "unit_id", "parent_id", "book_id", "education_level", "academic_year",
    "grade", "subject_id", "chapter_id", "lesson_id", "section", "exercise_no",
    "part", "kind", "sequence", "pdf_page", "printed_page", "bbox", "spans",
    "figure_ids", "requires_visual", "raw_text", "search_text", "source_sha256",
    "content_hash", "method", "confidence", "review_status", "review_reason",
    "bbox_provenance",
)


def _record_to_unit(record: Dict) -> Unit:
    data = {key: record.get(key) for key in _UNIT_FIELDS}
    data["review_reason"] = record.get("review_reason")
    data.setdefault("bbox", [])
    data.setdefault("spans", [])
    data.setdefault("figure_ids", [])
    data.setdefault("requires_visual", False)
    return Unit(**data)


class Release:
    def __init__(self, release_id: str, path: Path, manifest: Dict, seal: Dict):
        self.release_id = release_id
        self.path = Path(path)
        self.manifest = manifest
        self.seal = seal
        self._chroma_client = None
        self._chroma_collections: Dict[str, object] = {}

    # ---- metadata ---------------------------------------------------------
    @property
    def embedding_model(self) -> str:
        return (self.manifest.get("embedding") or {}).get("model", "")

    @property
    def embedding_dimension(self) -> int:
        return int((self.manifest.get("embedding") or {}).get("dimension", 0) or 0)

    def collection(self, subject_id: str) -> str:
        from ai.primary.index import collection_name

        expected = collection_name(subject_id)
        collections = self.manifest.get("collections") or {}
        info = collections.get(subject_id)
        name = info.get("name") if isinstance(info, dict) else info
        if not name:
            raise ValueError(f"subject {subject_id!r} has no collection in release {self.release_id}")
        if name != expected:
            raise ValueError(f"collection name mismatch: {name!r} != {expected!r}")
        return name

    def books(self) -> List[str]:
        return list(self.manifest.get("books") or [])

    # ---- sqlite (read-only) ----------------------------------------------
    def _connect(self):
        path = self.path / "context.sqlite3"
        return sqlite3.connect(f"file:{path}?mode=ro", uri=True)

    def unit(self, unit_id: str) -> Optional[Unit]:
        db = self._connect()
        try:
            row = db.execute("SELECT record_json FROM units WHERE unit_id=?",
                             (unit_id,)).fetchone()
        finally:
            db.close()
        if not row:
            return None
        return _record_to_unit(json.loads(row[0]))

    def units(self, *, book_id: Optional[str] = None,
              subject_id: Optional[str] = None) -> Iterator[Unit]:
        db = self._connect()
        try:
            sql = "SELECT record_json FROM units"
            clauses, args = [], []
            if book_id:
                clauses.append("book_id=?")
                args.append(book_id)
            if subject_id:
                clauses.append("subject_id=?")
                args.append(subject_id)
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY position"
            rows = db.execute(sql, args).fetchall()
        finally:
            db.close()
        for (record_json,) in rows:
            yield _record_to_unit(json.loads(record_json))

    def children(self, parent_id: str) -> List[Unit]:
        return [u for u in self.units() if u.parent_id == parent_id]

    def searchable_unit_ids(self) -> List[str]:
        db = self._connect()
        try:
            rows = db.execute(
                "SELECT unit_id FROM units WHERE searchable=1 ORDER BY position").fetchall()
        finally:
            db.close()
        return [r[0] for r in rows]

    def _outlines(self) -> Dict[str, Dict]:
        cached = getattr(self, "_outlines_cache", None)
        if cached is not None:
            return cached
        outlines: Dict[str, Dict] = {}
        try:
            db = self._connect()
            try:
                row = db.execute(
                    "SELECT value FROM metadata WHERE key='book_outlines'").fetchone()
            finally:
                db.close()
            if row:
                data = json.loads(row[0])
                if isinstance(data, dict):
                    outlines = {str(k): v for k, v in data.items() if isinstance(v, dict)}
        except Exception:  # noqa: BLE001 -- older releases have no metadata table entry
            outlines = {}
        if not outlines:
            try:
                catalog = json.loads((self.path / "catalog.json").read_text(encoding="utf-8"))
                for book in catalog.get("books") or []:
                    if isinstance(book, dict) and isinstance(book.get("outline"), dict):
                        bid = book.get("book_id") or book.get("code")
                        if bid:
                            outlines[str(bid)] = book["outline"]
            except Exception:  # noqa: BLE001
                pass
        self._outlines_cache = outlines
        return outlines

    def book_outline(self, book_id: str) -> Dict:
        """Stored chapter/lesson outline for a book (empty dict if absent)."""
        return dict(self._outlines().get(str(book_id)) or {})

    def figure(self, figure_id: str) -> Optional[Dict]:
        db = self._connect()
        try:
            row = db.execute("SELECT record_json FROM figures WHERE figure_id=?",
                             (figure_id,)).fetchone()
        finally:
            db.close()
        return json.loads(row[0]) if row else None

    def figure_file(self, figure_id: str) -> Optional[Path]:
        """Return the verified non-empty PNG path for figure_id inside figures/, or None."""
        if not isinstance(figure_id, str) or not _SAFE_ID.match(figure_id) or ".." in figure_id:
            return None
        figures_dir = self.path / "figures"
        candidate = figures_dir / f"{figure_id}.png"
        try:
            resolved = candidate.resolve()
            base_resolved = figures_dir.resolve()
        except OSError:
            return None
        if not is_within(resolved, base_resolved):
            return None
        if not resolved.is_file() or resolved.stat().st_size <= 0:
            return None
        return resolved

    def figures(self) -> List[Dict]:
        db = self._connect()
        try:
            rows = db.execute("SELECT record_json FROM figures ORDER BY figure_id").fetchall()
        finally:
            db.close()
        return [json.loads(r[0]) for r in rows]

    # ---- chroma (lazy, existing collections only) -------------------------
    def _client(self):
        if self._chroma_client is None:
            import chromadb
            self._chroma_client = chromadb.PersistentClient(
                path=str(self.path / "chroma"))
        return self._chroma_client

    def get_collection(self, subject_id: str):
        name = self.collection(subject_id)
        if name not in self._chroma_collections:
            # get_collection only: never create — a missing collection is a scope error
            self._chroma_collections[name] = self._client().get_collection(name)
        return self._chroma_collections[name]

    def dense_search(self, subject_id: str, vector: List[float], k: int = 20,
                     where: Optional[Dict] = None) -> List[Dict]:
        col = self.get_collection(subject_id)
        result = col.query(query_embeddings=[vector], n_results=k, where=where or None,
                           include=["documents", "metadatas", "distances"])
        out: List[Dict] = []
        ids = (result.get("ids") or [[]])[0]
        docs = (result.get("documents") or [[]])[0]
        metas = (result.get("metadatas") or [[]])[0]
        dists = (result.get("distances") or [[]])[0]
        for unit_id, doc, meta, dist in zip(ids, docs, metas, dists):
            payload = dict(meta or {})
            payload["unit_id"] = payload.get("unit_id") or unit_id
            payload["normalized_text"] = doc
            payload["distance"] = dist
            out.append({"payload": payload, "score": None, "distance": dist})
        return out


def open_release(release_id: str, root: Optional[Path] = None, *, strict: bool = True) -> Release:
    """Open a sealed release by id; refuses traversal, unsealed or partial dirs."""
    if not isinstance(release_id, str) or not _SAFE_ID.match(release_id) or ".." in release_id:
        raise ValueError(f"invalid release id: {release_id!r}")
    base = Path(root) if root is not None else Path(PRIMARY_OUTPUT_ROOT)
    releases_dir = base / "releases"
    release_dir = releases_dir / release_id
    try:
        resolved = release_dir.resolve()
        releases_resolved = releases_dir.resolve()
    except OSError as exc:
        raise ValueError(f"invalid release path: {exc}") from exc
    if not is_within(resolved, releases_resolved):
        raise ValueError("release path escapes releases directory")
    if not release_dir.is_dir():
        raise FileNotFoundError(f"release not found: {release_id}")
    manifest_path = release_dir / "release.json"
    seal_path = release_dir / "seal.json"
    if not manifest_path.exists() or not seal_path.exists():
        raise ValueError(f"release is not sealed or incomplete: {release_id}")
    if not (release_dir / "context.sqlite3").exists():
        raise ValueError(f"release context.sqlite3 missing: {release_id}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        seal = json.loads(seal_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"release metadata unreadable: {exc}") from exc
    if not seal.get("sealed") or seal.get("release_id") != release_id:
        raise ValueError(f"release seal invalid: {release_id}")
    if manifest.get("release_id") != release_id:
        raise ValueError(f"release manifest id mismatch: {release_id}")
    # Loader is part of the shared strict validation surface: the seal must
    # cover the exact manifest and QA/G1 gates must not be invalid/omitted.
    import hashlib
    manifest_sha = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    if seal.get("manifest_sha256") and seal.get("manifest_sha256") != manifest_sha:
        raise ValueError(f"release seal manifest hash mismatch: {release_id}")
    if not strict:
        return Release(release_id, release_dir, manifest, seal)
    try:
        qa_doc = json.loads((release_dir / "qa.json").read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"release qa unreadable: {exc}") from exc
    coverage = qa_doc.get("coverage") if isinstance(qa_doc, dict) else None
    gates = qa_doc.get("gates") if isinstance(qa_doc, dict) else None
    if not isinstance(coverage, dict) or not isinstance(gates, dict):
        raise ValueError(f"release qa incomplete: {release_id}")
    if int(coverage.get("missing_pages_total", 1) or 0) != 0 or \
            int(coverage.get("duplicate_pages_total", 1) or 0) != 0:
        raise ValueError(f"release qa coverage invalid: {release_id}")
    if gates.get("g1_pages_complete") is not True or coverage.get("g1_pages_complete") is False:
        raise ValueError(f"release g1 pages incomplete: {release_id}")
    for key in ("broken_links", "review_pages"):
        block = qa_doc.get(key)
        if not isinstance(block, dict) or int(block.get("count", 1) or 0) != 0:
            raise ValueError(f"release {key} unresolved: {release_id}")
    for key in ("pending", "pending_jobs"):
        val = qa_doc.get(key)
        if (isinstance(val, dict) and int(val.get("count", 0) or 0) > 0) or \
                (isinstance(val, (int, float)) and int(val) > 0) or \
                (isinstance(val, list) and val):
            raise ValueError(f"release pending work: {release_id}")
    return Release(release_id, release_dir, manifest, seal)
