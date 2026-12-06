import pytest

from backend.app.services import tutor_service as tutor_service_mod
from backend.app.services.tutor_rag_service import TutorRagService
from backend.tests.test_tutor import (  # noqa: F401  (_setup is an autouse fixture)
    _as_events, _auth, _login, _parse_sse, _setup, client)


class _Memory:
    def recent(self, *a, **k): return []
    def recall(self, *a, **k): return []
    def remember(self, *a, **k): pass
    def extract(self, *a, **k): pass
    def forget_session(self, *a, **k): pass


def _new_chat(h):
    return client.post("/api/app/tutor/sessions", json={"subject": "شیمی"},
                       headers=h).json()["id"]


def test_stream_done_carries_the_figure_after_the_citing_paragraph(monkeypatch):
    import backend.app.services.tutor_rag_service as trs
    monkeypatch.setattr(tutor_service_mod, "get_tutor_memory", lambda repo: _Memory())
    monkeypatch.setattr(tutor_service_mod, "classify_intent",
                        lambda message, history=None, subject=None, **kw:
                        {"intent": "rag_question", "standalone_query": message})

    sources = [{"chunk_id": "c1", "book": "هندسه ۱", "grade": "10",
                "page_start": 79, "page_end": 79}]
    def fake(self, *a, **k):
        return ({"grounding_status": "grounded", "sources": sources,
                 "evidence": {"sources": sources}},
                iter(["اسید ترش است [منبع ۱].\n\n", "پایان."]))
    monkeypatch.setattr(TutorRagService, "generate_reply_events", _as_events(fake))
    monkeypatch.setattr(trs, "_figure_manifest",
                        lambda: {"c1": {"path": "geometry_10/p79.png"}})
    monkeypatch.setattr(trs, "_figure_descriptions", lambda: {})

    h = _auth(_login())
    sid = _new_chat(h)
    with client.stream("POST", f"/api/app/tutor/sessions/{sid}/messages/stream",
                       json={"text": "شکل صفحه ۷۹"}, headers=h) as r:
        body = "".join(r.iter_text())
    events = _parse_sse(body)
    tokens = "".join(e["data"].get("delta", "") for e in events if e["event"] == "token")
    done = next(e for e in events if e["event"] == "done")
    text = done["data"]["ai"]["text"]
    assert "media/figures/geometry_10/p79.png" not in tokens
    assert "media/figures/geometry_10/p79.png" in text
    assert text.index("p79.png") < text.index("پایان")
