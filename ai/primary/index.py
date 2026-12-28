#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build, verify and seal isolated Primary V2 indexes.

Every build writes a self-contained directory: SQLite context store (full
records, parents, spans, figures), per-subject Chroma collections, static JSONL
snapshots and a manifest. Embeddings are cached by (model, input text); parents
are never embedded. No V1 store or collection is ever referenced.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from ai.primary.paths import is_within
from ai.primary.visual import PROMPT_VERSION

FORMAT_VERSION = "primary_v2_1"
RULES_VERSION = "units_v1"
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def collection_name(subject_id: str) -> str:
    subject = str(subject_id or "").strip()
    if not re.fullmatch(r"[a-z_]+", subject):
        raise ValueError(f"invalid primary subject_id: {subject_id!r}")
    return f"primary_{subject}_books"


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _unit_record(unit) -> Dict:
    if isinstance(unit, dict):
        record = dict(unit)
    else:
        record = unit.to_dict() if hasattr(unit, "to_dict") else dict(vars(unit))
    required = ("unit_id", "book_id", "subject_id", "kind")
    for key in required:
        if not record.get(key):
            raise ValueError(f"unit missing required field {key}: {record!r}")
    record.setdefault("parent_id", None)
    record.setdefault("spans", [])
    record.setdefault("figure_ids", [])
    record.setdefault("search_text", record.get("raw_text") or "")
    record.setdefault("grade", "")
    record.setdefault("education_level", "primary")
    record.setdefault("sequence", 0)
    record.setdefault("pdf_page", 0)
    record.setdefault("printed_page", None)
    record.setdefault("requires_visual", False)
    record.setdefault("content_hash", "")
    return record


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _unit_digest_for_id(record: Dict) -> Dict:
    return {
        "unit_id": record.get("unit_id"),
        "parent_id": record.get("parent_id"),
        "book_id": record.get("book_id"),
        "grade": str(record.get("grade") or ""),
        "subject_id": record.get("subject_id"),
        "chapter_id": record.get("chapter_id"),
        "lesson_id": record.get("lesson_id"),
        "printed_page": record.get("printed_page"),
        "spans": record.get("spans") or [],
        "content_hash": record.get("content_hash"),
        "kind": record.get("kind"),
        "exercise_no": record.get("exercise_no"),
        "part": record.get("part"),
        "search_text": record.get("search_text"),
        "raw_text_sha256": hashlib.sha256(
            str(record.get("raw_text") or "").encode("utf-8")).hexdigest(),
        "figure_ids": sorted(record.get("figure_ids") or []),
        "requires_visual": bool(record.get("requires_visual")),
        "bbox_provenance": record.get("bbox_provenance") or "real",
    }


def _page_digest_for_id(page: Dict) -> Dict:
    return {
        "book_id": page.get("book_id"),
        "pdf_page": int(page.get("pdf_page") or 0),
        "printed_page": page.get("printed_page"),
        "chapter_id": page.get("chapter_id"),
        "lesson_id": page.get("lesson_id"),
        "status": page.get("status"),
        "source_sha256": page.get("source_sha256"),
    }


def _figure_asset_hashes(figures: List[Dict], figure_assets_dir=None) -> Dict[str, str]:
    assets = Path(figure_assets_dir) if figure_assets_dir is not None else None
    hashes: Dict[str, str] = {}
    for fig in figures:
        fid = str(fig.get("figure_id") or "")
        if not fid:
            continue
        digest = fig.get("asset_sha256") or fig.get("sha256")
        if not digest and assets is not None:
            candidate = assets / f"{fid}.png"
            if candidate.is_file():
                digest = _sha256_file(candidate)
        if not digest:
            digest = fig.get("sha256") or ""
        hashes[fid] = str(digest or "")
    return hashes


def compute_build_id(unit_records: List[Dict], figures: List[Dict], pages: List[Dict],
                     model: str, dimension: int, rules_version: str = RULES_VERSION,
                     prompt_version: str = PROMPT_VERSION, *,
                     figure_assets_dir=None, asset_hashes: Optional[Dict[str, str]] = None,
                     outlines: Optional[Dict[str, Dict]] = None) -> str:
    """Deterministic release id covering content, scope, page/map metadata and assets.

    Any independent change to chapter/lesson/printed page mapping, unit text or
    spans, figure box/link or figure asset bytes yields a different id. Input
    order never affects the digest.
    """
    assets = dict(asset_hashes or {})
    if figure_assets_dir is not None or not assets:
        assets.update(_figure_asset_hashes(figures, figure_assets_dir))
    payload = {
        "format_version": FORMAT_VERSION,
        "rules_version": rules_version,
        "prompt_version": prompt_version,
        "embedding": {"model": model, "dimension": int(dimension)},
        "units": sorted((_unit_digest_for_id(r) for r in unit_records),
                        key=lambda r: str(r["unit_id"] or "")),
        "figures": sorted(
            ({"figure_id": f.get("figure_id"), "book_id": f.get("book_id"),
              "pdf_page": f.get("pdf_page"), "printed_page": f.get("printed_page"),
              "bbox": f.get("bbox"), "bbox_provenance": f.get("bbox_provenance") or "real",
              "description": f.get("description") or "",
              "review_status": f.get("review_status") or "auto",
              "unit_ids": sorted(f.get("unit_ids") or []),
              "asset_sha256": assets.get(str(f.get("figure_id") or ""), "")} for f in figures),
            key=lambda f: str(f["figure_id"])),
        "pages": sorted((_page_digest_for_id(p) for p in pages),
                        key=lambda p: (str(p["book_id"] or ""), int(p["pdf_page"] or 0))),
        "outlines": {
            str(book_id): {
                "chapters": outline.get("chapters") or [],
                "lessons": outline.get("lessons") or [],
            }
            for book_id, outline in sorted((outlines or {}).items())
        },
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()[:24]


class EmbeddingCache:
    """Content-addressed vector cache keyed by model + exact input text."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path))
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS embeddings ("
            " model TEXT NOT NULL, text_hash TEXT NOT NULL, dimension INTEGER NOT NULL,"
            " vector TEXT NOT NULL, PRIMARY KEY (model, text_hash))")
        self._db.commit()

    @staticmethod
    def _text_hash(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def get(self, model: str, text: str) -> Optional[List[float]]:
        row = self._db.execute(
            "SELECT dimension, vector FROM embeddings WHERE model=? AND text_hash=?",
            (model, self._text_hash(text))).fetchone()
        if not row:
            return None
        vector = json.loads(row[1])
        if len(vector) != int(row[0]):
            return None
        return vector

    def put(self, model: str, text: str, vector: List[float]) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO embeddings (model, text_hash, dimension, vector)"
            " VALUES (?, ?, ?, ?)",
            (model, self._text_hash(text), len(vector), json.dumps(list(vector))))
        self._db.commit()

    def close(self) -> None:
        try:
            self._db.close()
        except Exception:  # noqa: BLE001
            pass


def _call_embedder(embedder, texts: List[str]) -> List[List[float]]:
    if hasattr(embedder, "embed"):
        vectors = embedder.embed(texts)
    elif callable(embedder):
        vectors = embedder(texts)
    else:
        raise TypeError("embedder must provide embed(texts) or be callable")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise ValueError("embedder returned wrong batch size")
    out: List[List[float]] = []
    for vector in vectors:
        if not isinstance(vector, (list, tuple)) or not vector:
            raise ValueError("embedder returned an empty or invalid vector")
        out.append([float(v) for v in vector])
    return out


def _embed_all(texts: List[str], embedder, model: str, cache: EmbeddingCache,
               batch_size: int = 64):
    expected_dim = getattr(embedder, "dimension", None)
    if expected_dim is not None:
        expected_dim = int(expected_dim)
        if expected_dim <= 0:
            raise ValueError("embedder dimension must be positive")
    vectors: List[Optional[List[float]]] = [None] * len(texts)
    missing_idx: List[int] = []
    missing_texts: List[str] = []
    cached = 0
    for index, text in enumerate(texts):
        cached_vec = cache.get(model, text)
        if cached_vec is not None:
            if expected_dim is not None and len(cached_vec) != expected_dim:
                raise ValueError(
                    f"cached vector dimension {len(cached_vec)} != expected {expected_dim}")
            vectors[index] = cached_vec
            cached += 1
        else:
            missing_idx.append(index)
            missing_texts.append(text)

    calls = 0
    batch_size = max(1, int(batch_size or 64))
    for start in range(0, len(missing_texts), batch_size):
        batch = missing_texts[start:start + batch_size]
        result = _call_embedder(embedder, batch)
        calls += 1
        for vector in result:
            if expected_dim is None:
                expected_dim = len(vector)
            if len(vector) != expected_dim:
                raise ValueError(
                    f"vector dimension {len(vector)} != expected {expected_dim}")
        for offset, vector in enumerate(result):
            idx = missing_idx[start + offset]
            vectors[idx] = vector
            cache.put(model, missing_texts[start + offset], vector)
    if expected_dim is None:
        expected_dim = 0
    return [v for v in vectors if v is not None], int(expected_dim), calls, cached


def _sanitize_meta(value):
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _chroma_metadata(record: Dict, release_id: str) -> Dict:
    meta = {}
    for key in ("unit_id", "book_id", "grade", "subject_id", "kind", "content_hash",
                "section", "exercise_no", "part", "chapter_id", "lesson_id"):
        value = _sanitize_meta(record.get(key))
        meta[key] = value if value is not None else ""
    meta["parent_id"] = record.get("parent_id") or ""
    meta["sequence"] = int(record.get("sequence") or 0)
    meta["pdf_page"] = int(record.get("pdf_page") or 0)
    printed = record.get("printed_page")
    meta["printed_page"] = int(printed) if isinstance(printed, (int, float)) else -1
    meta["requires_visual"] = bool(record.get("requires_visual"))
    meta["release_id"] = release_id
    meta["format_version"] = FORMAT_VERSION
    return meta


def _write_jsonl(path: Path, rows: Iterable[Dict]) -> int:
    count = 0
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def _create_context_db(db_path: Path, unit_records: List[Dict], figure_records: List[Dict],
                       page_records: List[Dict], meta: Dict) -> None:
    db = sqlite3.connect(str(db_path))
    try:
        db.executescript("""
            CREATE TABLE units (
                unit_id TEXT PRIMARY KEY,
                parent_id TEXT,
                book_id TEXT,
                grade TEXT,
                subject_id TEXT,
                kind TEXT,
                exercise_no TEXT,
                part TEXT,
                position INTEGER,
                searchable INTEGER NOT NULL,
                content_hash TEXT,
                search_text TEXT,
                raw_text TEXT,
                record_json TEXT NOT NULL
            );
            CREATE TABLE figures (
                figure_id TEXT PRIMARY KEY,
                book_id TEXT,
                pdf_page INTEGER,
                record_json TEXT NOT NULL
            );
            CREATE TABLE pages (
                book_id TEXT,
                pdf_page INTEGER,
                record_json TEXT NOT NULL,
                PRIMARY KEY (book_id, pdf_page)
            );
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT);
            CREATE INDEX idx_units_parent ON units(parent_id);
            CREATE INDEX idx_units_book ON units(book_id);
            CREATE INDEX idx_units_subject ON units(subject_id);
        """)
        for position, record in enumerate(unit_records):
            searchable = 1 if record.get("kind") != "section" else 0
            db.execute(
                "INSERT INTO units (unit_id, parent_id, book_id, grade, subject_id, kind,"
                " exercise_no, part, position, searchable, content_hash, search_text,"
                " raw_text, record_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (record.get("unit_id"), record.get("parent_id"), record.get("book_id"),
                 str(record.get("grade") or ""), record.get("subject_id"),
                 record.get("kind"), record.get("exercise_no"), record.get("part"),
                 position, searchable, record.get("content_hash"),
                 record.get("search_text") or "", record.get("raw_text") or "",
                 json.dumps(record, ensure_ascii=False)))
        for fig in figure_records:
            db.execute(
                "INSERT OR REPLACE INTO figures (figure_id, book_id, pdf_page, record_json)"
                " VALUES (?,?,?,?)",
                (fig.get("figure_id"), fig.get("book_id"), int(fig.get("pdf_page") or 0),
                 json.dumps(fig, ensure_ascii=False)))
        for page in page_records:
            db.execute(
                "INSERT OR REPLACE INTO pages (book_id, pdf_page, record_json)"
                " VALUES (?,?,?)",
                (page.get("book_id"), int(page.get("pdf_page") or 0),
                 json.dumps(page, ensure_ascii=False)))
        for key, value in meta.items():
            db.execute("INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
                       (key, json.dumps(value, ensure_ascii=False)))
        db.commit()
    finally:
        db.close()


def _build_chroma(chroma_dir: Path, child_records: List[Dict], vectors: List[List[float]],
                  release_id: str) -> Dict[str, Dict]:
    import chromadb

    chroma_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(chroma_dir))
    by_subject: Dict[str, List[int]] = {}
    for index, record in enumerate(child_records):
        by_subject.setdefault(str(record.get("subject_id")), []).append(index)
    collections: Dict[str, Dict] = {}
    for subject_id in sorted(by_subject):
        name = collection_name(subject_id)
        col = client.create_collection(name=name, metadata={"hnsw:space": "cosine"})
        indices = by_subject[subject_id]
        for start in range(0, len(indices), 128):
            chunk = indices[start:start + 128]
            col.add(
                ids=[child_records[i]["unit_id"] for i in chunk],
                embeddings=[vectors[i] for i in chunk],
                documents=[child_records[i].get("search_text") or "" for i in chunk],
                metadatas=[_chroma_metadata(child_records[i], release_id) for i in chunk],
            )
        collections[subject_id] = {"name": name, "count": col.count()}
    return collections


@dataclass
class BuildReport:
    build_id: str
    target: str
    units: int
    children: int
    parents: int
    embedded: int
    figures: int
    cached_embeddings: int
    embed_calls: int
    collections: Dict[str, Dict] = field(default_factory=dict)
    embedding_model: str = ""
    embedding_dimension: int = 0

    def collection(self, subject_id: str) -> str:
        return collection_name(subject_id)

    def to_dict(self) -> Dict:
        return {
            "build_id": self.build_id, "target": self.target, "units": self.units,
            "children": self.children, "parents": self.parents, "embedded": self.embedded,
            "figures": self.figures, "cached_embeddings": self.cached_embeddings,
            "embed_calls": self.embed_calls, "collections": self.collections,
            "embedding_model": self.embedding_model,
            "embedding_dimension": self.embedding_dimension,
        }


def _validate_target_path(target: Path) -> Path:
    target = Path(target)
    if ".." in target.parts:
        raise ValueError(f"unsafe build target: {target}")
    if target.exists():
        raise FileExistsError(f"build target already exists: {target}")
    return target


def build_index(units: Iterable, target: Path, embedder, *,
                figures: Optional[Iterable] = None,
                pages: Optional[Iterable] = None,
                catalog: Optional[Iterable] = None,
                qa: Optional[Dict] = None,
                figure_assets_dir: Optional[Path] = None,
                cache_dir: Optional[Path] = None,
                batch_size: int = 64,
                rules_version: str = RULES_VERSION,
                prompt_version: str = PROMPT_VERSION) -> BuildReport:
    """Build a complete, unsealed release directory at `target`."""
    target = _validate_target_path(target)
    unit_records = [_unit_record(u) for u in units]
    ids = [r.get("unit_id") for r in unit_records]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate unit_id in build input")
    figure_records = [dict(f) if not hasattr(f, "to_dict") else f.to_dict()
                      for f in (figures or [])]
    page_records = [dict(p) if not hasattr(p, "to_dict") else p.to_dict()
                    for p in (pages or [])]
    catalog_records = [dict(c) if not hasattr(c, "to_dict") else c.to_dict()
                       for c in (catalog or [])]

    from ai.primary.outline import derive_outline
    units_by_book: Dict[str, List[Dict]] = {}
    for record in unit_records:
        units_by_book.setdefault(str(record.get("book_id") or ""), []).append(record)
    outlines: Dict[str, Dict] = {}
    for book_id in sorted(units_by_book):
        code = book_id.rsplit("_", 1)[-1]
        page_map = None
        if len(code) == 3 and code.isdigit():
            try:
                from ai.primary.review import load_page_map
                page_map = load_page_map(code)
            except Exception:  # noqa: BLE001 -- outline enrichment is optional
                page_map = None
        outlines[book_id] = derive_outline(book_id, units_by_book[book_id], page_map)
    for entry in catalog_records:
        bid = str(entry.get("book_id") or "")
        outline = outlines.get(bid)
        if outline and (outline.get("chapters") or outline.get("lessons")):
            entry["outline"] = outline
    child_records = [r for r in unit_records if r.get("kind") != "section"]
    parent_count = len(unit_records) - len(child_records)

    model = str(getattr(embedder, "model", None) or getattr(embedder, "name", None)
                or "primary-embedder")
    cache_path = Path(cache_dir) / "embeddings.sqlite3" if cache_dir is not None else \
        Path(__file__).resolve().parent.parent / "output" / "primary_v2" / "cache" / "embeddings.sqlite3"
    cache = EmbeddingCache(cache_path)
    try:
        texts = [str(r.get("search_text") or r.get("raw_text") or "") for r in child_records]
        vectors, dimension, embed_calls, cached_count = _embed_all(
            texts, embedder, model, cache, batch_size=batch_size)
    finally:
        cache.close()
    if not dimension and child_records:
        raise ValueError("cannot determine embedding dimension")

    build_id = compute_build_id(unit_records, figure_records, page_records, model,
                                dimension, rules_version, prompt_version,
                                figure_assets_dir=figure_assets_dir,
                                outlines=outlines)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_dir = Path(tempfile.mkdtemp(prefix=f".{target.name}.building-", dir=str(target.parent)))
    try:
        (temp_dir / "figures").mkdir(parents=True, exist_ok=True)
        _write_jsonl(temp_dir / "units.jsonl", unit_records)
        _write_jsonl(temp_dir / "pages.jsonl", page_records)
        _write_jsonl(temp_dir / "figures" / "figures.jsonl", figure_records)
        figure_assets = 0
        if figure_assets_dir is not None:
            assets = Path(figure_assets_dir)
            if assets.is_dir():
                for fig in figure_records:
                    fid = fig.get("figure_id")
                    if not fid:
                        continue
                    src = assets / f"{fid}.png"
                    if src.is_file():
                        shutil.copy2(src, temp_dir / "figures" / f"{fid}.png")
                        figure_assets += 1
        (temp_dir / "catalog.json").write_text(
            json.dumps({"books": catalog_records}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        qa_payload = qa if isinstance(qa, dict) else {"schema_version": 1}
        (temp_dir / "qa.json").write_text(
            json.dumps(qa_payload, ensure_ascii=False, indent=2), encoding="utf-8")

        collections = _build_chroma(temp_dir / "chroma", child_records, vectors, build_id)
        _create_context_db(
            temp_dir / "context.sqlite3", unit_records, figure_records, page_records,
            {"release_id": build_id, "embedding_model": model,
             "embedding_dimension": dimension, "format_version": FORMAT_VERSION,
             "book_outlines": outlines})

        books = sorted({r.get("book_id") for r in unit_records if r.get("book_id")})
        data_hashes = {}
        for rel in ("catalog.json", "pages.jsonl", "units.jsonl",
                    "figures/figures.jsonl", "qa.json", "context.sqlite3"):
            data_hashes[rel] = _sha256_file(temp_dir / rel)
        manifest = {
            "schema_version": 1,
            "format_version": FORMAT_VERSION,
            "release_id": build_id,
            "sealed": False,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "rules_version": rules_version,
            "prompt_version": prompt_version,
            "embedding": {"model": model, "dimension": int(dimension)},
            "counts": {
                "units": len(unit_records), "children": len(child_records),
                "parents": parent_count, "figures": len(figure_records),
                "pages": len(page_records), "embedded": len(child_records),
            },
            "books": books,
            "books_ready": books,
            "collections": collections,
            "figure_assets": figure_assets,
            "data_hashes": data_hashes,
            "source": {"source_sha256": sorted(
                {r.get("source_sha256") for r in unit_records if r.get("source_sha256")})},
        }
        (temp_dir / "release.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8")
        os.replace(temp_dir, target)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    return BuildReport(
        build_id=build_id, target=str(target), units=len(unit_records),
        children=len(child_records), parents=parent_count,
        embedded=len(child_records), figures=len(figure_records),
        cached_embeddings=cached_count, embed_calls=embed_calls,
        collections=collections, embedding_model=model,
        embedding_dimension=int(dimension))


def verify_build(target: Path, *, check_retrieval: bool = True) -> Dict:
    """Strict shared validation for a staged or sealed Primary V2 build.

    Hashes alone are insufficient: QA/G1, books/pages/units/parents/figures/
    files and a fresh-process retrieval witness are validated independently.
    """
    target = Path(target)
    errors: List[str] = []
    result = {"ok": False, "errors": errors, "build_id": None, "counts": {}}
    if not target.is_dir():
        errors.append("build directory missing")
        return result
    manifest_path = target / "release.json"
    if not manifest_path.exists():
        errors.append("release.json missing")
        return result
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"release.json unreadable: {exc}")
        return result
    result["build_id"] = manifest.get("release_id")
    result["counts"] = manifest.get("counts", {})

    required = ("context.sqlite3", "units.jsonl", "pages.jsonl", "qa.json",
                "catalog.json", "figures/figures.jsonl", "chroma")
    for rel in required:
        if not (target / rel).exists():
            errors.append(f"missing {rel}")
    if errors:
        return result

    # static file hashes
    for rel, expected in (manifest.get("data_hashes") or {}).items():
        path = target / rel
        if not path.exists():
            errors.append(f"hashed file missing: {rel}")
        elif _sha256_file(path) != expected:
            errors.append(f"hash mismatch: {rel}")
    if not (manifest.get("data_hashes") or {}):
        errors.append("data_hashes_missing")

    def _read_jsonl(path: Path, label: str):
        try:
            return [json.loads(line) for line in
                    path.read_text(encoding="utf-8").split("\n") if line.strip()]
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label} unreadable: {exc}")
            return []

    unit_rows = _read_jsonl(target / "units.jsonl", "units.jsonl")
    page_rows = _read_jsonl(target / "pages.jsonl", "pages.jsonl")
    figure_rows = _read_jsonl(target / "figures" / "figures.jsonl", "figures")

    counts = manifest.get("counts") or {}
    manifest_books = list(manifest.get("books") or [])
    if not manifest_books:
        errors.append("manifest_books_missing")

    # ---- units / counts / ids ---------------------------------------------
    if len(unit_rows) != int(counts.get("units", -1)):
        errors.append(f"unit count {len(unit_rows)} != manifest {counts.get('units')}")
    unit_ids = [r.get("unit_id") for r in unit_rows]
    if any(not uid for uid in unit_ids):
        errors.append("unit_without_id")
    if len(unit_ids) != len(set(unit_ids)):
        errors.append("duplicate unit_id")
    id_set = set(unit_ids)
    children = [r for r in unit_rows if r.get("kind") != "section"]
    parents = [r for r in unit_rows if r.get("kind") == "section"]
    if len(children) != int(counts.get("children", -1)):
        errors.append(f"children count {len(children)} != manifest {counts.get('children')}")
    if "parents" in counts and len(parents) != int(counts.get("parents", -1)):
        errors.append(f"parents count {len(parents)} != manifest {counts.get('parents')}")
    if int(counts.get("embedded", -1)) != int(counts.get("children", -2)):
        errors.append("manifest_embedded_count_mismatch")
    page_keys = {(p.get("book_id"), int(p.get("pdf_page") or 0)) for p in page_rows}
    if len(page_keys) != len(page_rows):
        errors.append("duplicate_page")
    bad_books = sorted({r.get("book_id") for r in unit_rows
                        if r.get("book_id") not in manifest_books})
    if bad_books:
        errors.append(f"unit_book_not_in_manifest: {bad_books[:3]}")
    from ai.primary.units import compute_content_hash

    unit_by_id = {r.get("unit_id"): r for r in unit_rows if r.get("unit_id")}
    parent_children_count: Dict[str, int] = {}
    covered_content_pages: Dict[str, set] = {}
    unit_span_pages: Dict[str, set] = {}

    for record in unit_rows:
        uid = record.get("unit_id")
        bid = record.get("book_id")
        pid = record.get("parent_id")
        if pid is not None:
            parent_children_count[pid] = parent_children_count.get(pid, 0) + 1
            if pid not in id_set:
                errors.append(f"broken parent: {uid} -> {pid}")
        if record.get("kind") != "section" and not (record.get("search_text") or "").strip():
            errors.append(f"empty search_text: {uid}")
        txt_comb = str(record.get("raw_text") or "") + "\n" + str(record.get("search_text") or "")
        if "\ufffd" in txt_comb or "[ناخوانا]" in txt_comb:
            errors.append(f"unresolved_corrupt_text: {uid}")
        sp_pages = set()
        for span in record.get("spans") or []:
            pg = int(span.get("pdf_page") or 0)
            key = (bid, pg)
            sp_pages.add(pg)
            if key not in page_keys:
                errors.append(f"unit_page_missing: {uid} -> {key}")
        if not sp_pages and record.get("pdf_page"):
            sp_pages.add(int(record.get("pdf_page")))
        unit_span_pages[uid] = sp_pages
        if record.get("kind") != "section":
            covered_content_pages.setdefault(bid, set()).update(sp_pages)
        if record.get("truncated") is True:
            errors.append(f"unreported_truncation: {uid}")
        expected_hash = compute_content_hash(
            raw_text=str(record.get("raw_text") or ""),
            figure_ids=list(record.get("figure_ids") or []),
            parent_id=pid,
            kind=str(record.get("kind") or "explanation"),
            exercise_no=record.get("exercise_no"),
            part=record.get("part"),
            spans=list(record.get("spans") or []),
        )
        if record.get("content_hash") != expected_hash:
            errors.append(f"content_hash_mismatch: {uid}")

    for record in parents:
        uid = record.get("unit_id")
        if parent_children_count.get(uid, 0) == 0:
            errors.append(f"orphan_parent: {uid}")

    # ---- figures / files ---------------------------------------------------
    if len(figure_rows) != int(counts.get("figures", -1)):
        errors.append(f"figures count {len(figure_rows)} != manifest {counts.get('figures')}")
    figure_ids_list = [f.get("figure_id") for f in figure_rows]
    if len(figure_ids_list) != len(set(figure_ids_list)):
        errors.append("duplicate_figure_id")
    figure_by_id = {f.get("figure_id"): f for f in figure_rows if f.get("figure_id")}
    figure_ids = set(figure_by_id)
    referenced_figure_ids = set()
    for record in unit_rows:
        uid = record.get("unit_id")
        for fig_id in record.get("figure_ids") or []:
            referenced_figure_ids.add(fig_id)
            if fig_id not in figure_ids:
                errors.append(f"broken figure: {uid} -> {fig_id}")
            else:
                if uid not in set(figure_by_id[fig_id].get("unit_ids") or []):
                    errors.append(f"figure_link_asymmetric: {uid} -> {fig_id}")
    for fig in figure_rows:
        fid = fig.get("figure_id")
        f_page = int(fig.get("pdf_page") or 0)
        cross_ok = bool(fig.get("cross_page_ref") and fig.get("cross_page_evidence"))
        if fig.get("book_id") not in manifest_books:
            errors.append(f"figure_book_not_in_manifest: {fid}")
        if (fig.get("book_id"), f_page) not in page_keys:
            errors.append(f"figure_page_missing: {fid}")
        bbox = fig.get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4 or not all(
                isinstance(v, (int, float)) and 0.0 <= float(v) <= 1.0 for v in bbox):
            errors.append(f"figure_bbox_invalid: {fid}")
        for uid in fig.get("unit_ids") or []:
            if uid not in id_set:
                errors.append(f"figure_unknown_unit: {fid} -> {uid}")
                continue
            if fid not in set(unit_by_id[uid].get("figure_ids") or []):
                errors.append(f"figure_link_asymmetric: {fid} -> {uid}")
            if not cross_ok and f_page not in unit_span_pages.get(uid, set()):
                errors.append(f"figure_link_outside_span: {fid} -> {uid}")
        if fid in referenced_figure_ids and fig.get("review_status") == "needs_review":
            errors.append(f"referenced_figure_needs_review: {fid}")
        if fid in referenced_figure_ids or (fig.get("unit_ids") or []):
            png_path = target / "figures" / f"{fid}.png"
            try:
                ok_asset = png_path.is_file() and png_path.stat().st_size > 0
            except OSError:
                ok_asset = False
            if not ok_asset:
                errors.append(f"missing_figure_asset: {fid}")
    try:
        png_files = [p for p in (target / "figures").iterdir()
                     if p.is_file() and p.name != "figures.jsonl"]
    except Exception:  # noqa: BLE001
        png_files = []
    declared_assets = manifest.get("figure_assets")
    if declared_assets is None:
        errors.append("figure_assets_count_missing")
    elif int(declared_assets) != len(png_files):
        errors.append(f"figure_assets_count_mismatch: {len(png_files)} != {declared_assets}")

    # ---- pages / catalog / QA / G1 ----------------------------------------
    catalog_path = target / "catalog.json"
    try:
        catalog_doc = json.loads(catalog_path.read_text(encoding="utf-8"))
        catalog_books = catalog_doc.get("books") if isinstance(catalog_doc, dict) else None
    except Exception:  # noqa: BLE001
        catalog_books = None
    if not isinstance(catalog_books, list):
        errors.append("catalog_unreadable")
        catalog_books = []
    catalog_by_id = {}
    for item in catalog_books:
        if isinstance(item, dict) and item.get("book_id"):
            catalog_by_id[str(item["book_id"])] = item
            if item.get("book_id") not in manifest_books:
                errors.append(f"catalog_book_not_in_manifest: {item.get('book_id')}")
    for book_id in manifest_books:
        if book_id not in catalog_by_id:
            errors.append(f"catalog_book_missing: {book_id}")

    if len(page_rows) != int(counts.get("pages", -1)):
        errors.append(f"pages count {len(page_rows)} != manifest {counts.get('pages')}")
    pages_by_book: Dict[str, List[Dict]] = {}
    for page in page_rows:
        bid = page.get("book_id")
        if bid not in manifest_books:
            errors.append(f"page_book_not_in_manifest: {bid}")
        pages_by_book.setdefault(bid, []).append(page)
        status = str(page.get("status") or "")
        if status in ("review", "error", "pending"):
            errors.append(f"qa_unresolved_page: {bid}:{page.get('pdf_page')}:{status}")
        if status == "content":
            pg = int(page.get("pdf_page") or 0)
            if pg not in covered_content_pages.get(bid, set()):
                errors.append(f"uncovered_content_page: {bid}:{pg}")
        for block in page.get("blocks") or []:
            if isinstance(block, dict) and block.get("truncated") is True:
                errors.append(f"unreported_truncation_block: {bid}:{page.get('pdf_page')}")
    for book_id in manifest_books:
        if not pages_by_book.get(book_id):
            errors.append(f"book_without_pages: {book_id}")

    qa_path = target / "qa.json"
    try:
        qa_doc = json.loads(qa_path.read_text(encoding="utf-8")) if qa_path.exists() else {}
    except Exception:  # noqa: BLE001
        qa_doc = {}
    if not isinstance(qa_doc, dict) or not qa_doc:
        errors.append("qa_report_missing")
        qa_doc = {}
    coverage = qa_doc.get("coverage")
    if not isinstance(coverage, dict):
        errors.append("qa_coverage_missing")
    else:
        if int(coverage.get("missing_pages_total", -1)) != 0:
            errors.append("qa_missing_pages")
        if int(coverage.get("duplicate_pages_total", -1)) != 0:
            errors.append("qa_duplicate_pages")
        if "expected_pages_total" not in coverage or "pages_seen_total" not in coverage:
            errors.append("qa_coverage_totals_missing")
        else:
            if int(coverage.get("expected_pages_total") or 0) != len(page_rows):
                errors.append("qa_expected_pages_mismatch")
            if int(coverage.get("pages_seen_total") or 0) != len(page_rows):
                errors.append("qa_pages_seen_mismatch")
        if coverage.get("g1_pages_complete") is False:
            errors.append("g1_pages_complete_false")
        gates = qa_doc.get("gates")
        if not isinstance(gates, dict) or "g1_pages_complete" not in gates:
            errors.append("qa_g1_gate_missing")
        elif not gates.get("g1_pages_complete"):
            errors.append("g1_pages_complete_false")
        elif coverage.get("g1_pages_complete") is None:
            errors.append("qa_coverage_g1_flag_missing")
        status_counts = coverage.get("status_counts")
        actual_statuses: Dict[str, int] = {}
        for page in page_rows:
            st = str(page.get("status") or "unknown")
            actual_statuses[st] = actual_statuses.get(st, 0) + 1
        if not isinstance(status_counts, dict):
            errors.append("qa_status_counts_missing")
        else:
            for st in ("review", "error", "pending"):
                if int(status_counts.get(st, 0) or 0) > 0:
                    errors.append(f"qa_unresolved_{st}_pages")
            if {k: int(v) for k, v in status_counts.items()} != actual_statuses:
                errors.append("qa_status_counts_mismatch")
        cov_books = coverage.get("books")
        if not isinstance(cov_books, dict):
            errors.append("qa_books_missing")
        else:
            if set(cov_books.keys()) != set(manifest_books):
                errors.append("qa_books_mismatch")
            for bid in manifest_books:
                info = cov_books.get(bid)
                if not isinstance(info, dict):
                    continue
                actual_pages = sorted(int(p.get("pdf_page") or 0) for p in pages_by_book.get(bid, []))
                expected_pages = int(info.get("expected_pages") or 0)
                declared_pages = catalog_by_id.get(bid, {}).get("pages")
                if declared_pages is not None and int(declared_pages) != expected_pages:
                    errors.append(f"catalog_pages_mismatch: {bid}")
                if expected_pages != len(actual_pages):
                    errors.append(f"qa_expected_pages_book_mismatch: {bid}")
                if actual_pages != list(range(1, expected_pages + 1)):
                    errors.append(f"pages_missing_or_extra: {bid}")
                if int(info.get("pages_seen") or 0) != len(set(actual_pages)):
                    errors.append(f"qa_pages_seen_book_mismatch: {bid}")
                if info.get("missing_pages"):
                    errors.append(f"qa_missing_pages_book: {bid}")
                if info.get("duplicate_pages"):
                    errors.append(f"qa_duplicate_pages_book: {bid}")
    broken = qa_doc.get("broken_links")
    if not isinstance(broken, dict) or int(broken.get("count", -1)) != 0:
        errors.append("qa_broken_links")
    elif broken.get("items"):
        errors.append("qa_broken_links_items")
    review = qa_doc.get("review_pages")
    if not isinstance(review, dict) or int(review.get("count", -1)) != 0:
        errors.append("qa_review_pages")
    elif review.get("items"):
        errors.append("qa_review_pages_items")
    # pending work / unreported truncation
    for key in ("pending", "pending_jobs"):
        val = qa_doc.get(key)
        if isinstance(val, dict) and int(val.get("count", 0) or 0) > 0:
            errors.append("qa_pending_work")
        elif isinstance(val, (int, float)) and int(val) > 0:
            errors.append("qa_pending_work")
        elif isinstance(val, list) and val:
            errors.append("qa_pending_work")
    trunc = qa_doc.get("truncated")
    if (isinstance(trunc, dict) and int(trunc.get("count", 0) or 0) > 0) or             (isinstance(trunc, (int, float)) and int(trunc) > 0) or trunc is True:
        errors.append("unreported_truncation")
    if qa_doc.get("synthetic") is True or manifest.get("synthetic") is True:
        errors.append("test_fixture_not_for_real_use")

    # every book must have at least one searchable child unit for retrieval
    searchable_books = {r.get("book_id") for r in unit_rows if r.get("kind") != "section"}
    for book_id in manifest_books:
        if book_id not in searchable_books:
            errors.append(f"book_without_searchable_evidence: {book_id}")

    # SQLite integrity and counts
    try:
        db = sqlite3.connect(f"file:{target / 'context.sqlite3'}?mode=ro", uri=True)
        try:
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                errors.append(f"sqlite integrity: {integrity}")
            db_units = db.execute("SELECT COUNT(*) FROM units").fetchone()[0]
            if db_units != len(unit_rows):
                errors.append(f"sqlite unit count {db_units} != {len(unit_rows)}")
            db_children = db.execute(
                "SELECT COUNT(*) FROM units WHERE searchable=1").fetchone()[0]
            if db_children != len(children):
                errors.append(f"sqlite children count {db_children} != {len(children)}")
            orphan = db.execute(
                "SELECT COUNT(*) FROM units WHERE parent_id IS NOT NULL AND parent_id NOT IN"
                " (SELECT unit_id FROM units)").fetchone()[0]
            if orphan:
                errors.append(f"sqlite broken parents: {orphan}")
            db_pages = db.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
            if db_pages != len(page_rows):
                errors.append(f"sqlite pages count {db_pages} != {len(page_rows)}")
            db_figs = db.execute("SELECT COUNT(*) FROM figures").fetchone()[0]
            if db_figs != len(figure_rows):
                errors.append(f"sqlite figures count {db_figs} != {len(figure_rows)}")
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"sqlite unreadable: {exc}")

    # Chroma collections: existing only, count must match manifest
    collections = manifest.get("collections") or {}
    try:
        import chromadb
        client = chromadb.PersistentClient(path=str(target / "chroma"))
        existing = {c.name for c in client.list_collections()}
        for subject_id, info in collections.items():
            name = info.get("name") if isinstance(info, dict) else info
            if name not in existing:
                errors.append(f"missing chroma collection: {name}")
                continue
            count = client.get_collection(name).count()
            expected = info.get("count") if isinstance(info, dict) else None
            if expected is not None and count != expected:
                errors.append(f"chroma count {name}: {count} != {expected}")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"chroma unreadable: {exc}")

    # Fresh-process retrieval witness per book (outside this process).
    if check_retrieval:
        try:
            probe = subprocess.run(
                [sys.executable, "-m", "ai.primary.verify_probe", str(target)],
                cwd=str(Path(__file__).resolve().parents[2]),
                capture_output=True, text=True, timeout=60)
            if probe.returncode != 0:
                detail = (probe.stdout or probe.stderr or "").strip()[-300:]
                errors.append(f"fresh_retrieval_probe_failed: {detail}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"fresh_retrieval_probe_error: {type(exc).__name__}")

    result["ok"] = not errors
    return result

def seal_build(staging_target: Path, releases_root: Path) -> str:
    """Verify, write seal.json and atomically move the build into releases/."""
    staging_target = Path(staging_target)
    releases_root = Path(releases_root)
    if ".." in releases_root.parts:
        raise ValueError(f"unsafe releases root: {releases_root}")
    verification = verify_build(staging_target)
    if not verification["ok"]:
        raise ValueError("cannot seal invalid build: " + "; ".join(verification["errors"]))
    release_id = verification["build_id"]
    if not release_id or not _SAFE_ID.match(str(release_id)):
        raise ValueError(f"invalid release id: {release_id!r}")
    releases_root.mkdir(parents=True, exist_ok=True)
    dest = releases_root / release_id
    if dest.exists():
        raise FileExistsError(f"release already exists: {release_id}")
    manifest_path = staging_target / "release.json"
    seal = {
        "release_id": release_id,
        "sealed": True,
        "sealed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "manifest_sha256": _sha256_file(manifest_path),
        "counts": verification.get("counts", {}),
    }
    seal_path = staging_target / "seal.json"
    tmp = seal_path.with_name(seal_path.name + ".tmp")
    tmp.write_text(json.dumps(seal, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, seal_path)
    os.replace(staging_target, dest)
    return release_id
