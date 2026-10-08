# backend/tests/test_final_exam_transfer.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Export/import of reviewed final exams between two databases."""
import io
import json
import os
import tarfile
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import backend.app.models.auth  # noqa: F401
from backend.app.config import settings
from backend.app.database import Base
from backend.app.models.final_exam import FinalExam, FinalExamAttempt, FinalExamQuestion
from backend.scripts import final_exam_transfer as tr


def _session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


@pytest.fixture
def src():
    return _session()


@pytest.fixture
def dst():
    return _session()


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    s, d = tmp_path / "src_figs", tmp_path / "dst_figs"
    s.mkdir()
    d.mkdir()
    monkeypatch.setattr(settings, "FINAL_EXAM_FIGURES_DIR", str(s))
    return s, d


def _use(monkeypatch, path):
    monkeypatch.setattr(settings, "FINAL_EXAM_FIGURES_DIR", str(path))


def _exam(db, *, subject="chemistry", session="خرداد ۱۴۰۳", status="published", n=2,
          tracks=("riazi", "tajrobi")):
    exam = FinalExam(subject=subject, title_fa="شیمی ۳", tracks=list(tracks), session_label=session,
                     year=1403, status=status, source_questions_pdf="q.pdf", review_sample=["x"])
    for i in range(n):
        exam.questions.append(FinalExamQuestion(
            position=i + 1, label=str(i + 1), body_md=f"سؤال {i}", max_score=10.0,
            official_answer_md="پاسخ", explanation_md="شرح", review_status="approved",
            textbook_refs=[{"book": "شیمی ۳", "chapter": 1}], chapter=1))
    db.add(exam)
    db.commit()
    return exam


def _seed(db, figs_dir):
    pub = _exam(db)
    pub.questions[0].figures = ["q1-1.png"]
    pub.questions[1].hidden_at = datetime(2026, 1, 2, 3, 4, 5)
    db.commit()
    (figs_dir / pub.id).mkdir()
    (figs_dir / pub.id / "q1-1.png").write_bytes(b"\x89PNG-bytes")
    draft = _exam(db, subject="physics", status="draft")
    return pub, draft


def _dump(exam):
    cols = {c.name for c in FinalExam.__table__.columns} - {"created_at", "updated_at"}
    top = {c: getattr(exam, c) for c in cols}
    qs = [{c.name: (getattr(q, c.name).isoformat() if c.name == "hidden_at" and q.hidden_at
                    else getattr(q, c.name)) for c in FinalExamQuestion.__table__.columns}
          for q in exam.questions]
    return top, qs


def test_round_trip(src, dst, dirs, tmp_path, monkeypatch):
    s_dir, d_dir = dirs
    pub, draft = _seed(src, s_dir)
    out = tmp_path / "b.tar.gz"
    summary = tr.export_bundle(src, str(out))
    assert summary["exams"] == 1 and summary["questions"] == 2 and summary["figures"] == 1
    expected = _dump(pub)
    _use(monkeypatch, d_dir)
    res = tr.import_bundle(dst, str(out))
    assert res["inserted"] == [pub.id]
    got = dst.query(FinalExam).all()
    assert [e.id for e in got] == [pub.id]
    assert _dump(got[0]) == expected
    hidden = [q for q in got[0].questions if q.hidden_at]
    assert hidden[0].hidden_at == datetime(2026, 1, 2, 3, 4, 5)
    assert (d_dir / pub.id / "q1-1.png").read_bytes() == b"\x89PNG-bytes"
    assert dst.get(FinalExam, draft.id) is None


def test_include_drafts_and_archived_never(src, dst, dirs, tmp_path):
    pub, draft = _seed(src, dirs[0])
    _exam(src, subject="biology", status="archived")
    out = tmp_path / "b.tar.gz"
    summary = tr.export_bundle(src, str(out), include_drafts=True)
    assert summary["exams"] == 2
    with tarfile.open(out) as t:
        ids = {e["id"] for e in json.load(t.extractfile("bundle.json"))["exams"]}
    assert ids == {pub.id, draft.id}


def test_export_exam_id_must_exist_and_be_eligible(src, dirs, tmp_path):
    pub, draft = _seed(src, dirs[0])
    for bad in (["nope"], [draft.id]):
        with pytest.raises(tr.TransferRefused):
            tr.export_bundle(src, str(tmp_path / "b.tar.gz"), exam_ids=bad)
    assert tr.export_bundle(src, str(tmp_path / "b.tar.gz"), exam_ids=[pub.id])["exams"] == 1


def test_export_missing_figure_warns_and_continues(src, dirs, tmp_path):
    pub, _ = _seed(src, dirs[0])
    os.remove(dirs[0] / pub.id / "q1-1.png")
    summary = tr.export_bundle(src, str(tmp_path / "b.tar.gz"))
    assert summary["figures"] == 0 and len(summary["warnings"]) == 1


def test_reimport_skips_already_present(src, dst, dirs, tmp_path, monkeypatch):
    pub, _ = _seed(src, dirs[0])
    out = tmp_path / "b.tar.gz"
    tr.export_bundle(src, str(out))
    _use(monkeypatch, dirs[1])
    tr.import_bundle(dst, str(out))
    res = tr.import_bundle(dst, str(out))
    assert res["inserted"] == []
    assert res["skipped"] == [{"id": pub.id, "reason": "already present"}]
    assert dst.query(FinalExam).count() == 1
    assert dst.query(FinalExamQuestion).count() == 2


def test_natural_key_clash_skips(src, dst, dirs, tmp_path, monkeypatch):
    pub, _ = _seed(src, dirs[0])
    out = tmp_path / "b.tar.gz"
    tr.export_bundle(src, str(out))
    other = _exam(dst)                       # same key, different id
    _use(monkeypatch, dirs[1])
    res = tr.import_bundle(dst, str(out))
    assert res["inserted"] == []
    assert res["skipped"][0]["reason"] == f"a different copy of this paper exists (id {other.id})"
    assert dst.query(FinalExam).count() == 1
    assert not (dirs[1] / pub.id).exists()


def test_archived_clash_does_not_block(src, dst, dirs, tmp_path, monkeypatch):
    pub, _ = _seed(src, dirs[0])
    out = tmp_path / "b.tar.gz"
    tr.export_bundle(src, str(out))
    _exam(dst, status="archived")
    _use(monkeypatch, dirs[1])
    assert tr.import_bundle(dst, str(out))["inserted"] == [pub.id]


def test_status_override(src, dst, dirs, tmp_path, monkeypatch):
    _seed(src, dirs[0])
    out = tmp_path / "b.tar.gz"
    tr.export_bundle(src, str(out))
    _use(monkeypatch, dirs[1])
    tr.import_bundle(dst, str(out), status_override="draft")
    assert dst.query(FinalExam).one().status == "draft"


def test_dry_run_writes_nothing(src, dst, dirs, tmp_path, monkeypatch):
    pub, _ = _seed(src, dirs[0])
    out = tmp_path / "b.tar.gz"
    tr.export_bundle(src, str(out))
    _use(monkeypatch, dirs[1])
    res = tr.import_bundle(dst, str(out), dry_run=True)
    assert res["inserted"] == [pub.id] and res["dry_run"] is True
    assert dst.query(FinalExam).count() == 0
    assert dst.query(FinalExamQuestion).count() == 0
    assert os.listdir(dirs[1]) == []


def _tar(path, members, bundle=None):
    with tarfile.open(path, "w:gz") as t:
        if bundle is not None:
            data = json.dumps(bundle).encode()
            info = tarfile.TarInfo("bundle.json")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        for name in members:
            info = tarfile.TarInfo(name)
            info.size = 3
            t.addfile(info, io.BytesIO(b"bad"))


@pytest.mark.parametrize("name", [
    "figures/../../evil.png", "/etc/evil.png", "../evil.png", "figures/x/y.png",
    "other.txt", "figures/" + "a" * 36 + "/../b.png"])
def test_malicious_archive_refused(dst, dirs, tmp_path, monkeypatch, name):
    _use(monkeypatch, dirs[1])
    bundle = {"format": "final-exam-bundle", "version": 1, "exams": []}
    out = tmp_path / "evil.tar.gz"
    _tar(out, [name], bundle)
    with pytest.raises(tr.TransferRefused):
        tr.import_bundle(dst, str(out))
    assert dst.query(FinalExam).count() == 0
    assert os.listdir(dirs[1]) == []
    assert not (tmp_path / "evil.png").exists()


def test_symlink_member_refused(dst, dirs, tmp_path):
    out = tmp_path / "l.tar.gz"
    with tarfile.open(out, "w:gz") as t:
        data = json.dumps({"format": "final-exam-bundle", "version": 1, "exams": []}).encode()
        info = tarfile.TarInfo("bundle.json")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo("figures/" + "a" * 36 + "/x.png")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        t.addfile(link)
    with pytest.raises(tr.TransferRefused):
        tr.import_bundle(dst, str(out))


def test_wrong_format_or_version_refused(dst, dirs, tmp_path):
    for bundle in ({"format": "x", "version": 1, "exams": []},
                   {"format": "final-exam-bundle", "version": 2, "exams": []}):
        out = tmp_path / "w.tar.gz"
        _tar(out, [], bundle)
        with pytest.raises(tr.TransferRefused):
            tr.import_bundle(dst, str(out))


def test_failed_batch_rolls_back(src, dst, dirs, tmp_path, monkeypatch):
    _exam(src)
    _exam(src, subject="physics")
    out = tmp_path / "b.tar.gz"
    tr.export_bundle(src, str(out))
    with tarfile.open(out) as t:
        bundle = json.load(t.extractfile("bundle.json"))
    bundle["exams"].sort(key=lambda e: e["subject"])
    bundle["exams"][1]["questions"][0]["max_score"] = None     # violates NOT NULL
    bad = tmp_path / "bad.tar.gz"
    _tar(bad, [], bundle)
    _use(monkeypatch, dirs[1])
    with pytest.raises(Exception):
        tr.import_bundle(dst, str(bad))
    dst.rollback()
    assert dst.query(FinalExam).count() == 0
    assert dst.query(FinalExamQuestion).count() == 0
    assert os.listdir(dirs[1]) == []


def test_other_tables_untouched(src, dst, dirs, tmp_path, monkeypatch):
    from backend.app.models.auth import User
    _seed(src, dirs[0])
    out = tmp_path / "b.tar.gz"
    tr.export_bundle(src, str(out))
    existing = _exam(dst, subject="biology")
    user = User(id="u" * 36, phone="09120000000")
    dst.add(user)
    dst.add(FinalExamAttempt(id="a" * 36, user_id=user.id, mode="exam", exam_id=existing.id,
                             question_ids=["q"], total_score=3.5))
    dst.commit()
    _use(monkeypatch, dirs[1])
    tr.import_bundle(dst, str(out))
    att = dst.get(FinalExamAttempt, "a" * 36)
    assert (att.exam_id, att.total_score, att.question_ids) == (existing.id, 3.5, ["q"])
    assert dst.query(FinalExamAttempt).count() == 1 and dst.query(User).count() == 1


def test_existing_figure_with_different_bytes_is_kept(src, dst, dirs, tmp_path, monkeypatch):
    pub, _ = _seed(src, dirs[0])
    out = tmp_path / "b.tar.gz"
    tr.export_bundle(src, str(out))
    (dirs[1] / pub.id).mkdir()
    (dirs[1] / pub.id / "q1-1.png").write_bytes(b"different")
    _use(monkeypatch, dirs[1])
    res = tr.import_bundle(dst, str(out))
    assert (dirs[1] / pub.id / "q1-1.png").read_bytes() == b"different"
    assert any("q1-1.png" in w for w in res["warnings"])


def test_cli_requires_arguments():
    with pytest.raises(SystemExit):
        tr.main(["export"])
    with pytest.raises(SystemExit):
        tr.main(["import"])
