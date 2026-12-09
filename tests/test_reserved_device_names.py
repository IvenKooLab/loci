"""loci names files after user input, and Windows answers some of those names
with a device: `loci wiki con` wrote con.md — the console there, not a file —
and a state type `aux` tried to `mkdir aux`, which fails outright. Uploads
already refuse such names (they are the caller's own file names); for names
loci generates the record must still exist, so the stem is spelled creatable.
"""
from __future__ import annotations

from pathlib import Path

from loci import fsutil, state
from loci.wiki import write_wiki_page

DEVICES = ["CON", "aux", "nul", "Prn", "com1", "LPT9", "com¹"]


class Cfg:
    def __init__(self, root):
        self.wiki = {"path": str(root / "wiki")}
        self.memories = {"path": str(root / "memories")}
        self.state = {"path": str(root / "state")}


def test_device_stems_are_recognised_by_their_first_dot():
    assert fsutil.is_device_stem("CON") and fsutil.is_device_stem("con.md")
    assert fsutil.is_device_stem("aux.tar.gz") and fsutil.is_device_stem("nul ")
    assert not fsutil.is_device_stem("console") and not fsutil.is_device_stem("con-x")
    assert not fsutil.is_device_stem("com10") and not fsutil.is_device_stem("com1x")
    assert fsutil.device_safe("con") == "con+"
    assert fsutil.device_safe("aux.json") == "aux+.json"   # the stem before the dot
    assert fsutil.device_safe("constants") == "constants"  # ordinary names untouched


def test_wiki_pages_never_land_on_a_device(tmp_path):
    cfg = Cfg(tmp_path)
    for topic in DEVICES:
        page = write_wiki_page(cfg, topic, "body", [])
        assert not fsutil.is_device_stem(page.name), page.name
        assert page.is_file()                     # really written, on this volume
        assert f"topic: {topic}" in page.read_text(encoding="utf-8")
    assert write_wiki_page(cfg, "console ports", "body", []).name == "console-ports.md"


def test_state_records_never_land_on_a_device(tmp_path):
    cfg = Cfg(tmp_path)
    for word in DEVICES + ["con.txt"]:            # type AND key, with and without a dot
        path = Path(state.save(cfg, word, word, {"v": 1}))
        assert not fsutil.is_device_stem(path.name), path.name
        assert not fsutil.is_device_stem(path.parent.name), path.parent.name
        assert state.get(cfg, word, word) == {"v": 1}
        assert state.delete(cfg, word, word) is True


def test_a_device_named_key_never_meets_another_key(tmp_path):
    """No second key may produce the name a device-named key is spelled to.

    `+` is not a character a key segment keeps, so no OTHER key can end up
    called `con+` — unlike a `-x` suffix, which the key `con-x` owns already.
    (That is also why a key WRITTEN `con+` is not a second key: the slug
    drops the `+`, as it drops `/`; `aux+.json` and `aux-.json` are one key
    for the same reason.) Every key below must read back its own record —
    two sharing a file would leave one clobbered."""
    cfg = Cfg(tmp_path)
    keys = DEVICES + ["con-x", "aux-x", "nul-x", "conx", "console",
                      "aux.json", "aux-.json", "aux.json-x"]
    for key in keys:
        state.save(cfg, "task", key, {"v": key})
    for key in keys:
        assert state.get(cfg, "task", key) == {"v": key}, key
    assert len(state.list_records(cfg)) == len(keys)


def test_a_key_written_with_the_marker_is_the_device_named_key(tmp_path):
    cfg = Cfg(tmp_path)
    state.save(cfg, "task", "con", {"v": "device"})
    state.save(cfg, "task", "con+", {"v": "same key, later write"})
    assert state.get(cfg, "task", "con") == {"v": "same key, later write"}
    assert len(state.list_records(cfg)) == 1


def test_harness_summaries_never_land_on_a_device(tmp_path):
    from loci import harness
    cfg = Cfg(tmp_path)
    for word in DEVICES:
        h = harness.Harness(word, "generic", "x")
        path = harness.summary_path(cfg, h)
        assert not fsutil.is_device_stem(path.name), path.name
        assert path.parent.name == "harness"
    assert harness.summary_path(cfg, harness.Harness("zcode", "zcode", "x")).name == "zcode.md"
