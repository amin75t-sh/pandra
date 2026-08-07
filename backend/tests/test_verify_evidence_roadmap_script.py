from backend.scripts.verify_evidence_roadmap import evaluate_report


def test_verification_report_requires_anchors_grounding_and_disabled_reranker():
    good = evaluate_report(
        runtime={"evidence_first_enabled": True, "reranker_enabled": False},
        roadmap={"nodes": [{"header": "بنزن", "source_chunk_ids": ["c1"]}]},
        lessons=[{"grounding_status": "fully_grounded", "lesson_steps": [{}]}],
    )
    assert good["success"] is True

    missing_anchor = evaluate_report(
        runtime={"evidence_first_enabled": True, "reranker_enabled": False},
        roadmap={"nodes": [{"header": "بنزن", "source_chunk_ids": []}]},
        lessons=[{"grounding_status": "fully_grounded", "lesson_steps": [{}]}],
    )
    assert missing_anchor["success"] is False

    reranker_on = evaluate_report(
        runtime={"evidence_first_enabled": True, "reranker_enabled": True},
        roadmap={"nodes": [{"header": "بنزن", "source_chunk_ids": ["c1"]}]},
        lessons=[{"grounding_status": "fully_grounded", "lesson_steps": [{}]}],
    )
    assert reranker_on["success"] is False
