"""The query normalizer's LLM call must stay bounded for long image readings."""
from ai.rag import query_normalizer as qn


def test_long_question_is_truncated_before_the_llm_call(monkeypatch):
    seen = {}

    def fake_chat(messages, **kwargs):
        seen["messages"] = messages
        seen["kwargs"] = kwargs
        return '{"corrected_query": "کوتاه"}'

    monkeypatch.setattr(qn, "chat", fake_chat)
    qn.normalize_query("سوال " + "ب" * 1500 + "UNIQUE_TAIL", subject="شیمی")
    user = seen["messages"][-1]["content"]
    assert "UNIQUE_TAIL" not in user
    assert seen["kwargs"]["max_tokens"] >= 700
