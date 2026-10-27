#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A held-back draft is completed only when the re-read adds up."""
from backend.scripts import complete_final_exam_drafts as cd


def _entry(rows, extra=()):
    return {"rows": rows, "extra_qids": [{"qid": q, "reason": "x"} for q in extra]}


ROWS = [{"qid": "a", "label": "1", "max_score": 12, "body_md": "س", "official_answer_md": "ج", "figures": []},
        {"qid": None, "label": "2", "max_score": 8, "body_md": "س", "official_answer_md": "ج", "figures": []}]


def test_a_complete_reread_passes():
    assert cd.check(20, "draft", {"a"}, _entry(ROWS), "", "x") == []


def test_refused_when_scores_answers_or_questions_dont_add_up():
    assert any("add up" in e for e in cd.check(19, "draft", {"a"}, _entry(ROWS), "", "x"))
    no_ans = [dict(ROWS[0], official_answer_md=" "), ROWS[1]]
    assert any("no official answer" in e for e in cd.check(20, "draft", {"a"}, _entry(no_ans), "", "x"))
    assert any("not accounted" in e for e in cd.check(20, "draft", {"a", "b"}, _entry(ROWS), "", "x"))
    assert cd.check(20, "draft", {"a", "b"}, _entry(ROWS, extra=["b"]), "", "x") == []


def test_only_drafts_and_new_figures_must_exist(tmp_path):
    assert any("not draft" in e for e in cd.check(20, "published", {"a"}, _entry(ROWS), "", "x"))
    with_fig = [ROWS[0], dict(ROWS[1], figures=["q2-1.png"])]
    assert any("figure missing" in e for e in cd.check(20, "draft", {"a"}, _entry(with_fig), str(tmp_path), "x"))
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "q2-1.png").write_bytes(b"png")
    assert cd.check(20, "draft", {"a"}, _entry(with_fig), str(tmp_path), "x") == []


def test_apply_rewrites_inserts_orders_and_publishes(tmp_path, monkeypatch):
    import json
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import backend.app.database as database
    import backend.app.models.auth  # noqa: F401
    from backend.app.database import Base
    from backend.app.models.final_exam import FinalExam, FinalExamQuestion
    import backend.app.services.final_exam_service as svc

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(database, "SessionLocal", Session)
    monkeypatch.setattr(database, "init_db", lambda: None)
    monkeypatch.setattr(svc, "figures_dir", lambda: str(tmp_path / "out"))
    s = Session()
    exam = FinalExam(subject="math_statistics", title_fa="آمار", tracks=["ensani"], grade=11,
                     session_label="خرداد ۱۴۰۳", year=1403, status="draft", total_score=20,
                     duration_minutes=90)
    exam.questions = [FinalExamQuestion(position=1, label="9", body_md="قدیمی", max_score=12,
                                        official_answer_md=""),
                      FinalExamQuestion(position=2, label="x", body_md="اضافه", max_score=0,
                                        official_answer_md="")]
    s.add(exam)
    s.commit()
    old, junk = [q.id for q in exam.questions]
    (tmp_path / "figs" / exam.id[:8]).mkdir(parents=True)
    (tmp_path / "figs" / exam.id[:8] / "q1-1.png").write_bytes(b"png")
    rows = {exam.id: {"rows": [
        {"qid": None, "label": "1", "max_score": 8, "body_md": "نو", "official_answer_md": "ج۱", "figures": ["q1-1.png"]},
        {"qid": old, "label": "2", "max_score": 12, "body_md": "درست", "official_answer_md": "ج۲", "figures": []}],
        "extra_qids": [{"qid": junk, "reason": "duplicate"}]}}
    f = tmp_path / "rows.json"
    f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    assert cd.main([str(f), "--figures-src", str(tmp_path / "figs"), "--apply", "--publish"]) == 0
    s2 = Session()
    e = s2.get(FinalExam, exam.id)
    assert e.status == "published"
    live = [q for q in sorted(e.questions, key=lambda q: q.position) if q.hidden_at is None]
    assert [(q.label, q.body_md) for q in live] == [("1", "نو"), ("2", "درست")]
    assert s2.get(FinalExamQuestion, junk) is None
    assert (tmp_path / "out" / exam.id / "q1-1.png").exists()


def test_figures_held_as_json_text_stay_file_names():
    assert cd.figure_list('["q3-1.png", "q3-2.png"]') == ["q3-1.png", "q3-2.png"]
    assert cd.figure_list("[]") == [] and cd.figure_list(None) == []
    assert cd.figure_list(["q1-1.png"]) == ["q1-1.png"]
