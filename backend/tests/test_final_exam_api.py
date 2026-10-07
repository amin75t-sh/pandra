#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HTTP-level checks for /api/final-exams: flag gating, the full exam flow,
the 402 envelope the upgrade sheet listens for, and figure serving."""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
from backend.app.database import Base, get_db
from backend.app.main import app
import backend.app.models.auth  # noqa: F401
from backend.app.models.billing import Plan
from backend.app.models.final_exam import FinalExam, FinalExamQuestion

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_Session = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
client = TestClient(app)


def _override_db():
    db = _Session()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def _reset(monkeypatch, tmp_path):
    app.dependency_overrides[get_db] = _override_db
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    db = _Session()
    db.add(Plan(id="free", key="free", title_fa="رایگان", is_free=True, limits={}))
    db.commit()
    db.close()
    monkeypatch.setattr(settings, "FINAL_EXAM_ENABLED", True)
    monkeypatch.setattr(settings, "FINAL_EXAM_FIGURES_DIR", str(tmp_path))
    yield
    app.dependency_overrides.pop(get_db, None)


def _login(phone="09123456789") -> dict:
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp", json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _exam(is_free=True, figures=()):
    db = _Session()
    exam = FinalExam(subject="chemistry", title_fa="شیمی ۳", tracks=["riazi", "tajrobi"],
                     session_label="خرداد ۱۴۰۳", year=1403, status="published",
                     is_free=is_free)
    exam.questions.append(FinalExamQuestion(
        position=1, label="1", body_md="$\\mathrm{pH}$ را حساب کنید.", max_score=1.0,
        official_answer_md="پاسخ", explanation_md="توضیح", chapter=1,
        figures=list(figures), review_status="approved"))
    db.add(exam)
    db.commit()
    exam_id, qid = exam.id, exam.questions[0].id
    db.close()
    return exam_id, qid


def test_disabled_flag_hides_every_route(monkeypatch):
    monkeypatch.setattr(settings, "FINAL_EXAM_ENABLED", False)
    r = client.get("/api/final-exams/catalog", headers=_login())
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "FINAL_EXAM_DISABLED"


def test_requires_auth():
    assert client.get("/api/final-exams/catalog").status_code == 401


def test_full_exam_flow():
    h = _login()
    exam_id, qid = _exam()
    cat = client.get("/api/final-exams/catalog?track=riazi", headers=h).json()
    assert cat["subjects"][0]["exams"][0]["id"] == exam_id

    a = client.post(f"/api/final-exams/{exam_id}/attempts", headers=h).json()
    assert a["mode"] == "exam" and a["questions"][0]["answer"] is None
    early = client.post(f"/api/final-exams/attempts/{a['id']}/questions/{qid}/reveal", headers=h)
    assert early.status_code == 409

    client.post(f"/api/final-exams/attempts/{a['id']}/finish", headers=h)
    ans = client.post(f"/api/final-exams/attempts/{a['id']}/questions/{qid}/reveal", headers=h)
    assert ans.status_code == 200 and ans.json()["officialAnswerMd"] == "پاسخ"

    bad = client.put(f"/api/final-exams/attempts/{a['id']}/scores",
                     json={"scores": {qid: 0.3}}, headers=h)
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_SCORE"
    done = client.put(f"/api/final-exams/attempts/{a['id']}/scores",
                      json={"scores": {qid: 0.75}}, headers=h).json()
    assert done["totalScore"] == 0.75 and done["gradedAt"] is not None


def test_paid_exam_returns_the_402_envelope():
    from backend.app.models.auth import User
    from backend.app.services.final_exam_service import FinalExamService
    h = _login()
    picked, _ = _exam(is_free=False)
    exam_id, _ = _exam(is_free=False)
    db = _Session()
    FinalExamService(db).pick_free(db.query(User).one().id, picked)   # the free pick is spent
    db.close()
    r = client.post(f"/api/final-exams/{exam_id}/attempts", headers=h)
    assert r.status_code == 402
    assert r.json()["error"]["code"] == "PLAN_REQUIRED"
    assert r.json()["error"]["details"]["feature"] == "final_exam.open"


def test_chapter_attempt_validates_its_body():
    r = client.post("/api/final-exams/chapter-attempts",
                    json={"subject": "chemistry", "chapter": 0}, headers=_login())
    # The app-wide RequestValidationError handler maps body errors to 400.
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "BAD_REQUEST"


def test_free_pick_flow_over_http():
    h = _login()
    exam_id, _ = _exam(is_free=False)
    r = client.post(f"/api/final-exams/{exam_id}/attempts", headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "FREE_PICK_AVAILABLE"
    assert r.json()["error"]["details"]["examId"] == exam_id
    r = client.post(f"/api/final-exams/{exam_id}/free-pick", headers=h)
    assert r.status_code == 200 and r.json() == {"subject": "chemistry", "examId": exam_id}
    cat = client.get("/api/final-exams/catalog", headers=h).json()["subjects"][0]
    assert cat["freePickExamId"] == exam_id and cat["canPickFree"] is False
    assert cat["exams"][0]["isFreePick"] is True and cat["exams"][0]["locked"] is False
    assert cat["chaptersLocked"] is True
    assert client.post(f"/api/final-exams/{exam_id}/attempts", headers=h).status_code == 200


def test_figure_is_served_as_png_and_traversal_is_404(tmp_path):
    exam_id, _ = _exam(figures=["q1-1.png"])
    os.makedirs(tmp_path / exam_id)
    (tmp_path / exam_id / "q1-1.png").write_bytes(b"\x89PNG fake")
    h = _login()
    r = client.get(f"/api/final-exams/figures/{exam_id}/q1-1.png", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get(f"/api/final-exams/figures/{exam_id}/..%2Fx.png", headers=h).status_code == 404


def test_report_endpoint():
    h = _login()
    exam_id, qid = _exam()
    a = client.post(f"/api/final-exams/{exam_id}/attempts", headers=h).json()
    r = client.post(f"/api/final-exams/attempts/{a['id']}/questions/{qid}/report",
                    json={"reason": "answer", "note": "پاسخ با کتاب نمی‌خواند"}, headers=h)
    assert r.status_code == 200 and r.json() == {"reported": True, "alreadyReported": False}
    bad = client.post(f"/api/final-exams/attempts/{a['id']}/questions/{qid}/report",
                      json={"reason": "spam"}, headers=h)
    assert bad.status_code == 400
