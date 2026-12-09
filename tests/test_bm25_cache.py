"""The BM25 index cache must never change a result, only skip the rebuild.

Building BM25 is O(corpus) and used to run on every query. The cache is keyed
on (store, in-process write counter, content fingerprint, tokenizer), so these
tests are about *invalidation*: a stale index would silently re-rank results,
which is worse than the milliseconds it saves.
"""
from __future__ import annotations

from loci import bm25_cache
from loci.bm25 import BM25
from loci.bm25_cache import BM25Cache
from loci.tokenizers import get_tokenizer

IDS = ["a.md::0", "a.md::1", "b.md::0"]
DOCS = ["alpha beta gamma", "检索 与 向量", "delta alpha epsilon"]
PATH = "/tmp/loci-cache-test/db"


def test_reuses_while_the_corpus_is_unchanged():
    cache = BM25Cache()
    first = cache.get(PATH, IDS, DOCS, "default")
    second = cache.get(PATH, IDS, DOCS, "default")
    assert first is second


def test_respects_the_tokenizer():
    cache = BM25Cache()
    assert cache.get(PATH, IDS, DOCS, "default") is not \
        cache.get(PATH, IDS, DOCS, "cjk_bigram")


def test_a_write_in_this_process_invalidates():
    cache = BM25Cache()
    before = cache.get(PATH, IDS, DOCS, "default")
    bm25_cache.bump(PATH)
    assert cache.get(PATH, IDS, DOCS, "default") is not before


def test_a_different_corpus_invalidates():
    cache = BM25Cache()
    before = cache.get(PATH, IDS, DOCS, "default")
    assert cache.get(PATH, IDS[:2], DOCS[:2], "default") is not before


def test_a_same_size_swap_changes_the_fingerprint():
    swapped = ["a.md::0", "a.md::9", "b.md::0"]      # same count, new tail
    assert BM25Cache.fingerprint(IDS) != BM25Cache.fingerprint(swapped)


def test_cached_scores_equal_a_fresh_build():
    cached = BM25Cache().get(PATH, IDS, DOCS, "cjk_bigram")
    fresh = BM25(dict(zip(IDS, DOCS)),
                 tokenizer=get_tokenizer("cjk_bigram"))
    assert cached.score("检索") == fresh.score("检索")


def test_stores_with_the_same_path_share_the_counter():
    # a second Store on the same directory must see the first one's writes
    cache = BM25Cache()
    before = cache.get(PATH, IDS, DOCS, "default")
    bm25_cache.bump(PATH + "/")                      # trailing slash, same dir
    assert cache.get(PATH, IDS, DOCS, "default") is not before


def test_two_threads_that_miss_at_once_each_get_the_index_built_for_their_key():
    # The index and its key were stored in two steps. A thread asking for one
    # corpus could store its index, lose the processor before storing the
    # key, and let another thread store a different index with its own key:
    # it then stored its key over that one and returned the other index —
    # built for texts it never asked for — and kept serving it for its key.
    # Nothing reaches this today (the server serializes retriever calls), so
    # it is pinned here rather than left for the first caller that does not.
    import sys
    import threading

    built = [False]              # the first thread's index is constructed
    first_stored = threading.Event()   # …and handed to the cache
    other_stored = threading.Event()

    class Index:
        def __init__(self, corpus, tokenizer):
            self.corpus = dict(corpus)
            if corpus.get("/a.md") == "alpha":
                built[0] = True

    real_bm25 = bm25_cache.BM25
    bm25_cache.BM25 = Index
    try:
        cache = BM25Cache()
        got = {}

        def pause_once_stored(frame, event, arg):
            # the first line the cache runs after it holds the first thread's
            # index — right before it stores the key that goes with it
            if (event == "line" and frame.f_code is BM25Cache.get.__code__
                    and built[0] and not first_stored.is_set()):
                first_stored.set()
                assert other_stored.wait(timeout=5)
            return pause_once_stored

        def first():
            sys.settrace(pause_once_stored)
            try:
                got["a"] = cache.get(PATH, ["/a.md"], ["alpha"], "default")
            finally:
                sys.settrace(None)

        thread = threading.Thread(target=first)
        thread.start()
        assert first_stored.wait(timeout=5)
        got["b"] = cache.get(PATH, ["/b.md"], ["beta"], "default")
        other_stored.set()
        thread.join()

        assert got["a"].corpus == {"/a.md": "alpha"}
        assert got["b"].corpus == {"/b.md": "beta"}
        # …and what the cache keeps under a key is the index built for that key
        again = cache.get(PATH, ["/a.md"], ["alpha"], "default")
        assert again.corpus == {"/a.md": "alpha"}
    finally:
        bm25_cache.BM25 = real_bm25
