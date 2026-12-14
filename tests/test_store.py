import threading
import time

from loci import store as store_module
from loci.store import Store, release_client


def make_chunks(n):
    return [{"text": f"chunk {i} text", "section": f"S{i}"} for i in range(n)]


def make_vectors(n, dim=8):
    return [[float(i)] * dim for i in range(n)]


def test_upsert_and_count(tmp_path):
    store = Store(str(tmp_path / "db"))
    store.upsert_chunks(make_chunks(3), make_vectors(3), "/f.md", "h1")
    assert store.count() == 3


def test_reupsert_replaces_old_chunks(tmp_path):
    store = Store(str(tmp_path / "db"))
    store.upsert_chunks(make_chunks(3), make_vectors(3), "/f.md", "h1")
    store.upsert_chunks(make_chunks(2), make_vectors(2), "/f.md", "h2")
    assert store.count() == 2
    assert store.indexed_hash("/f.md") == "h2"


def test_indexed_hash_missing_file(tmp_path):
    store = Store(str(tmp_path / "db"))
    assert store.indexed_hash("/never.md") is None


def test_query_returns_breadcrumbs_and_tags(tmp_path):
    store = Store(str(tmp_path / "db"))
    store.upsert_chunks([{"text": "findme alpha", "section": "A > B"}],
                        make_vectors(1), "/f.md", "h", tags="rag,notes")
    hit = store.query(make_vectors(1)[0], 5)[0]
    assert hit["section"] == "A > B"
    assert hit["tags"] == "rag,notes"
    assert hit["source"] == "/f.md"


def test_all_chunks_and_get_many(tmp_path):
    store = Store(str(tmp_path / "db"))
    store.upsert_chunks(make_chunks(2), make_vectors(2), "/f.md", "h")
    ids, docs = store.all_chunks()
    assert len(ids) == len(docs) == 2
    got = store.get_many(ids[:1])
    assert got[0]["id"] == ids[0]
    assert got[0]["section"].startswith("S")


def test_delete_file(tmp_path):
    store = Store(str(tmp_path / "db"))
    store.upsert_chunks(make_chunks(2), make_vectors(2), "/f.md", "h")
    store.delete_file("/f.md")
    assert store.count() == 0


def test_prune_removes_only_gone_files(tmp_path):
    store = Store(str(tmp_path / "db"))
    store.upsert_chunks(make_chunks(2), make_vectors(2), "/keep.md", "h")
    store.upsert_chunks(make_chunks(2), make_vectors(2), "/gone.md", "h")
    removed = store.prune(keep={"/keep.md"})
    assert removed == ["/gone.md"]
    assert store.count() == 2
    assert store.list_sources() == {"/keep.md"}


def test_the_later_of_two_writes_to_one_file_is_the_one_indexed(tmp_path):
    # A write is a delete and then an add, and the two were not one step. Two
    # threads indexing the same file — an edit arriving while the one before
    # it is still being indexed — both deleted before either added, and
    # Chroma keeps the first of two chunks that share an id without a word:
    # the later text never reached the index, and nothing said so.
    store = Store(str(tmp_path / "db"))

    class SlowAdd:
        """The collection, with the gap between a delete and its add widened."""

        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def add(self, *args, **kwargs):
            time.sleep(0.2)
            return self._inner.add(*args, **kwargs)

    store.collection = SlowAdd(store.collection)
    errors = []

    def write(text):
        try:
            store.upsert_chunks([{"text": text, "section": ""}],
                                make_vectors(1), "/f.md", text)
        except Exception as e:  # reported by the assertion below
            errors.append(e)

    earlier = threading.Thread(target=write, args=("the earlier draft",))
    earlier.start()
    time.sleep(0.05)                    # it is between its delete and its add
    write("the later draft")
    earlier.join()
    assert not errors

    stored = store.collection.get(where={"source": "/f.md"}, include=["documents"])
    assert stored["documents"] == ["the later draft"]
    assert store.indexed_hash("/f.md") == "the later draft"


def test_a_released_client_is_not_the_one_the_next_store_gets(tmp_path):
    # One client per index, process-wide — a pipeline rebuilt after its client
    # went stale was handed that same client back. Releasing it is what makes
    # the next Store on the index open another.
    path = str(tmp_path / "db")
    first = Store(path)
    assert Store(path).client is first.client
    release_client(path)
    second = Store(path)
    assert second.client is not first.client
    assert second.count() == 0
    release_client(path)                # nothing cached: harmless
    release_client(str(tmp_path / "never-opened"))


def test_one_process_at_a_time_opens_an_index(tmp_path):
    # Chroma's initialisation of a directory races itself across processes:
    # two tools' servers opening a fresh instance together, one in ten tries
    # came away with "database is locked". The open waits for the one before it.
    path = str(tmp_path / "db")
    key = str(store_module.Path(path).resolve())
    opened = threading.Event()
    with store_module._one_opener_at_a_time(key + ".lock"):
        opener = threading.Thread(target=lambda: (store_module._client_for(path), opened.set()))
        opener.start()
        assert not opened.wait(0.5), "opened while another opener held the lock"
    opener.join(timeout=60)
    assert opened.is_set() and not opener.is_alive()
    assert Store(path).count() == 0
    with store_module._one_opener_at_a_time("no-such-dir/none.lock"):   # best effort
        pass
