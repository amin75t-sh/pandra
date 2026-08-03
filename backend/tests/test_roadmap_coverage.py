import pytest

from backend.app.errors import APIError
from backend.app.services.roadmap_coverage_service import RoadmapCoverageService


def _chunk(
    chunk_id,
    text,
    *,
    subject="شیمی",
    book_id="shimi_11",
    book="شیمی ۲",
    grade="11",
    chapter="1",
    section_title="هیدروکربن‌ها",
    is_official=True,
):
    return {
        "id": chunk_id,
        "normalized_text": text,
        "subject": subject,
        "book_id": book_id,
        "canonical_book_id": book_id,
        "book": book,
        "grade": grade,
        "chapter": chapter,
        "section_title": section_title,
        "page_start": 10,
        "page_end": 10,
        "type": "concept",
        "is_official": is_official,
        "source_kind": "official_textbook" if is_official else "note",
    }


class _CoverageStore:
    def __init__(self, payloads, dense_scores=None):
        self.payloads = payloads
        self.dense_scores = dense_scores or {}
        self.get_calls = []
        self.query_calls = []

    def get_payloads(self, ids=None, where=None):
        self.get_calls.append({"ids": ids, "where": where})
        return list(self.payloads)

    def query(self, vector, k=20, where=None):
        self.query_calls.append({"vector": vector, "k": k, "where": where})
        return [
            {"payload": payload, "score": self.dense_scores.get(payload["id"], 0.0)}
            for payload in self.payloads
            if payload["id"] in self.dense_scores
        ][:k]


def _benzene_corpus():
    return [
        _chunk(
            "chem2-benzene",
            "بنزن یک هیدروکربن حلقوی است.",
            section_title="بنزن",
        ),
        _chunk(
            "chem3-benzene",
            "در این نمودار مقدار بنزن موجود در بنزین بررسی می‌شود.",
            book_id="shimi_12",
            book="شیمی ۳",
            grade="12",
            chapter="2",
            section_title="سوخت و ترکیب‌های آروماتیک",
        ),
        _chunk(
            "unrelated-organic",
            "آلکان‌ها هیدروکربن‌های سیرشده هستند.",
            book_id="shimi_12",
            book="شیمی ۳",
            grade="12",
            chapter="2",
            section_title="آلکان‌ها",
        ),
        _chunk("unofficial", "بنزن و واکنش‌های آن", is_official=False),
        _chunk("physics", "طیف بنزن", subject="فیزیک", book_id="fizik_11", book="فیزیک ۲"),
    ]


def test_benzene_discovery_is_cross_book_and_official_only():
    store = _CoverageStore(
        _benzene_corpus(),
        dense_scores={
            "chem2-benzene": 0.84,
            "chem3-benzene": 0.71,
            "unrelated-organic": 0.95,
            "unofficial": 0.99,
            "physics": 0.98,
        },
    )
    service = RoadmapCoverageService(store=store, embedder=lambda texts: [[0.1, 0.2]])

    manifest = service.discover(
        user_request="بنزن را از پایه و کامل توضیح بده",
        subject="شیمی",
    )

    assert {anchor.chunk_id for anchor in manifest.anchors} == {
        "chem2-benzene",
        "chem3-benzene",
    }
    assert {anchor.book_id for anchor in manifest.anchors} == {"shimi_11", "shimi_12"}
    assert all(anchor.is_official for anchor in manifest.anchors)
    assert all(anchor.subject == "شیمی" for anchor in manifest.anchors)
    assert store.get_calls == [{
        "ids": None,
        "where": {"$and": [{"subject": "شیمی"}, {"is_official": True}]},
    }]


def test_explicit_book_selection_is_the_only_book_narrowing():
    store = _CoverageStore(_benzene_corpus(), dense_scores={"chem2-benzene": 0.8})
    service = RoadmapCoverageService(store=store, embedder=lambda texts: [[0.1]])

    manifest = service.discover(
        user_request="بنزن را توضیح بده",
        subject="شیمی",
        selected_book_id="shimi_11",
    )

    assert {anchor.book_id for anchor in manifest.anchors} == {"shimi_11"}


def test_dense_only_topic_cannot_create_an_evidence_group():
    store = _CoverageStore(
        [_chunk("organic", "آلکان‌ها هیدروکربن سیرشده هستند.")],
        dense_scores={"organic": 0.99},
    )
    service = RoadmapCoverageService(store=store, embedder=lambda texts: [[0.1]])

    with pytest.raises(APIError) as exc_info:
        service.discover(user_request="قاعده هوکل را توضیح بده", subject="شیمی")

    assert exc_info.value.status_code == 422
    assert exc_info.value.code == "TOPIC_NOT_COVERED_BY_TEXTBOOKS"


def test_manifest_ids_and_hashes_are_stable():
    store = _CoverageStore(_benzene_corpus(), dense_scores={"chem2-benzene": 0.8})
    service = RoadmapCoverageService(store=store, embedder=lambda texts: [[0.1]])

    first = service.discover("بنزن را توضیح بده", "شیمی")
    second = service.discover("بنزن را توضیح بده", "شیمی")

    assert [anchor.content_hash for anchor in first.anchors] == [
        anchor.content_hash for anchor in second.anchors
    ]
    assert [group.id for group in first.evidence_groups] == [
        group.id for group in second.evidence_groups
    ]
