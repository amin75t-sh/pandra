#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only book catalog: auth required, and only books the wizard can
actually complete — a book with no verified chapter structure is a dead end
(no invented chapters — see ai/config/books.py)."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from ai.config.books import get_books_meta
from backend.app.api.routes.catalog import list_catalog_books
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


# The listing itself is a pure function of ai/config/books.py — call it
# directly so these assertions need no auth token and no database.
def test_omits_books_without_chapters():
    """A book with no chapters strands the wizard: the chapter select stays
    empty and there is no way to submit, so it must not be offered at all."""
    listed = list_catalog_books().books
    assert listed, "expected at least one usable book"
    assert all(b.chapters for b in listed)
    # Data-driven rather than pinned to a book id: chapters get extracted over
    # time (ai/cli/extract_chapters.py), so naming one here would fail the day
    # that book gains a chapter list.
    listed_ids = {b.book_id for b in listed}
    for meta in get_books_meta():
        if not meta.get("chapters"):
            assert meta["book_id"] not in listed_ids, (
                f"{meta['book_id']} has no chapters but is offered in the wizard")


def test_books_sharing_a_title_carry_a_distinguishing_publisher():
    """فارسی ۲ exists twice — the official textbook and the گاج کمک‌درسی guide.
    The publisher is what lets the UI tell the two rows apart."""
    farsi2 = [b for b in list_catalog_books().books
              if (b.book, b.grade) == ("فارسی ۲", "11")]
    assert len(farsi2) > 1, "expected the duplicate-title case to still exist"
    assert len({b.publisher for b in farsi2}) == len(farsi2)
