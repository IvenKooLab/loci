"""State tools answered from an empty Config until something else loaded it.

`_state_cfg` returned `self._cfg`, or a bare `Config()` when that was still
None — and nothing had loaded the config when a state tool was the FIRST call
of a session, because state tools skip `_ensure()`. The bare Config has blank
sections and no LOCI_HOME anchoring: `brain_state_save` wrote to `<cwd>/state`,
answered "saved", and the next `brain_state_get` — after any index tool had
loaded the real config — looked in the instance directory: "(no task/8f3c)".
A task snapshot saved at the start of a session was invisible at the end of it.
"""
from __future__ import annotations

import json

from loci.mcp_server import Brain

RECORD = json.dumps({"step": 2}, ensure_ascii=False, indent=2)


def _instance(tmp_path, monkeypatch, config_toml: str):
    """A LOCI_HOME instance, with the process cwd somewhere else — how a
    launchd/systemd service runs, and the case where cwd-relative paths
    split the records from the instance."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text(config_toml, encoding="utf-8")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setenv("LOCI_HOME", str(home))
    monkeypatch.chdir(elsewhere)
    return home


def test_state_tools_read_the_instance_config_before_the_pipeline_is_built(
        tmp_path, monkeypatch):
    home = _instance(tmp_path, monkeypatch, '[state]\npath = "records"\n')
    brain = Brain()                      # nothing has loaded the config yet
    assert brain.state_save("task", "8f3c", {"step": 2}).startswith("saved: task/8f3c")
    assert (home / "records" / "task" / "8f3c.json").is_file()
    assert not (tmp_path / "elsewhere" / "state").exists(), \
        "the record landed beside the process cwd, not in the instance"
    assert brain.state_get("task", "8f3c") == RECORD
    assert "task/8f3c" in brain.state_list()
    # once an index tool has loaded the config, it is still the record found
    brain._ensure()
    assert "task/8f3c" in brain.state_list()
    assert brain.state_delete("task", "8f3c") == "deleted"
    assert brain.state_get("task", "8f3c").startswith("(no ")


def test_state_tools_stay_at_the_instance_when_config_toml_cannot_be_read(
        tmp_path, monkeypatch):
    home = _instance(tmp_path, monkeypatch, "[llm\napi_key = ")   # malformed TOML
    brain = Brain()
    brain.state_save("task", "8f3c", {"step": 2})
    assert (home / "state" / "task" / "8f3c.json").is_file()
    assert not (tmp_path / "elsewhere" / "state").exists()
    assert brain.state_get("task", "8f3c") == RECORD
    # the unreadable file is not cached as a verdict: fix it and the same
    # Brain reads it on the next call
    (home / "config.toml").write_text('[state]\npath = "fixed"\n', encoding="utf-8")
    brain.state_save("task", "9a0d", {"step": 3})
    assert (home / "fixed" / "task" / "9a0d.json").is_file()


def test_memory_health_reads_the_instance_memories_when_called_first(tmp_path, monkeypatch):
    home = _instance(tmp_path, monkeypatch, "")
    (home / "memories").mkdir()
    (home / "memories" / "20261209-120000-note.md").write_text(
        "---\ntitle: Note\n---\nbody\n", encoding="utf-8")
    assert "20261209-120000-note.md" in Brain().memory_health()
