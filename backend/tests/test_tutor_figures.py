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


def _entries():
    return [{"source_index": 1, "path": "geometry_10/p79.png",
             "caption": "برشی از صفحهٔ ۷۹ — هندسه ۱، دهم",
             "url": "https://app.pandrabot.ir/media/figures/geometry_10/p79.png"}]


def test_insert_places_after_the_citing_paragraph():
    text = "اول [منبع ۱].\n\nدوم [منبع ۲].\n\nپایان."
    out = trs._insert_figures(text, _entries())
    assert out.index("media/figures/geometry_10/p79.png") < out.index("دوم")


def test_insert_recognises_persian_digits():
    out = trs._insert_figures("اول [منبع ۱].\n\nدوم", _entries())
    assert "media/figures/geometry_10/p79.png" in out


def test_uncited_figure_is_dropped():
    assert trs._insert_figures("پاسخ بدون ارجاع.", _entries()) == "پاسخ بدون ارجاع."


def test_cited_figure_without_paragraphs_is_appended():
    out = trs._insert_figures("پاسخ یک‌تکه [منبع ۱]", _entries())
    assert out.endswith("geometry_10/p79.png)")


def test_multiple_figures_on_one_source_stack():
    entries = _entries() + [{**_entries()[0], "path": "biology_10/p33.png",
                             "url": "https://app.pandrabot.ir/media/figures/biology_10/p33.png"}]
    out = trs._insert_figures("متن [منبع ۱]", entries)
    assert out.count("![") == 2


def test_entries_keep_every_source_for_a_shared_crop(monkeypatch):
    monkeypatch.setattr(trs, "_figure_manifest", lambda: {
        "c1": {"path": "geometry_10/p79.png"},
        "c2": {"path": "geometry_10/p79.png"},
    })
    monkeypatch.setattr(trs, "_figure_descriptions", lambda: {})
    entries = trs._figure_entries([{"chunk_id": "c1"}, {"chunk_id": "c2"}])
    assert len(entries) == 1
    assert entries[0]["source_indices"] == [1, 2]


def test_shared_crop_uses_a_later_cited_source():
    entry = {**_entries()[0], "source_indices": [1, 2]}
    out = trs._insert_figures("اول [منبع ۲].\n\nدوم", [entry])
    assert "p79.png" in out.split("\n\n")[1]


def test_markdown_alt_escapes_brackets():
    out = trs._insert_figures("متن [منبع ۱]",
                              [{**_entries()[0], "caption": "شکل [الف]"}])
    assert r"![شکل \[الف\]](https://app.pandrabot.ir/media/figures/geometry_10/p79.png)" in out


def test_manifest_malformed_json_degrades_to_empty(monkeypatch, tmp_path):
    p = tmp_path / "manifest.json"
    p.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(trs, "_FIGURE_MANIFEST_PATH", str(p))
    monkeypatch.setattr(trs, "_figure_manifest_cache", None)
    assert trs._figure_manifest() == {}


def test_manifest_non_dict_top_level_degrades_to_empty(monkeypatch, tmp_path):
    p = tmp_path / "manifest.json"
    p.write_text("[1, 2, 3]", encoding="utf-8")
    monkeypatch.setattr(trs, "_FIGURE_MANIFEST_PATH", str(p))
    monkeypatch.setattr(trs, "_figure_manifest_cache", None)
    assert trs._figure_manifest() == {}


def test_entries_skip_non_dict_or_non_string_paths(monkeypatch):
    monkeypatch.setattr(trs, "_figure_manifest", lambda: {
        "c1": "geometry_10/p79.png",
        "c2": {"path": 7},
        "c3": {"path": "biology_10/p33.png"},
    })
    monkeypatch.setattr(trs, "_figure_descriptions", lambda: {})
    entries = trs._figure_entries([{"chunk_id": "c1"}, {"chunk_id": "c2"},
                                   {"chunk_id": "c3"}])
    assert [e["path"] for e in entries] == ["biology_10/p33.png"]
    assert entries[0]["source_index"] == 3


def test_descriptions_accept_plain_string_values(monkeypatch):
    monkeypatch.setattr(trs, "_figure_manifest",
                        lambda: {"c1": {"path": "geometry_10/p79.png"}})
    monkeypatch.setattr(trs, "_figure_descriptions",
                        lambda: {"geometry_10/p79.png": "توضیح ساده"})
    assert "توضیح ساده" in trs._figure_entries([{"chunk_id": "c1"}])[0]["caption"]


def test_descriptions_non_string_value_falls_back(monkeypatch):
    monkeypatch.setattr(trs, "_figure_manifest",
                        lambda: {"c1": {"path": "geometry_10/p79.png"}})
    monkeypatch.setattr(trs, "_figure_descriptions",
                        lambda: {"geometry_10/p79.png": 42})
    assert trs._figure_entries([{"chunk_id": "c1"}])[0]["caption"].startswith("برشی از")


def test_caption_unknown_book_does_not_borrow_primary_title():
    cap = trs._figure_caption("unknown_book/p5.png", "")
    assert "شیمی" not in cap and "unknown_book" in cap and "۵" in cap

