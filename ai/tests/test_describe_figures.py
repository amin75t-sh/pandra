import json
from ai.cli import describe_figures as df

def test_manifest_paths_are_unique_and_ordered():
    m = {"a": {"path": "b/p1.png"}, "b": {"path": "b/p1.png"}, "c": {"path": "b/p2.png"}}
    assert df.iter_manifest_paths(m) == ["b/p1.png", "b/p2.png"]

def test_manifest_paths_accept_a_list_and_skip_junk():
    m = [{"path": "b/p1.png"}, "junk", {"path": 3}, {"path": "b/p2.png"}, None]
    assert df.iter_manifest_paths(m) == ["b/p1.png", "b/p2.png"]

def test_manifest_paths_unknown_shape_is_empty():
    assert df.iter_manifest_paths("nonsense") == []

def test_pending_paths_skips_existing_unless_force():
    paths = ["b/p1.png", "b/p2.png"]
    assert df.pending_paths(paths, {"b/p1.png": {"description": "x"}}, False) == ["b/p2.png"]
    assert df.pending_paths(paths, {"b/p1.png": {"description": "x"}}, True) == paths

def test_describe_paths_skips_missing_file_and_keeps_going(tmp_path, monkeypatch):
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "p1.png").write_bytes(b"png")
    monkeypatch.setattr(df, "VISION_MODEL", "test-model")
    def fake(b64, *, mime, prompt):
        return {"description": "یک مکعب", "labels": []}
    out = df.describe_paths(["b/p1.png", "b/p9.png"], str(tmp_path), {}, describe=fake)
    assert set(out) == {"b/p1.png"}
    assert out["b/p1.png"]["description"] == "یک مکعب"
    assert out["b/p1.png"]["model"] == "test-model"

def test_save_descriptions_is_atomic_and_utf8(tmp_path):
    p = tmp_path / "descriptions.json"
    df.save_descriptions(str(p), {"b/p1.png": {"description": "شکل"}})
    assert json.loads(p.read_text(encoding="utf-8"))["b/p1.png"]["description"] == "شکل"
    assert not (tmp_path / "descriptions.json.tmp").exists()
