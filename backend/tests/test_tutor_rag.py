#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit tests for the TutorRagService boundary.

Exercises the REAL wiring — query normalizer -> retrieve_multi -> answer — with
only the external provider calls (embed / rerank / chat) mocked and a fake vector
store injected. No network, no credentials.
"""
import pytest

from backend.app.services.tutor_rag_service import TutorRagService
import ai.rag.retrieve as retrieve_mod
import ai.rag.query_normalizer as qn_mod


class FakeStore:
    """Minimal stand-in for ChromaStore.query()."""
    def __init__(self, chunks):
        self._chunks = chunks

    def query(self, vector, k=20, where=None):
        # emulate subject-scoped retrieval: only return chunks matching `where`
        out = self._chunks
        if where:
            out = [c for c in out
                   if all(c["payload"].get(kk) == vv for kk, vv in where.items())]
        return [{"payload": c["payload"], "score": c["score"]} for c in out[:k]]


def _chunk(cid, subject, text, score=0.9):
    # padded past retrieve.MIN_CHUNK_CHARS: retrieval drops crumb-sized chunks
    # (TOC pages, figure labels), and real chunks run ~665 chars at the median
    body = text if len(text) >= 160 else text + " توضیح تکمیلی کتاب درسی." * 8
    return {"payload": {"id": cid, "subject": subject, "book": "شیمی ۳",
                        "grade": "12", "chapter": "1", "page_start": 13,
                        "type": "main_text", "normalized_text": body},
            "score": score}


@pytest.fixture(autouse=True)
def _mock_providers(monkeypatch):
    # embeddings: one vector per query (values irrelevant to the fake store)
    monkeypatch.setattr(retrieve_mod, "embed_texts",
                        lambda texts, *a, **k: [[0.0] for _ in texts])
    # rerank: identity order, descending score
    monkeypatch.setattr(retrieve_mod, "rerank",
                        lambda query, docs: [{"index": i, "document": d, "score": 1.0 - i * 0.1}
                                             for i, d in enumerate(docs)])
    # chat used by answer(): canned grounded reply
    # A grounded answer cites its source; the service now marks an uncited answer
    # `unsupported` instead of stapling a fabricated attribution to it.
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: "اسید ماده‌ای ترش‌مزه است [منبع ۱].")
    # chat used by the query normalizer: force its graceful deterministic fallback
    monkeypatch.setattr(qn_mod, "chat",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    yield


def test_grounded_reply_from_subject_corpus():
    store = FakeStore([_chunk("c1", "شیمی", "اسید ترش‌مزه است."),
                       _chunk("c2", "شیمی", "باز تلخ‌مزه است.")])
    svc = TutorRagService(store=store)
    out = svc.generate_reply("شیمی", "اسید چیست؟")
    assert out["grounding_status"] == "grounded"
    assert "اسید" in out["text"]
    assert out["sources"] and out["sources"][0]["chunk_id"] == "c1"


def test_insufficient_reply_is_written_by_the_model():
    """Empty retrieval no longer returns a fixed string — the model says it, so
    the refusal sounds like the same teacher who answers everything else."""
    store = FakeStore([])                       # corpus returns nothing
    svc = TutorRagService(store=store)
    out = svc.generate_reply("شیمی", "سوال نامرتبط")
    assert out["grounding_status"] == "insufficient"
    assert out["sources"] == []
    assert out["text"] == "اسید ماده‌ای ترش‌مزه است [منبع ۱]."   # the mocked chat


def test_guard_falls_back_to_fixed_text_when_the_provider_fails(monkeypatch):
    """A refusal must always be deliverable: if the provider is down we still
    return the fixed Persian sentence rather than raising."""
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("provider down")))
    store = FakeStore([])
    out = TutorRagService(store=store).generate_reply("شیمی", "سوال نامرتبط")
    assert out["grounding_status"] == "insufficient"
    assert "شیمی" in out["text"]                # the fixed fallback names the subject


def test_retrieval_is_subject_scoped():
    # store holds both شیمی and ریاضی chunks; a شیمی query must not surface ریاضی
    store = FakeStore([_chunk("m1", "ریاضی", "تابع یک نگاشت است."),
                       _chunk("c1", "شیمی", "اسید ترش‌مزه است.")])
    svc = TutorRagService(store=store)
    out = svc.generate_reply("شیمی", "اسید چیست؟")
    assert [s["chunk_id"] for s in out["sources"]] == ["c1"]   # ریاضی excluded


# ---- streaming + roadmap suggestion -----------------------------------------
def test_generate_reply_returns_roadmap_fields():
    store = FakeStore([_chunk("c1", "شیمی", "اسید ترش است.")])
    svc = TutorRagService(store=store)
    out = svc.generate_reply("شیمی", "اسید چیست؟")
    # roadmap_worthy / roadmap_title are attached downstream by
    # TutorService._decorate_result, not by this boundary.
    assert "roadmap_worthy" not in out
    assert out["grounding_status"] in {"grounded", "unsupported"}


def test_generate_reply_stream_grounded(monkeypatch):
    monkeypatch.setattr(qn_mod, "chat",
        lambda *a, **k: '{"corrected_query":"موازنه","roadmap_worthy":true,"roadmap_title":"موازنه"}')
    monkeypatch.setattr(retrieve_mod, "chat_stream",
        lambda messages, *a, **k: iter(["پاسخ ", "کتابی"]))
    store = FakeStore([_chunk("c1", "شیمی", "موازنه یعنی برابری اتم‌ها.")])
    svc = TutorRagService(store=store)
    meta, deltas = svc.generate_reply_stream("شیمی", "موازنه رو بهم درس بده")
    assert meta["grounding_status"] == "grounded"
    assert meta["sources"] and meta["sources"][0]["chunk_id"] == "c1"
    assert "".join(deltas) == "پاسخ کتابی"


def test_generate_reply_events_reports_searching_between_normalize_and_retrieve(monkeypatch):
    """The learner sees «understanding» while the question is rewritten, then
    «searching» exactly while the books are searched — not one label for both."""
    calls = []
    monkeypatch.setattr(qn_mod, "chat",
        lambda *a, **k: calls.append("normalize") or '{"corrected_query":"موازنه"}')
    monkeypatch.setattr(retrieve_mod, "chat_stream",
        lambda messages, *a, **k: iter(["پاسخ"]))

    class RecordingStore(FakeStore):
        def query(self, vector, k=20, where=None):
            calls.append("retrieve")
            return super().query(vector, k, where)

    svc = TutorRagService(store=RecordingStore([_chunk("c1", "شیمی", "موازنه یعنی برابری اتم‌ها.")]))
    events = svc.generate_reply_events("شیمی", "موازنه رو بهم درس بده")
    assert next(events) == {"event": "status", "phase": "searching"}
    assert calls == ["normalize"]
    with pytest.raises(StopIteration) as stop:
        next(events)
    meta, deltas = stop.value.value
    assert "retrieve" in calls
    assert meta["grounding_status"] == "grounded"
    assert "".join(deltas) == "پاسخ"


def test_generate_reply_stream_insufficient():
    store = FakeStore([])
    svc = TutorRagService(store=store)
    meta, deltas = svc.generate_reply_stream("شیمی", "چیز نامربوط")
    assert meta["grounding_status"] == "insufficient"
    assert "".join(deltas)          # the model writes it; never an empty bubble


# ---- citation guard -------------------------------------------------------
def test_multi_reference_form_counts_as_a_citation():
    """The model writes «[منبع ۱، ۲، ۳]» when it means several sources at once.
    Treating that as 'no citation' is what produced the fabricated footer."""
    text = "پاسخ در منابع آمده است [منبع ۱، ۲، ۳]."
    assert TutorRagService.has_source_reference(text, 5)
    assert "[منبع 1، 2، 3]" in TutorRagService.ensure_source_references(text, 5)


@pytest.mark.parametrize("raw,expected", [
    ("پاسخ [منبع ۱ و ۲].", "پاسخ [منبع 1، 2]."),
    ("پاسخ [منابع ۱ و ۲].", "پاسخ [منبع 1، 2]."),
    ("پاسخ [منبع شماره ۱].", "پاسخ [منبع 1]."),
    ("پاسخ (منبع ۱).", "پاسخ [منبع 1]."),
    ("پاسخ (منبع ۱، منبع ۳).", "پاسخ [منبع 1، 3]."),
    ("پاسخ [منبع ۱، ۲ و ۳].", "پاسخ [منبع 1، 2، 3]."),
])
def test_citation_variants_are_recognized_and_normalized(raw, expected):
    assert TutorRagService.has_source_reference(raw, 5)
    assert TutorRagService.ensure_source_references(raw, 5) == expected


def test_mismatched_citation_delimiters_are_ignored():
    assert not TutorRagService.has_source_reference("پاسخ [منبع ۱).", 5)
    assert not TutorRagService.has_source_reference("پاسخ (منبع ۱].", 5)


def test_out_of_range_reference_is_dropped():
    text = "ادعا [منبع ۹] است."
    assert not TutorRagService.has_source_reference(text, 5)
    assert "منبع" not in TutorRagService.ensure_source_references(text, 5)


def test_uncited_answer_never_gets_a_fabricated_footer():
    """The bug this replaces: an answer saying the sources DON'T cover the
    question used to get «این پاسخ بر اساس [منبع ۱]…» appended to it."""
    text = "در منابع ارائه‌شده نام نویسنده ذکر نشده است."
    out = TutorRagService.ensure_source_references(text, 5)
    assert "این پاسخ بر اساس" not in out
    assert out == text
    assert not TutorRagService.has_source_reference(out, 5)


def test_an_uncited_answer_is_demoted_to_direct_without_sources(monkeypatch):
    """A non-empty uncited educational answer is kept as `direct` (instead of
    being wiped with «پیدا نکردم»), with sources cleared so no unverified
    provenance is attached."""
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: "پاسخ آموزشی بدون ارجاع.")
    store = FakeStore([_chunk("c1", "شیمی", "اسید ترش‌مزه است.")])
    out = TutorRagService(store=store).generate_reply("شیمی", "اسید چیست؟")
    assert out["grounding_status"] == "direct"
    assert out["text"] == "پاسخ آموزشی بدون ارجاع."
    assert "پیدا نکردم" not in out["text"]
    assert out["sources"] == [] and out["evidence"] == {"sources": []}
    assert "withheld" not in out["answer_meta"]


def test_an_empty_uncited_answer_is_still_withheld(monkeypatch):
    """If stripping out-of-range citations leaves nothing usable, we still fall
    back to the fixed `insufficient` message rather than delivering a blank."""
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: "[منبع ۹]")
    store = FakeStore([_chunk("c1", "شیمی", "اسید ترش‌مزه است.")])
    out = TutorRagService(store=store).generate_reply("شیمی", "اسید چیست؟")
    assert out["grounding_status"] == "insufficient"
    assert "پیدا نکردم" in out["text"]
    assert out["sources"] == [] and out["evidence"] == {"sources": []}
    assert out["answer_meta"]["withheld"] == "no_citation"


def test_a_cited_answer_is_untouched(monkeypatch):
    store = FakeStore([_chunk("c1", "شیمی", "اسید ترش‌مزه است.")])
    out = TutorRagService(store=store).generate_reply("شیمی", "اسید چیست؟")
    assert out["grounding_status"] == "grounded"
    assert "ترش‌مزه" in out["text"] and "[منبع" in out["text"]
    assert "withheld" not in out["answer_meta"]


def test_original_wording_reaches_the_answer_prompt(monkeypatch):
    """The router's rewrite goes to retrieval; the student's own sentence must
    still reach the answer model so a false claim in it can be corrected."""
    seen = {}
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: (seen.update(last=messages[-1]["content"]),
                                                   "پاسخ [منبع ۱].")[1])
    store = FakeStore([_chunk("c1", "فارسی", "گلستان از سعدی است.")])
    TutorRagService(store=store).generate_reply(
        "فارسی", "نویسنده گلستان کیست", original_text="گلستان مال امام زمانه")
    assert "گلستان مال امام زمانه" in seen["last"]
    assert "نویسنده گلستان کیست" in seen["last"]


# ---- hybrid retrieval (dense + BM25) and MMR --------------------------------
def test_bm25_finds_a_proper_noun_the_dense_channel_misses():
    """The defect this fixes: for «گلستان مال امام زمانه» the dense channel
    matched the function words «مال»/«زمانه» and returned 20 candidates with no
    «گلستان» in them at all. BM25 scores the literal word instead."""
    from ai.rag.lexical import BM25Index
    # The corpus has to be big enough for idf to mean something: BM25 separates
    # the rare content word from the common function words only when the function
    # words are actually common. In a 3-document corpus every term looks rare.
    payloads = [{"id": f"noise{i}",
                 "normalized_text": "با آنکه جیب و جام من از مال و می تهی است "
                                    "و در دفتر زمانه نامش از قلم افتاد"}
                for i in range(40)]
    payloads.append({"id": "answer",
                     "normalized_text": "سعدی شیرازی کتاب گلستان را نوشت و بوستان را سرود"})
    hits = BM25Index(payloads).search("گلستان مال امام زمانه", k=3)
    assert hits and hits[0]["payload"]["id"] == "answer"


def test_bm25_respects_the_subject_filter():
    from ai.rag.lexical import BM25Index
    payloads = [{"id": "a", "subject": "ریاضی", "normalized_text": "گلستان گلستان گلستان"},
                {"id": "b", "subject": "فارسی", "normalized_text": "گلستان اثر سعدی است"}]
    hits = BM25Index(payloads).search("گلستان", k=5, where={"subject": "فارسی"})
    assert [h["payload"]["id"] for h in hits] == ["b"]


def test_rrf_keeps_a_chunk_only_one_channel_found():
    """The whole point of fusing: a lexical-only hit must survive into the pool."""
    from ai.rag.retrieve import _rrf_fuse
    dense = {"d1": {"payload": {"id": "d1", "normalized_text": "x"}, "score": 0.9}}
    lexical = [{"payload": {"id": "lex", "normalized_text": "y"},
                "bm25_score": 12.0, "score": None}]
    fused = _rrf_fuse(dense, lexical)
    assert set(fused) == {"d1", "lex"}
    assert fused["lex"]["rrf_score"] > 0


def test_mmr_drops_a_near_duplicate_for_a_distinct_chunk():
    from ai.rag.retrieve import mmr_select
    def c(cid, text, score):
        return {"payload": {"id": cid, "normalized_text": text}, "score": score}
    dup = "این بیت آرایهٔ تلمیح دارد و به داستان جمشید اشاره می‌کند"
    cands = [c("a", dup, 0.90),
             c("b", dup + " ", 0.89),                  # a near-duplicate of a
             c("c", "سعدی کتاب گلستان را به نظم و نثر نوشت", 0.60)]
    picked = [h["payload"]["id"] for h in mmr_select(cands, k=2, lambda_=0.5)]
    assert picked[0] == "a"
    assert picked[1] == "c"          # the duplicate is passed over


def test_mmr_is_a_no_op_when_nothing_is_redundant():
    from ai.rag.retrieve import mmr_select
    def c(cid, text, score):
        return {"payload": {"id": cid, "normalized_text": text}, "score": score}
    cands = [c("a", "موازنه یعنی برابری اتم‌ها", 0.9),
             c("b", "اسید ماده‌ای ترش‌مزه است", 0.8),
             c("c", "باز ماده‌ای تلخ‌مزه است", 0.7)]
    assert [h["payload"]["id"] for h in mmr_select(cands, k=3)] == ["a", "b", "c"]


def test_false_claim_reaches_the_answer_prompt_only_when_labelled(monkeypatch):
    """The router strips the false claim so retrieval isn't poisoned by it, so the
    claim has to be carried forward explicitly or the answer never sees it."""
    from ai.rag.retrieve import _answer_msgs
    hits = [{"payload": {"book": "فارسی ۳", "grade": "12", "chapter": "1",
                         "page_start": 10, "id": "x",
                         "normalized_text": "سعدی گلستان را نوشت."}}]
    with_claim = _answer_msgs("نویسنده گلستان کیست", hits, "student", "فارسی",
                              plan={"question_type": "false_premise",
                                    "false_claim": "گلستان مال امام زمانه"})
    assert "گلستان مال امام زمانه" in with_claim[0]["content"]

    # Rule 11 itself is always in the prompt; what must be absent for a clean
    # question is the line naming a specific claim to correct.
    assert "باید طبق قاعدهٔ ۱۱ تصحیح شود" in with_claim[0]["content"]
    without = _answer_msgs("نویسنده گلستان کیست", hits, "student", "فارسی",
                           plan={"question_type": "conceptual"})
    assert "باید طبق قاعدهٔ ۱۱ تصحیح شود" not in without[0]["content"]


# ---- quick_check: asking the student a question -----------------------------
def test_quiz_detector_fires_on_our_own_chip_strings():
    """The chips post a string this repo authors, so detection must be exact and
    deterministic — not an LLM guess that lands differently per model."""
    from ai.rag.intent_router import _detect_quiz_request as detect
    assert detect("یک سؤال کوتاه از همین موضوع از من بپرس")["difficulty"] == "medium"
    assert detect("یک سؤال کمی سخت‌تر از همین موضوع مطرح کن")["difficulty"] == "hard"
    assert detect("خودم را محک بزنم")
    assert detect("منو امتحان کن")
    assert detect("quiz me")


def test_quiz_detector_ignores_ordinary_questions():
    """«ask me a question» must not be confused with a question about exams, or
    with «give me an exercise AND its solution», which is a real RAG request."""
    from ai.rag.intent_router import _detect_quiz_request as detect
    assert detect("نقش دستوری آرایه چیست؟") is None
    assert detect("سوال آزمون یعنی چی") is None
    assert detect("یک تمرین مشابه بده و راه‌حلش را توضیح بده") is None
    assert detect("استوکیومتری چیه؟") is None


def test_quiz_needs_no_llm_call_to_be_detected(monkeypatch):
    """The whole point of the deterministic path: no provider round-trip."""
    import ai.rag.intent_router as router
    monkeypatch.setattr(router, "chat",
                        lambda *a, **k: pytest.fail("classifier called the LLM"))
    out = router.classify("خودم را محک بزنم",
                          history=[{"role": "user", "content": "آرایه چیست"}],
                          subject="فارسی")
    assert out["intent"] == "quiz_request"


def test_quiz_reply_builds_a_question_from_the_previous_answers_sources(monkeypatch):
    import backend.app.services.tutor_rag_service as svc_mod
    monkeypatch.setattr(svc_mod, "generate_quiz", lambda payload: {
        "questions": [{"question": "نقش «شیر» در این جمله چیست؟",
                       "options": ["مفعول", "نهاد", "متمم", "مضاف‌الیه"],
                       "correct_index": 1, "explanation": "فاعل جمله است.",
                       "difficulty": "medium", "source_chunk_ids": ["c1"]}]})
    sources = [{"chunk_id": "c1", "content": "آرایه‌های ادبی نقش دستوری می‌پذیرند."}]
    out = TutorRagService().quiz_reply("فارسی", sources)
    assert out["grounding_status"] == "quiz"
    assert out["quiz"]["correct_index"] == 1
    assert out["quiz"]["status"] == "asked"
    assert out["text"] == "نقش «شیر» در این جمله چیست؟"


def test_quiz_reply_without_sources_asks_the_student_to_study_first():
    """No textbook sources means nothing to build a grounded question from."""
    out = TutorRagService().quiz_reply("فارسی", [])
    assert out["grounding_status"] == "quiz_unavailable"
    assert out["quiz"] is None


def test_malformed_generated_question_is_rejected(monkeypatch):
    """Three options, or an answer index outside the options, would render an
    unanswerable question — better to say nothing than to show it."""
    import backend.app.services.tutor_rag_service as svc_mod
    monkeypatch.setattr(svc_mod, "generate_quiz", lambda payload: {
        "questions": [{"question": "؟", "options": ["الف", "ب", "ج"],
                       "correct_index": 9, "source_chunk_ids": []}]})
    out = TutorRagService().quiz_reply("فارسی", [{"chunk_id": "c1", "content": "متن"}])
    assert out["quiz"] is None
    assert out["grounding_status"] == "quiz_unavailable"


def test_quiz_reply_retrieves_fresh_from_topic_when_no_sources(monkeypatch):
    """A quiz asked after a direct/ungrounded answer has no previous book
    sources; it must search the book for the current topic instead of falling
    back to older, unrelated sources."""
    import backend.app.services.tutor_rag_service as svc_mod
    captured = {}

    def _fake_search(self, subject, queries, rerank_q, plan, text,
                     original_text, grade, field):
        captured.update(subject=subject, queries=queries, grade=grade)
        return ([{"payload": {
            "id": "fresh-1", "subject": subject, "book": "ریاضی ۱",
            "grade": "10", "chapter": "2", "section_title": "سرعت متوسط",
            "page_start": 40,
            "normalized_text": "سرعت متوسط برابر جابه‌جایی تقسیم بر زمان است."}}], "")

    def _fake_generate(payload):
        captured["chunks"] = payload["rag_context"]["chunks"]
        return {"questions": [{
            "question": "سرعت متوسط چگونه حساب می‌شود؟",
            "options": ["جابه‌جایی تقسیم بر زمان", "زمان تقسیم بر جابه‌جایی",
                        "جابه‌جایی ضرب در زمان", "زمان ضرب در شتاب"],
            "correct_index": 0,
            "explanation": "سرعت متوسط برابر جابه‌جایی تقسیم بر زمان است.",
            "difficulty": "medium", "source_chunk_ids": ["fresh-1"]}]}

    monkeypatch.setattr(TutorRagService, "_search", _fake_search)
    monkeypatch.setattr(svc_mod, "generate_quiz", _fake_generate)
    out = TutorRagService().quiz_reply(
        "ریاضی", [], topic="سرعت متوسط", grade="دهم", field="علوم تجربی")
    assert out["grounding_status"] == "quiz"
    assert out["quiz"]["question"] == "سرعت متوسط چگونه حساب می‌شود؟"
    assert captured["subject"] == "ریاضی"
    assert captured["chunks"][0]["chunk_id"] == "fresh-1"
    assert out["quiz"]["source_chunk_ids"] == ["fresh-1"]


def test_quiz_reply_without_sources_or_topic_asks_which_topic():
    out = TutorRagService().quiz_reply("فارسی", [])
    assert out["grounding_status"] == "quiz_unavailable"
    assert out["quiz"] is None
    assert "کدوم مبحث" in out["text"]
    assert "مرور کنیم" not in out["text"]


def test_quiz_reply_topic_without_book_source_says_so(monkeypatch):
    import backend.app.services.tutor_rag_service as svc_mod

    def _no_quiz(payload):
        pytest.fail("quiz generated without a book source")

    monkeypatch.setattr(svc_mod, "generate_quiz", _no_quiz)
    monkeypatch.setattr(TutorRagService, "_search", lambda self, *a, **k: ([], ""))
    out = TutorRagService().quiz_reply("ریاضی", [], topic="مبحث ناموجود کتاب")
    assert out["grounding_status"] == "quiz_unavailable"
    assert out["quiz"] is None
    assert "مبحث ناموجود کتاب" in out["text"]
    assert "مرور کنیم" not in out["text"]


def test_quiz_reply_generation_failure_has_its_own_message(monkeypatch):
    import backend.app.services.tutor_rag_service as svc_mod
    monkeypatch.setattr(svc_mod, "generate_quiz", lambda payload: {"questions": []})
    out = TutorRagService().quiz_reply("فارسی", [{"chunk_id": "c1", "content": "متن"}])
    assert out["grounding_status"] == "quiz_unavailable"
    assert "مرور کنیم" not in out["text"]
    assert "سؤال مطمئنی" in out["text"] or "نتوانستم" in out["text"]


def test_grading_is_pure_compute():
    quiz = {"options": ["مفعول", "نهاد", "متمم", "مضاف‌الیه"],
            "correct_index": 1, "explanation": "فاعل جمله است."}
    right = TutorRagService.grade_quiz(quiz, 1)
    wrong = TutorRagService.grade_quiz(quiz, 0)
    assert "درست است" in right and "فاعل جمله است." in right
    assert "نهاد" in wrong and "درست نبود" in wrong


# ---- readability: the answer must teach, not recite -------------------------
def test_facts_are_locked_to_sources_but_language_is_not():
    """The absolute «no outside knowledge» rule was read by the model as a ban on
    outside WORDS too, so it emitted glued-together chunk fragments. Facts stay
    locked; the language used to explain them must be free."""
    from ai.rag.retrieve import _answer_msgs
    hits = [{"payload": {"book": "ف", "grade": "12", "chapter": "1", "page_start": 1,
                         "id": "x", "normalized_text": "متن کتاب"}}]
    sys = _answer_msgs("q", hits, "student", "فارسی")[0]["content"]
    assert "هیچ واقعیتی از خودت نساز" in sys          # fabrication still banned
    assert "مثالِ روزمره" in sys                        # explanation language freed
    assert "از دانش بیرونی استفاده نکن" not in sys     # the blanket ban is gone


def test_answer_depth_changes_the_shape_not_just_the_prompt_text():
    """`answer_depth` used to be printed and ignored, so a one-line question got
    the same five-heading skeleton as a whole chapter."""
    from ai.rag.retrieve import _answer_msgs
    hits = [{"payload": {"book": "ف", "grade": "12", "chapter": "1", "page_start": 1,
                         "id": "x", "normalized_text": "متن"}}]

    def sys_for(depth):
        return _answer_msgs("q", hits, "student", "فارسی",
                            plan={"question_type": "conceptual",
                                  "answer_depth": depth})[0]["content"]

    assert "هیچ عنوان، بخش‌بندی و فهرستی نساز" in sys_for("brief")
    assert "هیچ عنوان، بخش‌بندی و فهرستی نساز" not in sys_for("deep")


def test_casual_register_is_read_as_a_request_for_a_short_answer():
    """«تشبیه چیه؟» and «تشبیه چیست؟» used to take the same path; the casual form
    is the clearest signal a beginner wants something simple."""
    from ai.rag.intent_router import _looks_casual
    assert _looks_casual("تشبیه چیه؟")
    assert _looks_casual("اسید یعنی چی؟")
    assert not _looks_casual("تشبیه چیست؟")
    # a long question that merely contains the marker is not a casual one-liner
    assert not _looks_casual(
        "لطفا مبحث آرایه های ادبی را از پایه و به صورت کامل توضیح بده که چیه")


def test_simplify_chip_is_allowed_to_invent_an_everyday_example():
    """The chip asks for «یک مثال روزمره» while the prompt it lands in used to
    forbid anything outside the history — so the button asked for exactly what
    the system refused to give."""
    from ai.rag.retrieve import _direct_msgs
    sys = _direct_msgs("ساده‌تر توضیح بده", "فارسی", [], {})[0]["content"]
    assert "مثال روزمره" in sys and "آزاد" in sys
    assert "واقعیت درسیِ تازه" in sys        # new FACTS are still refused


def test_simplify_instruction_reaches_the_grounded_path_too():
    """The «ساده‌تر توضیح بده» chip is classified `followup` by some models and
    `rag_question` by others. Measured: it took the grounded path and produced no
    everyday example, because the fix only covered the direct path."""
    from ai.rag.retrieve import _answer_msgs, _wants_simpler
    assert _wants_simpler("همین موضوع را خیلی ساده‌تر و با یک مثال روزمره توضیح بده")
    assert not _wants_simpler("نویسنده گلستان کیست")

    hits = [{"payload": {"book": "ف", "grade": "12", "chapter": "1", "page_start": 1,
                         "id": "x", "normalized_text": "متن"}}]
    sys = _answer_msgs("خیلی ساده‌تر توضیح بده", hits, "student", "فارسی")[0]["content"]
    assert "مثال از زندگی روزمره" in sys
    plain = _answer_msgs("نویسنده گلستان کیست", hits, "student", "فارسی")[0]["content"]
    assert "مثال از زندگی روزمره" not in plain


def test_generate_reply_places_the_figure_after_the_citing_paragraph(monkeypatch):
    import backend.app.services.tutor_rag_service as trs
    monkeypatch.setattr(trs, "_figure_manifest",
                        lambda: {"c1": {"path": "geometry_10/p79.png"}})
    monkeypatch.setattr(trs, "_figure_descriptions", lambda: {})
    monkeypatch.setattr(retrieve_mod, "chat",
                        lambda messages, *a, **k: "اسید ترش‌مزه است [منبع ۱].\n\nپایان.")
    store = FakeStore([_chunk("c1", "شیمی", "اسید ترش‌مزه است.")])
    out = TutorRagService(store=store).generate_reply("شیمی", "اسید چیست؟")
    assert out["text"].index("p79.png") < out["text"].index("پایان")


def test_a_withheld_answer_gets_no_figure(monkeypatch):
    import backend.app.services.tutor_rag_service as trs
    monkeypatch.setattr(trs, "_figure_manifest",
                        lambda: {"c1": {"path": "geometry_10/p79.png"}})
    monkeypatch.setattr(trs, "_figure_descriptions", lambda: {})
    monkeypatch.setattr(retrieve_mod, "chat", lambda messages, *a, **k: "بدون هیچ ارجاعی.")
    store = FakeStore([_chunk("c1", "شیمی", "اسید ترش‌مزه است.")])
    out = TutorRagService(store=store).generate_reply("شیمی", "اسید چیست؟")
    assert "p79.png" not in out["text"]
