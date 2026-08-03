from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.database import Base
from backend.app.errors import APIError
from backend.app.models.roadmaps import Roadmap
from backend.app.repositories.roadmap_repository import RoadmapRepository
from backend.app.schemas.roadmap_coverage import CoverageManifest, EvidenceGroup, SourceAnchor
from backend.app.schemas.roadmaps import GenerateRoadmapRequest
from backend.app.services.evidence_first_roadmap_service import EvidenceFirstRoadmapService
import ai.rag.roadmap_planner as planner_module


def _manifest():
    return CoverageManifest(
        subject="شیمی",
        requested_topic="بنزن",
        anchors=[
            SourceAnchor(
                chunk_id="c-definition", content_hash="h1",
                text="بنزن یک هیدروکربن حلقوی است.", subject="شیمی",
                book_id="shimi_11", book="شیمی ۲", grade="11", chapter="1",
                section_title="بنزن", lexical_score=1.0, dense_score=0.8,
            ),
            SourceAnchor(
                chunk_id="c-fuel", content_hash="h2",
                text="مقدار بنزن در سوخت بررسی می‌شود.", subject="شیمی",
                book_id="shimi_12", book="شیمی ۳", grade="12", chapter="2",
                section_title="بنزن در سوخت", lexical_score=1.0, dense_score=0.7,
            ),
        ],
        evidence_groups=[
            EvidenceGroup(
                id="evg-definition", canonical_topic="بنزن",
                book_id="shimi_11", book="شیمی ۲", grade="11", chapter="1",
                chunk_ids=["c-definition"], coverage_score=1.0,
                coverage_status="supported",
            ),
            EvidenceGroup(
                id="evg-fuel", canonical_topic="بنزن در سوخت",
                book_id="shimi_12", book="شیمی ۳", grade="12", chapter="2",
                chunk_ids=["c-fuel"], coverage_score=0.8,
                coverage_status="supported",
            ),
        ],
    )


class _Coverage:
    def __init__(self):
        self.calls = []

    def discover(self, user_request, subject, selected_book_id=None, selected_grade=None):
        self.calls.append((user_request, subject, selected_book_id, selected_grade))
        return _manifest()


def _request():
    return GenerateRoadmapRequest(
        user_request="بنزن را از پایه توضیح بده",
        metadata={"subject": "شیمی"},
    )


def _planner_output(nodes):
    return {
        "type": "roadmap_structure",
        "user_request": "بنزن را از پایه توضیح بده",
        "detected_subject": "شیمی",
        "detected_book": "کتاب ساختگی planner",
        "detected_grade": "99",
        "detected_scope": {"topic": "بنزن"},
        "roadmap_title": "بنزن",
        "roadmap_summary": "",
        "level": "beginner",
        "nodes": nodes,
    }


def _mixed_nodes():
    return [
        {"id": "n1", "order": 7, "header": "بنزن چیست؟",
         "evidence_group_ids": ["evg-definition"]},
        {"id": "n2", "order": 9, "header": "کاربرد بنزن در سوخت",
         "evidence_group_ids": ["evg-fuel"]},
        {"id": "n3", "order": 10, "header": "قاعده هوکل",
         "evidence_group_ids": ["evg-unknown"]},
        {"id": "n4", "order": 11, "header": "نیتراسیون بنزن"},
        {"id": "n5", "order": 12, "header": "تعریف تکراری بنزن",
         "evidence_group_ids": ["evg-definition"]},
    ]


def _service(db, *, structure_planner=None, full_planner=None, stream_planner=None):
    coverage = _Coverage()
    service = EvidenceFirstRoadmapService(
        repository=RoadmapRepository(db),
        coverage_service=coverage,
        structure_planner=structure_planner or (lambda *args, **kwargs: _planner_output(_mixed_nodes())),
        full_planner=full_planner or (lambda *args, **kwargs: _planner_output(_mixed_nodes())),
        stream_planner=stream_planner or (lambda *args, **kwargs: iter(())),
    )
    return service, coverage


def _db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return Session(engine)


def test_structure_planner_nodes_are_filtered_deduplicated_and_resequenced():
    with _db() as db:
        captured = {}

        def planner(*args, **kwargs):
            captured.update(kwargs)
            return _planner_output(_mixed_nodes())

        service, coverage = _service(db, structure_planner=planner)
        roadmap = service.create(_request(), mode="structure")

        assert coverage.calls == [("بنزن را از پایه توضیح بده", "شیمی", None, None)]
        assert captured["coverage_manifest"]["requested_topic"] == "بنزن"
        assert [node.order for node in roadmap.nodes] == [1, 2]
        assert [node.header for node in roadmap.nodes] == ["بنزن چیست؟", "کاربرد بنزن در سوخت"]
        assert [node.evidence_group_ids for node in roadmap.nodes] == [
            ["evg-definition"], ["evg-fuel"]]
        assert roadmap.detected_book is None
        assert roadmap.detected_grade is None


def test_full_planner_cannot_smuggle_an_unsupported_title_through_valid_evidence():
    with _db() as db:
        nodes = [{
            "id": "n1", "order": 1, "header": "نیتراسیون بنزن",
            "evidence_group_ids": ["evg-definition"],
        }]
        service, _ = _service(db, full_planner=lambda *args, **kwargs: _planner_output(nodes))

        roadmap = service.create(_request(), mode="full")

        assert roadmap.nodes[0].header == "بنزن"
        assert roadmap.nodes[0].canonical_topic == "بنزن"


def test_all_invalid_nodes_raise_domain_error_without_writes():
    with _db() as db:
        invalid = [{"id": "bad", "order": 1, "header": "نیتراسیون بنزن"}]
        service, _ = _service(
            db, structure_planner=lambda *args, **kwargs: _planner_output(invalid))

        try:
            service.create(_request(), mode="structure")
            raise AssertionError("expected APIError")
        except APIError as exc:
            assert exc.status_code == 422
            assert exc.code == "ROADMAP_HAS_NO_SUPPORTED_NODES"

        assert db.scalar(select(func.count()).select_from(Roadmap)) == 0


def test_stream_holds_raw_nodes_until_validation_then_emits_only_saved_nodes():
    with _db() as db:
        captured = {}

        def stream(*args, **kwargs):
            captured.update(kwargs)
            yield {"event": "header", "roadmap_title": "بنزن"}
            for order, node in enumerate(_mixed_nodes(), 1):
                yield {"event": "node", "order": order, "node": node}
            yield {"event": "done", "final": _planner_output(_mixed_nodes())}

        service, _ = _service(db, stream_planner=stream)

        events = list(service.create_stream(_request()))

        assert captured["coverage_manifest"]["requested_topic"] == "بنزن"
        assert [event["event"] for event in events] == ["header", "node", "node", "done"]
        assert [event["node"]["header"] for event in events if event["event"] == "node"] == [
            "بنزن چیست؟", "کاربرد بنزن در سوخت"]
        done = events[-1]
        assert done["roadmap_id"]
        assert done["total"] == 2


def test_structure_planner_uses_evidence_schema_without_book_filters(monkeypatch):
    captured = {}

    def chat(messages, **kwargs):
        captured["messages"] = messages
        return '{"type":"roadmap_structure","nodes":[{"order":1,"header":"بنزن","evidence_group_ids":["evg-definition"]}]}'

    monkeypatch.setattr(planner_module, "chat", chat)
    monkeypatch.setattr(
        planner_module,
        "book_index",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("book index must not drive evidence planning")),
    )
    monkeypatch.setattr(
        planner_module,
        "glossary_terms",
        lambda: (_ for _ in ()).throw(AssertionError("glossary must not expand evidence planning")),
    )

    result = planner_module.plan_roadmap_structure(
        "بنزن را توضیح بده",
        coverage_manifest=_manifest().model_dump(mode="json"),
    )

    schema_text, payload_text = captured["messages"][1]["content"].split("\n\nورودی:\n", 1)
    assert '"evidence_group_ids"' in schema_text
    assert '"filters"' not in schema_text
    assert '"coverage_manifest"' in payload_text
    assert result["nodes"][0]["evidence_group_ids"] == ["evg-definition"]
