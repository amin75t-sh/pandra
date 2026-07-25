import ai.rag.query_normalizer as qn


def test_normalize_adds_roadmap_defaults(monkeypatch):
    # LLM returns JSON WITHOUT the roadmap fields -> must default, not KeyError
    monkeypatch.setattr(qn, "chat", lambda *a, **k: '{"corrected_query":"موازنه"}')
    out = qn.normalize_query("موازنه", subject="شیمی")
    assert out["roadmap_worthy"] is False
    assert out["roadmap_title"] == ""


def test_normalize_passes_through_roadmap_fields(monkeypatch):
    monkeypatch.setattr(qn, "chat", lambda *a, **k:
        '{"corrected_query":"موازنه","roadmap_worthy":true,"roadmap_title":"موازنهٔ معادله‌ها"}')
    out = qn.normalize_query("موازنه رو بهم درس بده", subject="شیمی")
    assert out["roadmap_worthy"] is True
    assert out["roadmap_title"] == "موازنهٔ معادله‌ها"


def test_normalize_passes_through_closing_line(monkeypatch):
    monkeypatch.setattr(qn, "chat", lambda *a, **k: (
        '{"corrected_query":"موازنه","roadmap_worthy":true,'
        '"roadmap_title":"موازنهٔ معادله‌ها",'
        '"roadmap_closing_line":"این موضوع گسترده‌ست؛ می‌خوای نقشه راه بسازم؟"}'
    ))
    out = qn.normalize_query("موازنه رو کامل درس بده", subject="شیمی")
    assert out["roadmap_worthy"] is True
    assert out["roadmap_closing_line"] == "این موضوع گسترده‌ست؛ می‌خوای نقشه راه بسازم؟"


def test_normalize_defaults_closing_line_empty_when_not_worthy(monkeypatch):
    monkeypatch.setattr(qn, "chat", lambda *a, **k: '{"corrected_query":"آب"}')
    out = qn.normalize_query("فرمول آب چیست؟", subject="شیمی")
    assert out["roadmap_worthy"] is False
    assert out["roadmap_closing_line"] == ""
