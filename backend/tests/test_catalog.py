#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only book catalog: auth required, chapters only for books that have
verified structure (no invented chapters — see ai/config/books.py)."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.database import Base, get_db
import backend.app.models.auth  # noqa: F401

_engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
_TestSession = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


def _override_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_db
client = TestClient(app)


def _auth():
    phone = "09190000001"
    code = client.post("/api/auth/request-otp", json={"phone": phone}).json()["dev_code"]
    token = client.post("/api/auth/verify-otp",
                        json={"phone": phone, "code": code}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _reset_db():
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)


def test_requires_auth():
    _reset_db()
    assert client.get("/api/catalog/books").status_code == 401


def test_lists_books_with_chapters():
    _reset_db()
    headers = _auth()
    r = client.get("/api/catalog/books", headers=headers)
    assert r.status_code == 200, r.text
    books = r.json()["books"]
    assert books, "expected at least one configured book"
    math12 = next(b for b in books if b["book_id"] == "riazi_12")
    assert math12["subject"] == "ریاضی"
    assert {"chapter_id": "4", "title": "مشتق"} in [
        {"chapter_id": c["chapter_id"], "title": c["title"]} for c in math12["chapters"]]
