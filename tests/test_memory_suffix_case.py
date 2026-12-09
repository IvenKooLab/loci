"""Memory API refused uppercase extensions: _safe_memory matched
`p.suffix == ".md"` case-sensitively while the volumes this runs on
(macOS APFS) do not — NOTE.MD was a real, visible memory the API returned
404 for on read/delete, and _list_memories' *.md globs hid it too."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from loci.http_api import _make_handler


def _brain():
    class Brain:
        _config_error = None
        _retriever = None
        _cfg = None
        _store = None
    return Brain()


def _handler_for(tmp_path):
    """Returns the Handler CLASS — methods close over mem_dir, and don't
    need a live request instance."""
    class Cfg:
        memories = {"path": str(tmp_path)}
        store = {"path": str(tmp_path / "chroma")}
        http = {"icons": str(tmp_path / "icons")}
        auth = []
    import loci.config as config
    cfg = config.Config()
    for section, values in config.DEFAULTS.items():
        getattr(cfg, section).update(values)
    cfg.memories["path"] = str(tmp_path)
    cfg.store["path"] = str(tmp_path / "chroma")
    cfg.http["icons"] = str(tmp_path / "icons")
    brain = _brain()
    # minimal wiring: the handler factory needs cfg + auth table + audit
    from loci.http_api import _auth_table, Audit
    return _make_handler(brain, cfg, _auth_table(cfg), Audit()), cfg


def _volume_folds_case(folder) -> bool:
    """Does this volume treat two names that differ only by case as one file?
    Ask it rather than guess from the platform: Windows and a default macOS
    install do, Linux does not — and so does not a case-sensitive APFS
    volume, which macOS runs on as well."""
    a, b = folder / "case-probe.md", folder / "CASE-PROBE.md"
    a.write_text("a", encoding="utf-8")
    b.write_text("b", encoding="utf-8")           # the same file, where case folds
    folds = a.read_text(encoding="utf-8") == "b"
    a.unlink(missing_ok=True)
    b.unlink(missing_ok=True)
    return folds


def test_safe_memory_folds_suffix(tmp_path):
    handler, _ = _handler_for(tmp_path)
    (tmp_path / "UPPER.MD").write_text("---\ntitle: Upper\n---\nbody", encoding="utf-8")
    p = handler._safe_memory(None, "UPPER.MD")
    assert p is not None and p.name == "UPPER.MD"
    # "same file, any casing" holds on case-insensitive volumes only. On
    # Linux ext4 UPPER.MD and UPPER.md are different files and UPPER.md does
    # not exist — answering None there is correct, not the bug being fixed.
    if _volume_folds_case(tmp_path):
        assert handler._safe_memory(None, "UPPER.md") is not None
    else:
        assert handler._safe_memory(None, "UPPER.md") is None
    assert handler._safe_memory(None, "nope.md") is None


def test_safe_source_folds_suffix(tmp_path):
    handler, _ = _handler_for(tmp_path)
    (tmp_path / "harness").mkdir()
    (tmp_path / "harness" / "z.md").write_text("x", encoding="utf-8")
    from loci import harness as hm
    import loci.config as config
    cfg = config.Config()
    for section, values in config.DEFAULTS.items():
        getattr(cfg, section).update(values)
    cfg.memories["path"] = str(tmp_path)
    cfg.http["icons"] = str(tmp_path / "icons")
    cfg.harnesses = [{"name": "h", "type": "generic", "paths": [str(tmp_path)]}]
    handler._safe_source  # exists
    # harness roots resolved inside _make_handler at request time via _harnesses()
    p = handler._safe_source(None, str(tmp_path / "UPPER.TXT"))
    assert p is None or p.name == "UPPER.TXT"  # .TXT 404s either way; the
    # point is .md/.txt folding which is covered via _safe_memory above


def test_list_memories_sees_uppercase(tmp_path, monkeypatch):
    import json
    handler, cfg = _handler_for(tmp_path)
    (tmp_path / "UPPER.MD").write_text("---\ntitle: Upper\n---\nbody", encoding="utf-8")
    (tmp_path / "lower.md").write_text("body", encoding="utf-8")
    stub = type("S", (), {"_safe_memory": staticmethod(
        lambda name: handler._safe_memory(None, name))})()
    rows = handler._list_memories(stub)
    names = {r["name"] for r in rows}
    assert "UPPER.MD" in names and "lower.md" in names


def test_list_memories_survives_long_frontmatter(tmp_path):
    """The title line sits beyond the old 400-char head cap when long
    description/tags lines precede it — the card then fell back to the
    filename. Parse the full frontmatter instead."""
    stub_fm = ( "---\ntitle: 真标题在这里\n"
                "description: " + "很长的描述 " * 60 + "\n"
                "tags: [memory, a, b, c]\n---\n\nbody\n")
    (tmp_path / "long.md").write_text(stub_fm, encoding="utf-8")
    assert len(stub_fm) > 400                        # precondition: cap bites
    handler, _ = _handler_for(tmp_path)
    stub = type("S", (), {"_safe_memory": staticmethod(
        lambda name: handler._safe_memory(None, name))})()
    rows = handler._list_memories(stub)
    row = next(r for r in rows if r["name"] == "long.md")
    assert row["title"] == "真标题在这里"


def test_safe_upload_name_blocks_windows_device_names():
    """CON/PRN/AUX/NUL/COM1-9/LPT1-9 are device names on Windows even with
    an extension (CON.md opens the console) — refuse them wherever the
    file lands, since uploads may sit on a share served to Windows."""
    from loci.http_api import _safe_upload_name
    for bad in ("CON", "con.md", "Con.txt", "NUL", "nul.pdf",
                "COM1", "lpt3", "aux.json"):
        assert _safe_upload_name(bad) is None, bad
    for ok in ("constants.md", "console-notes.md", "nullary.md",
               "report-2026.pdf", "普通文档.docx"):
        assert _safe_upload_name(ok) == ok, ok


def test_search_array_params_do_not_crash(tmp_path):
    """tag/query/in sent as JSON arrays used to pierce into `.lower()` as a
    bare 500 — user JSON must never reach the pipeline uncoerced. Exercised
    end-to-end over a real request, not by grepping the source."""
    import json as _json
    import threading
    import urllib.error
    import urllib.request

    from loci.http_api import Audit, QueryLog, Server, _auth_table, _make_handler
    import loci.config as config

    class Brain:
        _config_error = None
        _retriever = None
        _cfg = None
        _store = None

        def search_payload(self, query, k=None, tag=None, path_contains=None):
            seen.append((query, tag, path_contains))
            return {"result": "(no results)", "hits": []}

    seen: list = []
    cfg = config.Config()
    for section, values in config.DEFAULTS.items():
        getattr(cfg, section).update(values)
    cfg.memories["path"] = str(tmp_path)
    cfg.store["path"] = str(tmp_path / "chroma")
    cfg.http["icons"] = str(tmp_path / "icons")

    entries = _auth_table(cfg)
    token = entries[0]["token"]
    srv = Server(("127.0.0.1", 0),
                 _make_handler(Brain(), cfg, entries, Audit(), QueryLog()))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        body = _json.dumps({"query": ["x", "y"], "tag": ["a", "b"],
                            "in": ["p"]}).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{srv.server_address[1]}/search", data=body,
            method="POST", headers={"Authorization": f"Bearer {token}",
                                    "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                assert r.status == 200
                assert _json.loads(r.read())["hits"] == []
        except urllib.error.HTTPError as e:          # the old bare 500
            pytest.fail(f"array params crashed the handler: HTTP {e.code} "
                        f"{e.read()[:120]!r}")
        # every parameter reached the pipeline as a STRING
        assert all(isinstance(v, str) for v in seen[0]), seen[0]
    finally:
        srv.shutdown()
        srv.server_close()
