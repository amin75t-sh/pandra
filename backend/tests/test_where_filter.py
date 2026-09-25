#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RAG-011: the lexical channel must read a metadata filter exactly as Chroma does.

BM25 used to test `payload.get(key) == value` for each top-level key. A compound
filter — `{"$and": [...]}` or `{"grade": {"$in": [...]}}` — then matched nothing,
so adding the grade scope (RAG-003) would have silently switched the lexical
channel off while the dense channel went on working.
"""
import pytest

from ai.rag.where import matches

P = {"subject": "شیمی", "grade": "11", "chapter": "2", "is_official": True}


@pytest.mark.parametrize("where, expected", [
    (None, True),
    ({}, True),
    ({"subject": "شیمی"}, True),
    ({"subject": "فیزیک"}, False),
    ({"subject": "شیمی", "grade": "11"}, True),          # implicit AND
    ({"subject": "شیمی", "grade": "12"}, False),
    ({"grade": {"$eq": "11"}}, True),
    ({"grade": {"$ne": "11"}}, False),
    ({"grade": {"$in": ["10", "11"]}}, True),
    ({"grade": {"$in": ["12"]}}, False),
    ({"grade": {"$nin": ["12"]}}, True),
    ({"$and": [{"subject": "شیمی"}, {"grade": {"$in": ["10", "11"]}}]}, True),
    ({"$and": [{"subject": "شیمی"}, {"grade": {"$in": ["10"]}}]}, False),
    ({"$or": [{"grade": "10"}, {"chapter": "2"}]}, True),
    ({"$or": [{"grade": "10"}, {"chapter": "9"}]}, False),
    ({"$and": [{"$and": [{"subject": "شیمی"}, {"grade": "11"}]}, {"chapter": "2"}]}, True),
    ({"is_official": True}, True),
    ({"missing_key": "x"}, False),
])
def test_matches_like_chroma(where, expected):
    assert matches(P, where) is expected


def test_an_unknown_operator_fails_loudly():
    """A silent False here is exactly the bug being fixed."""
    with pytest.raises(ValueError):
        matches(P, {"grade": {"$gte": "10"}})


def test_bm25_search_honours_a_compound_filter():
    from ai.rag.lexical import BM25Index

    payloads = [
        {"id": "a", "grade": "10", "subject": "شیمی", "normalized_text": "مول و جرم مولی " * 5},
        {"id": "b", "grade": "11", "subject": "شیمی", "normalized_text": "مول در محلول " * 5},
        {"id": "c", "grade": "12", "subject": "شیمی", "normalized_text": "مول و تعادل " * 5},
    ]
    idx = BM25Index(payloads)
    where = {"$and": [{"subject": "شیمی"}, {"grade": {"$in": ["10", "11"]}}]}
    ids = {h["payload"]["id"] for h in idx.search("مول", k=10, where=where)}
    assert ids == {"a", "b"}
