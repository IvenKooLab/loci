"""Asking what was true at a given instant, through the real index."""
from __future__ import annotations

from pathlib import Path

import pytest

from conftest import FakeEmbedder, make_cfg
from loci import cli, timeline as tl
from loci.store import Store


def note(root, name, text, **front):
    lines = "".join(f"{k}: {v}\n" for k, v in front.items())
    path = root / name
    path.write_text(f"---\n{lines}---\n# {name}\n\n{text}\n" if front else f"# {name}\n\n{text}\n",
                    encoding="utf-8")
    return str(path)


@pytest.fixture
def index(tmp_path, monkeypatch):
    src, mem = tmp_path / "notes", tmp_path / "memories"
    src.mkdir(); mem.mkdir()
    cfg = make_cfg(tmp_path, [{"path": str(src)}])
    cfg.memories["path"] = str(mem)
    embedder = FakeEmbedder()
    store = Store(cfg.store["path"])
    monkeypatch.setattr(cli, "build", lambda c: (embedder, store))
    cli.cmd_ingest(cfg)
    retriever = cli.make_retriever(cfg, embedder, store)

    def add(path):
        cli.cmd_ingest(cfg)
        return retriever
    return cfg, retriever, src, mem, add


def top(retriever, query, **kw):
    hits = retriever.search(query, k=kw.pop("k", 1), **kw)
    return hits[0]["text"] if hits else ""


def test_the_value_that_was_true_then_is_the_one_returned(index):
    cfg, r, src, mem, add = index
    a = note(src, "db-old.md", "Aurora 默认使用 PostgreSQL 作为数据库。",
             scope="Aurora", subject="Aurora", predicate="database", value="PostgreSQL")
    b = note(src, "db-new.md", "从 4 月 1 日起，Aurora 默认改用 SQLite 作为数据库。",
             scope="Aurora", subject="Aurora", predicate="database", value="SQLite",
             effective="2026-04-01", supersedes=a)
    r = add(b)
    march = "2026-03-15T00:00:00+00:00"
    may = "2026-05-15T00:00:00+00:00"
    assert "PostgreSQL" in top(r, "Aurora 默认使用什么数据库", as_of=march)
    assert "SQLite" in top(r, "Aurora 默认使用什么数据库", as_of=may)
    assert "SQLite" in top(r, "Aurora 默认使用什么数据库")            # today is after April


def test_an_old_value_that_matches_the_words_better_still_loses_at_k_1(index):
    """The failure this exists for: the question repeats the OLD wording, so
    the old note is the closest match. Filtering it after taking the top one
    left nothing. The valid note has to be found instead."""
    cfg, r, src, mem, add = index
    a = note(src, "old.md", "Aurora 默认使用 PostgreSQL 作为数据库", scope="Aurora",
             subject="Aurora", predicate="database", value="PostgreSQL")
    b = note(src, "new.md", "数据库换掉了", scope="Aurora", subject="Aurora",
             predicate="database", value="SQLite", effective="2026-04-01", supersedes=a)
    r = add(b)
    hits = r.search("Aurora 默认使用 PostgreSQL 作为数据库", k=1,
                    as_of="2026-05-15T00:00:00+00:00", scope="Aurora")
    assert len(hits) == 1 and "数据库换掉了" in hits[0]["text"]
    assert hits[0]["validity"] == "valid"


def test_another_project_s_fact_is_not_returned_for_this_one(index):
    cfg, r, src, mem, add = index
    note(src, "aurora.md", "Aurora 的数据库是 PostgreSQL", scope="Aurora", subject="Aurora",
         predicate="database", value="PostgreSQL")
    b = note(src, "borealis.md", "Borealis 的数据库是 MySQL", scope="Borealis",
             subject="Borealis", predicate="database", value="MySQL")
    r = add(b)
    hits = r.search("项目的数据库是什么", k=5, scope="Aurora")
    assert hits and all("Borealis" not in h["text"] for h in hits)
    assert any("Borealis" in h["text"] for h in r.search("项目的数据库是什么", k=5))


def test_a_temporary_override_applies_only_while_it_lasts(index):
    cfg, r, src, mem, add = index
    base = note(src, "base.md", "Aurora 的数据库是 PostgreSQL", scope="Aurora",
                subject="Aurora", predicate="database", value="PostgreSQL")
    temp = note(src, "temp.md", "四月迁移期间 Aurora 的数据库临时是 MySQL", scope="Aurora",
                subject="Aurora", predicate="database", value="MySQL", effective="2026-04-01",
                expires_at="2026-05-01", override="true")
    r = add(temp)
    assert "MySQL" in top(r, "Aurora 的数据库", as_of="2026-04-15T00:00:00+00:00")
    assert "PostgreSQL" in top(r, "Aurora 的数据库", as_of="2026-05-15T00:00:00+00:00")


def test_history_includes_expired_notes_only_in_the_requested_project(index):
    _, _, src, _, add = index
    old = note(src, "old.md", "database rule", scope="Aurora", expires_at="2025-01-01")
    note(src, "other.md", "database rule", scope="Borealis")
    hits = add(None).search("database", scope="Aurora", as_of="2026-05-01",
                            include_history=True)
    assert [(h["source"], h["validity"]) for h in hits] == [(old, "expired")]


def test_backfill_respects_all_search_filters(index):
    _, _, src, _, add = index
    note(src, "aurora.md", "database rule", scope="Aurora", tags="[storage]")
    r = add(None)
    for filters in ({"tag": "rag"}, {"path_contains": "not-here"},
                    {"exact": "missing"}, {"since": 10**12}):
        assert r.search("database", k=1, scope="Aurora", **filters) == []


def test_backfill_reuses_one_ranking_and_keeps_its_order(index, monkeypatch):
    _, r, src, _, _ = index
    path = note(src, "rule.md", "database", scope="Aurora")
    ids = [str(i) for i in range(8)]
    reads, batches = [], []

    def all_chunks():
        reads.append(True)
        return ids, ["database"] * len(ids)

    def get_many(batch):
        batches.append(batch)
        # The store returned hits out of order and chunk 5 disappeared.
        return [dict(id=i, source=path, text="database",
                     tags="storage" if int(i) >= 5 else "other")
                for i in reversed(batch) if i != "5"]

    monkeypatch.setattr(r.store, "query", lambda *args: [])
    monkeypatch.setattr(r.store, "all_chunks", all_chunks)
    monkeypatch.setattr(r.store, "get_many", get_many)
    hits = r.search("database", k=1, tag="storage", scope="Aurora")
    assert [h["id"] for h in hits] == ["6"]
    assert len(reads) == 1
    assert batches == [ids[:4], ids[4:]]


def test_an_ordinary_document_is_untouched_by_all_of_this(index):
    cfg, r, src, mem, add = index
    note(src, "plain.md", "普通文档没有有效期字段")
    r = add(None)
    # nothing in the instance carries a lifecycle field: the search is exactly
    # the one it was before any of this existed
    hits = r.search("普通文档", k=1, as_of="2020-01-01T00:00:00+00:00")
    assert hits and "普通文档" in hits[0]["text"] and "validity" not in hits[0]


def test_an_edit_is_seen_on_the_next_search_without_a_restart(index):
    cfg, r, src, mem, add = index
    a = note(src, "a.md", "Aurora 的数据库是 PostgreSQL", scope="Aurora", subject="Aurora",
             predicate="database", value="PostgreSQL")
    r = add(a)
    assert "PostgreSQL" in top(r, "Aurora 的数据库", scope="Aurora")
    # corrected on disk, with a link to what it replaces
    b = note(src, "b.md", "Aurora 的数据库改用 SQLite", scope="Aurora", subject="Aurora",
             predicate="database", value="SQLite", supersedes=a)
    r = add(b)
    assert "SQLite" in top(r, "Aurora 的数据库", scope="Aurora")


def test_as_of_must_be_a_real_date(index):
    cfg, r, *_ = index
    with pytest.raises(ValueError):
        r.search("x", as_of="the other day")


def test_a_retriever_without_notes_cannot_answer_as_of(tmp_path):
    from loci.retriever import Retriever
    from loci.store import Store
    r = Retriever(FakeEmbedder(), Store(str(tmp_path / "db")), 5)
    with pytest.raises(ValueError, match="timeline"):
        r.search("x", as_of="2026-01-01")


def test_a_symlinked_root_does_not_make_every_note_look_untracked(index):
    """On macOS /var -> /private/var. An index resolves paths while a Timeline
    may hold the unresolved path; comparing them as strings disabled every
    validity rule and returned not-yet/expired facts as current."""
    cfg, r, src, mem, add = index
    note(src, "db.md", "Aurora 用 PostgreSQL", scope="Aurora", subject="Aurora",
         predicate="database", value="PostgreSQL")
    note(src, "db2.md", "从 4 月 1 日起 Aurora 改用 SQLite", scope="Aurora",
         subject="Aurora", predicate="database", value="SQLite", effective="2026-04-01")
    link = tmp_link = cfg.store["path"]
    r = add(None)
    alias = Path(str(src) + "-alias")
    try:
        alias.symlink_to(src, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    from loci.timeline import Timeline
    from datetime import timezone
    recs = Timeline([str(alias)], tz=timezone.utc).records()
    path = r._canon(str(src / "db.md"))
    assert any(rec.path == path for rec in recs)
    hits = r.search("Aurora 的数据库", k=1, as_of="2026-03-15T00:00:00+00:00",
                    scope="Aurora")
    assert hits and hits[0]["validity"] == "valid" and "PostgreSQL" in hits[0]["text"]
