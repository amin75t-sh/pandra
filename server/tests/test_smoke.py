"""Smoke tests covering the auth contract and a couple of app endpoints.

Uses Flask's test client against a per-test SQLite file (isolated via
``configure_engine``), so no external services are needed. Run:
``cd <repo-root> && python -m pytest server/tests``.
"""
from __future__ import annotations

import os
import sys

import pytest
from sqlalchemy import create_engine

# Ensure the repo root is importable when running from anywhere.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))


@pytest.fixture()
def client(tmp_path):
    import server.db as db
    import server.app as appmod

    # Rebind engine + session to a fresh temp DB, create tables.
    db_path = tmp_path / "test.db"
    db.configure_engine(create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False}, future=True))
    db.init_db()
    return appmod.app.test_client()


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.get_json() == {"status": "ok"}


def test_auth_contract(client):
    phone = "09123456789"
    # request-otp returns dev_code
    r = client.post("/api/auth/request-otp", json={"phone": phone})
    assert r.status_code == 200
    body = r.get_json()
    assert body["sent"] is True
    assert body["dev_code"]  # dev mode echoes the code

    # verify-otp issues a token + flags new user
    r = client.post("/api/auth/verify-otp", json={"phone": phone, "code": body["dev_code"]})
    assert r.status_code == 200
    auth = r.get_json()
    assert auth["is_new_user"] is True
    token = auth["token"]
    assert auth["user"]["phone"] == "+989123456789"

    # /me works with the bearer token
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.get_json()["id"] == auth["user"]["id"]

    # wrong token → 401 with the structured envelope
    r = client.get("/api/auth/me", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401
    assert r.get_json()["error"]["code"] == "INVALID_TOKEN"


def test_invalid_phone(client):
    r = client.post("/api/auth/request-otp", json={"phone": "123"})
    assert r.status_code == 400
    assert r.get_json()["error"]["code"] == "BAD_REQUEST"


def _authed(client) -> str:
    r = client.post("/api/auth/request-otp", json={"phone": "09120000000"})
    code = r.get_json()["dev_code"]
    r = client.post("/api/auth/verify-otp", json={"phone": "09120000000", "code": code})
    return r.get_json()["token"]


def test_app_endpoints_require_auth(client):
    assert client.get("/api/app/home").status_code == 401


def test_home_and_profile(client):
    token = _authed(client)
    h = {"Authorization": f"Bearer {token}"}
    r = client.get("/api/app/home", headers=h)
    assert r.status_code == 200
    home = r.get_json()
    assert "dayGoal" in home and "greeting" in home

    r = client.get("/api/app/profile", headers=h)
    assert r.status_code == 200
    prof = r.get_json()
    assert prof["level"] >= 1
    assert isinstance(prof["stats"], list) and len(prof["stats"]) == 3


def test_roadmap_generation(client):
    token = _authed(client)
    h = {"Authorization": f"Bearer {token}"}
    r = client.post("/api/app/roadmaps", json={"goal": "شیمی استوکیومتری"}, headers=h)
    assert r.status_code == 200
    detail = r.get_json()
    assert detail["title"]
    assert len(detail["steps"]) >= 4
    rid = detail["id"]

    # list reflects it
    r = client.get("/api/app/roadmaps", headers=h)
    assert r.status_code == 200
    assert any(rm["id"] == rid for rm in r.get_json()["roadmaps"])
