import json
import os

import pytest

import backend.app.services.tutor_rag_service as trs


def test_caption_falls_back_to_page_and_book(monkeypatch):
    assert trs._figure_caption("geometry_10/p79.png", "") == \
        "برشی از صفحهٔ ۷۹ — هندسه ۱، دهم"


def test_caption_prepends_description():
    assert trs._figure_caption("geometry_10/p79.png", "دو متوازی‌الاضلاع") == \
        "دو متوازی‌الاضلاع (صفحهٔ ۷۹ — هندسه ۱، دهم)"


def test_entries_dedupe_by_path_and_build_urls(monkeypatch):
    monkeypatch.setattr(trs, "_figure_manifest", lambda: {
        "c1": {"path": "geometry_10/p79.png"},
        "c2": {"path": "geometry_10/p79.png"},
        "c3": {"path": "biology_10/p33.png"},
    })
    monkeypatch.setattr(trs, "_figure_descriptions", lambda: {})
    entries = trs._figure_entries([{"chunk_id": "c1"}, {"chunk_id": "c2"}, {"chunk_id": "c3"}])
    assert [e["path"] for e in entries] == ["geometry_10/p79.png", "biology_10/p33.png"]
    assert entries[0]["source_index"] == 1 and entries[1]["source_index"] == 3
    assert entries[0]["url"].endswith("/media/figures/geometry_10/p79.png")


def test_descriptions_cache_tolerates_missing_and_reloads(monkeypatch, tmp_path):
    p = tmp_path / "descriptions.json"
    monkeypatch.setattr(trs, "_DESCRIPTIONS_PATH", str(p))
    monkeypatch.setattr(trs, "_descriptions_cache", None)
    monkeypatch.setattr(trs, "_descriptions_mtime", None)
    assert trs._figure_descriptions() == {}
    p.write_text("{bad json", encoding="utf-8")
    assert trs._figure_descriptions() == {}
    p.write_text(json.dumps({"geometry_10/p79.png": {"description": "شکل"}}), encoding="utf-8")
    os.utime(p, (1, 1))
    assert trs._figure_descriptions()["geometry_10/p79.png"]["description"] == "شکل"
    p.write_text(json.dumps({"geometry_10/p79.png": {"description": "تازه"}}), encoding="utf-8")
    os.utime(p, (2, 2))
    assert trs._figure_descriptions()["geometry_10/p79.png"]["description"] == "تازه"
