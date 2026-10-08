#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Move reviewed final exams (exams, questions, figure images) between databases
without re-running the AI ingest. Touches ONLY final_exams, final_exam_questions
and the figures folder; never users, plans, attempts, free picks or reports.

    python -m backend.scripts.final_exam_transfer export --out final_exams.tar.gz \
      [--include-drafts] [--exam-id ID ...]
    python -m backend.scripts.final_exam_transfer import --bundle final_exams.tar.gz \
      [--dry-run] [--status-override {published,draft}]

Safe production procedure (local SQLite -> server):
  1. Deploy the new code (the tables) to the server FIRST; import needs them.
  2. Locally, from the REPO ROOT:
         python -m backend.scripts.final_exam_transfer export --out final_exams.tar.gz
  3. Copy the archive to the server:  scp final_exams.tar.gz user@server:~/final_exams.tar.gz
  4. On the server, BACK UP the database first with SQLite's online backup (a plain
     `cp` of a live database can be torn):
         docker compose exec backend python -c "import sqlite3,datetime; s=sqlite3.connect('/app/output/roadmaps.db'); d=sqlite3.connect('/app/output/roadmaps.db.bak-'+datetime.date.today().isoformat()); s.backup(d); d.close(); s.close()"
     Alternative: stop backend+worker, `cp output/roadmaps.db output/roadmaps.db.bak-$(date +%F)`,
     then start them again.
  5. docker compose cp ~/final_exams.tar.gz backend:/tmp/
     docker compose exec -u app backend python -m backend.scripts.final_exam_transfer \
       import --bundle /tmp/final_exams.tar.gz --dry-run
     (-u app: the image runs the app as user `app`, so new figure files get the right
     owner; without it they are root-owned until the next restart, when
     docker-entrypoint.sh chowns the data dirs.)
  6. Read the output, then run the same command WITHOUT --dry-run.
  7. If it reports that copying figures failed, the exams are already committed:
     re-run the same import; it backfills the missing figures and changes nothing else.

Import rules, per exam: same id already present -> skipped; a non-archived exam
with the same (subject, grade, session, tracks) but another id -> skipped (archive
it first to replace it); otherwise inserted with the SAME ids. All inserts are one
transaction; figures are copied only after the commit (atomically, never over an
existing file). Exams skipped as "already present" still get missing figures backfilled.
"""
import argparse
import io
import json
import os
import re
import sys
import tarfile
import tempfile
from datetime import datetime, timezone

from backend.app.models.final_exam import EXAM_STATUSES, FinalExam, FinalExamQuestion
from backend.app.services.final_exam_service import figures_dir

FORMAT = "final-exam-bundle"
VERSION = 1
_ID = r"[0-9a-fA-F-]{36}"
_FIG = r"[A-Za-z0-9_-]{1,64}\.png"
ID_RE = re.compile(_ID)
FIG_RE = re.compile(_FIG)
MEMBER_RE = re.compile(rf"figures/({_ID})/({_FIG})")       # always used with .fullmatch
MAX_BUNDLE_JSON = 64 * 1024 * 1024
MAX_FIGURE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 500 * 1024 * 1024
MAX_MEMBERS = 20_000

EXAM_COLS = [c.name for c in FinalExam.__table__.columns if c.name not in ("created_at", "updated_at")]
QUESTION_COLS = [c.name for c in FinalExamQuestion.__table__.columns]


class TransferRefused(Exception):
    """Bad input; the CLI exits 2 and nothing has been written."""


class DryRunFailed(Exception):
    """The dry run hit a database error (constraint clash); nothing was written."""


class FigureCopyError(Exception):
    """Rows are already committed but copying figures failed; a re-run backfills."""

    def __init__(self, committed: int, cause: Exception):
        super().__init__(f"{committed} exam(s) committed to the database; copying figures failed: "
                         f"{cause}. Re-run the same import to backfill the missing figures.")
        self.committed = committed


def _natural_key(subject, grade, session_label, tracks) -> tuple:
    return (subject, grade, session_label, tuple(sorted(tracks or [])))


# ---------------------------------------------------------------- export

def export_bundle(db, out_path, *, include_drafts=False, exam_ids=None) -> dict:
    statuses = ("published", "draft") if include_drafts else ("published",)
    exams = db.query(FinalExam).filter(FinalExam.status.in_(statuses)).order_by(
        FinalExam.subject, FinalExam.session_label, FinalExam.id).all()
    if exam_ids:
        by_id = {e.id: e for e in exams}
        bad = [i for i in exam_ids if i not in by_id]
        if bad:
            raise TransferRefused(
                f"exam id(s) not found or not eligible ({'/'.join(statuses)}): {', '.join(bad)}")
        wanted = set(exam_ids)
        exams = [e for e in exams if e.id in wanted]

    warnings, figure_files, n_questions = [], [], 0
    docs = []
    for exam in exams:
        doc = {c: getattr(exam, c) for c in EXAM_COLS}
        doc["questions"] = []
        names = []
        for q in exam.questions:
            qd = {c: getattr(q, c) for c in QUESTION_COLS}
            qd["hidden_at"] = q.hidden_at.isoformat() if q.hidden_at else None
            doc["questions"].append(qd)
            for n in q.figures or []:
                if not isinstance(n, str) or not FIG_RE.fullmatch(n):
                    raise TransferRefused(
                        f"exam {exam.id}: question {q.id} has an invalid figure name {n!r}; "
                        f"import would refuse it")
                if n not in names:
                    names.append(n)
        n_questions += len(doc["questions"])
        docs.append(doc)
        for name in names:
            path = os.path.join(figures_dir(), exam.id, name)
            if not os.path.isfile(path):
                warnings.append(f"exam {exam.id}: figure {name} is missing on disk; skipped")
                continue
            figure_files.append((f"figures/{exam.id}/{name}", path))

    bundle = {"format": FORMAT, "version": VERSION,
              "exported_at": datetime.now(timezone.utc).isoformat(), "exams": docs}
    data = json.dumps(bundle, ensure_ascii=False).encode("utf-8")
    with tarfile.open(out_path, "w:gz") as t:
        info = tarfile.TarInfo("bundle.json")
        info.size = len(data)
        info.mtime = int(datetime.now(timezone.utc).timestamp())
        t.addfile(info, io.BytesIO(data))
        for arcname, path in figure_files:
            t.add(path, arcname=arcname, recursive=False)
    return {"exams": len(docs), "questions": n_questions, "figures": len(figure_files),
            "warnings": warnings, "out": str(out_path)}


# ---------------------------------------------------------------- import

def _read_archive(bundle_path) -> tuple[dict, set]:
    """Validate every member name, then parse bundle.json. Returns (bundle, figure members)."""
    try:
        t = tarfile.open(bundle_path, "r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise TransferRefused(f"cannot open archive: {exc}")
    with t:
        figures, has_bundle, total = set(), False, 0
        members = t.getmembers()
        if len(members) > MAX_MEMBERS:
            raise TransferRefused(f"refusing archive: more than {MAX_MEMBERS} members")
        for m in members:
            total += m.size
            if total > MAX_TOTAL_BYTES:
                raise TransferRefused("refusing archive: uncompressed size is too large")
            if m.name == "bundle.json" and m.isfile():
                has_bundle = True
            elif m.isfile() and MEMBER_RE.fullmatch(m.name):
                if m.size > MAX_FIGURE_BYTES:
                    raise TransferRefused(f"refusing archive: {m.name} is larger than "
                                          f"{MAX_FIGURE_BYTES} bytes")
                figures.add(m.name)
            else:
                raise TransferRefused(f"refusing archive: unexpected member {m.name!r}")
        if not has_bundle:
            raise TransferRefused("refusing archive: bundle.json is missing")
        member = t.getmember("bundle.json")
        if member.size > MAX_BUNDLE_JSON:
            raise TransferRefused("refusing archive: bundle.json is too large")
        try:
            bundle = json.loads(t.extractfile(member).read().decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise TransferRefused(f"bundle.json is not valid JSON: {exc}")
    if not isinstance(bundle, dict) or bundle.get("format") != FORMAT:
        raise TransferRefused(f"not a {FORMAT} (format={bundle.get('format') if isinstance(bundle, dict) else None!r})")
    if bundle.get("version") != VERSION:
        raise TransferRefused(f"unsupported bundle version {bundle.get('version')!r}; expected {VERSION}")
    if not isinstance(bundle.get("exams"), list):
        raise TransferRefused("bundle.json has no exams list")
    return bundle, figures


def _check_exam_doc(doc) -> None:
    try:
        missing = [c for c in EXAM_COLS if c not in doc]
        if missing or not isinstance(doc.get("questions"), list):
            raise TransferRefused(f"exam {doc.get('id')!r}: missing fields {missing or ['questions']}")
        if not isinstance(doc["id"], str) or not ID_RE.fullmatch(doc["id"]):
            raise TransferRefused(f"exam id {doc['id']!r} is not a valid id")
        if doc["status"] not in EXAM_STATUSES:
            raise TransferRefused(f"exam {doc['id']}: invalid status {doc['status']!r}")
        for q in doc["questions"]:
            gone = [c for c in QUESTION_COLS if c not in q]
            if gone:
                raise TransferRefused(f"exam {doc['id']}: question missing fields {gone}")
            if not isinstance(q["id"], str) or not ID_RE.fullmatch(q["id"]):
                raise TransferRefused(f"question id {q['id']!r} is not a valid id")
            for name in q.get("figures") or []:
                if not isinstance(name, str) or not FIG_RE.fullmatch(name):
                    raise TransferRefused(f"exam {doc['id']}: bad figure name {name!r}")
    except (TypeError, AttributeError) as exc:
        raise TransferRefused(f"malformed exam entry: {exc}")


def _new_exam(doc, status_override) -> FinalExam:
    fields = {c: doc[c] for c in EXAM_COLS}
    if status_override:
        fields["status"] = status_override
    exam = FinalExam(**fields)
    for q in doc["questions"]:
        qf = {c: q[c] for c in QUESTION_COLS}
        qf["exam_id"] = doc["id"]
        qf["hidden_at"] = datetime.fromisoformat(q["hidden_at"]) if q["hidden_at"] else None
        exam.questions.append(FinalExamQuestion(**qf))
    return exam


def _write_atomic(dest: str, data: bytes) -> None:
    """Temp file in the same directory, then os.replace: never a partial final file."""
    folder = os.path.dirname(dest)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".tmp-", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, dest)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _copy_figures(bundle_path, wanted: list) -> tuple[int, int, list[str]]:
    """wanted: (member, exam_id, name, is_new). Never overwrites an existing file.
    Returns (copied for new exams, backfilled for present exams, warnings)."""
    copied = backfilled = 0
    warnings = []
    with tarfile.open(bundle_path, "r:gz") as t:
        for member, exam_id, name, is_new in wanted:
            dest = os.path.join(figures_dir(), exam_id, name)
            if os.path.exists(dest):
                if is_new:
                    with open(dest, "rb") as f:
                        same = f.read() == t.extractfile(member).read()
                    if not same:
                        warnings.append(f"figure {exam_id}/{name} already exists with different "
                                        f"content; kept the existing file")
                continue
            _write_atomic(dest, t.extractfile(member).read())
            if is_new:
                copied += 1
            else:
                backfilled += 1
    return copied, backfilled, warnings


def _figure_members(doc, members, exam_id):
    """(member, name) for each distinct figure of the doc; names missing from the archive
    are returned separately."""
    found, missing = [], []
    for name in dict.fromkeys(n for q in doc["questions"] for n in (q["figures"] or [])):
        member = f"figures/{exam_id}/{name}"
        (found if member in members else missing).append((member, name))
    return found, missing


def import_bundle(db, bundle_path, *, dry_run=False, status_override=None) -> dict:
    bundle, members = _read_archive(bundle_path)
    docs = bundle["exams"]
    for doc in docs:
        _check_exam_doc(doc)

    inserted, skipped, warnings, wanted, backfill = [], [], [], [], []
    seen_keys: dict = {}
    try:
        for doc in docs:
            exam_id = doc["id"]
            if db.get(FinalExam, exam_id) is not None or exam_id in inserted:
                skipped.append({"id": exam_id, "reason": "already present"})
                found, _ = _figure_members(doc, members, exam_id)
                backfill += [(m, exam_id, n, False) for m, n in found
                             if not os.path.exists(os.path.join(figures_dir(), exam_id, n))]
                continue
            key = _natural_key(doc["subject"], doc["grade"], doc["session_label"], doc["tracks"])
            twin = next((e for e in db.query(FinalExam).filter(
                FinalExam.subject == doc["subject"], FinalExam.grade == doc["grade"],
                FinalExam.session_label == doc["session_label"],
                FinalExam.status != "archived").all()
                if _natural_key(e.subject, e.grade, e.session_label, e.tracks) == key), None)
            if twin is not None:
                skipped.append({"id": exam_id,
                                "reason": f"a different copy of this paper exists (id {twin.id})"})
                continue
            if key in seen_keys and (status_override or doc["status"]) != "archived":
                skipped.append({"id": exam_id, "reason": f"a different copy of this paper exists "
                                                         f"(id {seen_keys[key]}, same bundle)"})
                continue
            db.add(_new_exam(doc, status_override))
            if (status_override or doc["status"]) != "archived":
                seen_keys[key] = exam_id
            inserted.append(exam_id)
            found, missing = _figure_members(doc, members, exam_id)
            wanted += [(m, exam_id, n, True) for m, n in found]
            warnings += [f"exam {exam_id}: figure {n} is not in the archive" for _, n in missing]
        if dry_run:
            try:
                db.flush()          # production sessions have autoflush off: surface constraint errors
            except Exception as exc:
                raise DryRunFailed(f"dry run found a database error: {exc}") from exc
            db.rollback()
        else:
            db.commit()
    except Exception:
        db.rollback()
        raise

    result = {"inserted": inserted, "skipped": skipped, "warnings": warnings,
              "figures_copied": 0, "figures_backfilled": 0,
              "figures_planned": len(wanted), "dry_run": dry_run}
    if dry_run:
        result["figures_backfilled"] = len(backfill)
        return result
    try:
        copied, backfilled, fig_warnings = _copy_figures(bundle_path, wanted + backfill)
    except Exception as exc:
        raise FigureCopyError(len(inserted), exc) from exc
    result.update(figures_copied=copied, figures_backfilled=backfilled)
    warnings += fig_warnings
    return result


# ---------------------------------------------------------------- CLI

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Export/import reviewed final exams between databases.")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="write a .tar.gz of published exams (+figures)")
    e.add_argument("--out", required=True, help="output PATH.tar.gz")
    e.add_argument("--include-drafts", action="store_true")
    e.add_argument("--exam-id", action="append", default=None, metavar="ID",
                   help="limit to this exam id (repeatable)")
    i = sub.add_parser("import", help="insert exams from a bundle; never overwrites")
    i.add_argument("--bundle", required=True, help="PATH.tar.gz made by export")
    i.add_argument("--dry-run", action="store_true", help="check and report, write nothing")
    i.add_argument("--status-override", choices=("published", "draft"))
    return p


def main(argv=None) -> int:
    a = _build_parser().parse_args(argv)

    # Heavy imports after argument checks so --help and bad args stay instant.
    from backend.app.database import SessionLocal, init_db

    label = "export" if a.cmd == "export" else "import"
    try:
        if a.cmd == "export":
            db = SessionLocal()
            try:
                r = export_bundle(db, a.out, include_drafts=a.include_drafts, exam_ids=a.exam_id)
            finally:
                db.close()
            for w in r["warnings"]:
                print(f"warning: {w}", file=sys.stderr)
            print(f"exported {r['exams']} exam(s), {r['questions']} question(s), "
                  f"{r['figures']} figure(s) → {a.out}")
            return 0

        init_db()
        db = SessionLocal()
        try:
            r = import_bundle(db, a.bundle, dry_run=a.dry_run, status_override=a.status_override)
        finally:
            db.close()
    except TransferRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except DryRunFailed as exc:
        print(f"{exc}; nothing was written", file=sys.stderr)
        return 1
    except FigureCopyError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        tail = ", nothing was written" if label == "import" else ""
        print(f"{label} failed{tail}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    verb = "would insert" if r["dry_run"] else "inserted"
    for i in r["inserted"]:
        print(f"{verb}: {i}")
    for s in r["skipped"]:
        print(f"skipped: {s['id']} — {s['reason']}")
    for w in r["warnings"]:
        print(f"warning: {w}", file=sys.stderr)
    reasons: dict = {}
    for s in r["skipped"]:
        key = "already present" if s["reason"] == "already present" else "different copy exists"
        reasons[key] = reasons.get(key, 0) + 1
    detail = ", ".join(f"{n} {k}" for k, n in reasons.items()) or "none"
    figs = r["figures_planned"] if r["dry_run"] else r["figures_copied"]
    back = r["figures_backfilled"]
    print(f"{'DRY RUN: ' if r['dry_run'] else ''}{verb} {len(r['inserted'])} exam(s), "
          f"skipped {len(r['skipped'])} ({detail}), {figs} figure(s) "
          f"{'to copy' if r['dry_run'] else 'copied'}, "
          f"{back} figure(s) {'to backfill' if r['dry_run'] else 'backfilled'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
