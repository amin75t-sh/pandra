#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""get_store() must build one long-lived ChromaStore per collection per process.

Regression guard for the ChromaDB SharedSystemClient poisoning: constructing a
fresh PersistentClient per request (then letting it be GC'd) drove Chroma's
class-level refcount to zero and evicted the shared system mid-flight under the
API threadpool, crashing lesson generation with KeyError / "RustBindingsAPI has
no attribute 'bindings'". Caching pins one store per collection so that can't
happen. We stub ChromaStore so the test needs no real vector data.
"""
import threading
import ai.index.vector_store as vs


def _install_counting_stub(monkeypatch):
    calls = {"n": 0}

    class _StubStore:
        def __init__(self, collection=vs.COLLECTION, **kw):
            calls["n"] += 1
            self.collection = collection

    monkeypatch.setattr(vs, "ChromaStore", _StubStore)
    monkeypatch.setattr(vs, "_STORE_CACHE", {})   # isolate from other tests
    return calls


def test_get_store_caches_per_collection(monkeypatch):
    calls = _install_counting_stub(monkeypatch)
    a1 = vs.get_store("chemistry_books")
    a2 = vs.get_store("chemistry_books")
    b1 = vs.get_store("math_books")
    assert a1 is a2                       # same instance reused
    assert b1 is not a1                   # different collection -> different store
    assert calls["n"] == 2               # constructed once per distinct collection


def test_get_store_is_thread_safe_single_construction(monkeypatch):
    calls = _install_counting_stub(monkeypatch)
    results = []
    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()                    # maximize contention on first construction
        results.append(vs.get_store("farsi_books"))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert calls["n"] == 1                # exactly one construction despite 8 racers
    assert all(r is results[0] for r in results)
