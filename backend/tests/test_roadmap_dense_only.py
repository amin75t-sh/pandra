import backend.app.services.roadmap_rag_context_service as rag_module
from ai.index.vector_store import ChromaStore
from backend.app.config import settings
from backend.app.services.roadmap_rag_context_service import RoadmapRagContextService


class _DenseStore:
    def query(self, vector, k=20, where=None):
        return [
            {
                "payload": {
                    "id": "weak",
                    "normalized_text": "اشاره دور به ترکیب آلی",
                    "subject": "شیمی",
                    "book": "شیمی ۳",
                    "is_official": True,
                },
                "score": 0.21,
            },
            {
                "payload": {
                    "id": "benzene",
                    "normalized_text": "بنزن یک هیدروکربن آروماتیک است.",
                    "subject": "شیمی",
                    "book": "شیمی ۲",
                    "is_official": True,
                },
                "score": 0.82,
            },
        ]


def test_runtime_reranker_kill_switch_preserves_real_dense_scores(monkeypatch):
    """Removing the runtime kill switch would call the disabled reranker and
    replace real cosine scores with synthetic values."""
    monkeypatch.setattr(settings, "ROADMAP_ENABLE_RERANKER", True)
    monkeypatch.setattr(rag_module, "embed_texts", lambda queries: [[0.0]])
    monkeypatch.setattr(rag_module, "reranker_available", lambda: False, raising=False)
    monkeypatch.setattr(
        rag_module,
        "rerank",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("reranker must stay off")),
    )

    context = RoadmapRagContextService(store=_DenseStore()).retrieve(
        {
            "retrieval_query": "بنزن",
            "retrieval_queries": ["بنزن"],
            "filters": {"subject": "شیمی"},
        },
        top_k=3,
    )

    assert [chunk["chunk_id"] for chunk in context["chunks"]] == ["benzene", "weak"]
    assert [chunk["score"] for chunk in context["chunks"]] == [0.82, 0.21]
    assert context["retrieval_method"] == "vector(bge-m3)"


class _Collection:
    def __init__(self):
        self.call = None

    def get(self, **kwargs):
        self.call = kwargs
        return {
            "ids": ["c1"],
            "documents": ["متن بنزن"],
            "metadatas": [{"subject": "شیمی", "book": "شیمی ۲"}],
        }


def test_get_payloads_reconstructs_query_compatible_payloads():
    """Dropping IDs or normalized text would make persisted lesson anchors
    impossible to resolve later."""
    collection = _Collection()
    store = object.__new__(ChromaStore)
    store.col = collection

    payloads = store.get_payloads(ids=["c1"], where={"subject": "شیمی"})

    assert payloads == [{
        "id": "c1",
        "normalized_text": "متن بنزن",
        "subject": "شیمی",
        "book": "شیمی ۲",
    }]
    assert collection.call == {
        "ids": ["c1"],
        "where": {"subject": "شیمی"},
        "include": ["documents", "metadatas"],
    }
