import loci.cli as cli_module
from conftest import patch_brain_config
from loci.mcp_server import PROTOCOL_VERSION, Brain, TOOLS, handle_message


def brain():
    return Brain()


def msg(id, method, params=None):
    return {"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}


def test_initialize_returns_server_info():
    resp = handle_message(msg(1, "initialize",
                              {"protocolVersion": "2024-11-05"}), brain())
    assert resp["result"]["serverInfo"]["name"] == "loci"
    assert resp["result"]["protocolVersion"] == "2024-11-05"
    assert "tools" in resp["result"]["capabilities"]


def test_initialize_echoes_client_protocol_version():
    resp = handle_message(msg(1, "initialize",
                              {"protocolVersion": "2099-01-01"}), brain())
    assert resp["result"]["protocolVersion"] == "2099-01-01"


def test_notifications_get_no_response():
    assert handle_message({"jsonrpc": "2.0",
                           "method": "notifications/initialized"}, brain()) is None


def test_ping():
    assert handle_message(msg(2, "ping"), brain())["result"] == {}


def test_tools_list_matches_registry():
    resp = handle_message(msg(3, "tools/list"), brain())
    names = [t["name"] for t in resp["result"]["tools"]]
    assert names == ["brain_search", "brain_ask", "brain_links",
                     "brain_stats", "brain_wiki", "brain_remember",
                     "brain_graph", "brain_state_save", "brain_state_get",
                     "brain_state_list", "brain_state_delete",
                     "brain_memory_health", "brain_forget", "brain_ingest",
                     "brain_harness", "brain_capture", "brain_governance",
                     "brain_quality"]
    for tool in TOOLS:
        assert tool["inputSchema"]["type"] == "object"


def test_unknown_method_is_method_not_found():
    resp = handle_message(msg(4, "sampling/createMessage", {"messages": []}), brain())
    assert resp["error"]["code"] == -32601


def test_unknown_tool_returns_is_error():
    resp = handle_message(msg(5, "tools/call",
                              {"name": "nope", "arguments": {}}), brain())
    assert resp["result"]["isError"] is True
    assert "unknown tool" in resp["result"]["content"][0]["text"]


def test_search_tool_with_fake_pipeline(monkeypatch, tmp_path):
    patch_brain_config(monkeypatch, tmp_path)
    class FakeRetriever:
        top_k = 5

        def search(self, query, tag=None, path_contains=None, k=None):
            return [{"id": "1", "text": "found it", "source": "a.md",
                     "chunk": 0, "section": "S", "tags": "", "distance": 0.1}]

    monkeypatch.setattr(cli_module, "build", lambda cfg: (None, None))
    monkeypatch.setattr(cli_module, "make_retriever", lambda cfg, e, s: FakeRetriever())
    resp = handle_message(msg(6, "tools/call",
                              {"name": "brain_search",
                               "arguments": {"query": "x"}}), brain())
    text = resp["result"]["content"][0]["text"]
    assert resp["result"]["isError"] is False
    assert "a.md > S" in text and "found it" in text


def test_ingest_tool_keeps_protocol_stream_clean(monkeypatch, tmp_path):
    patch_brain_config(monkeypatch, tmp_path)
    def fake_cmd_ingest(cfg, force=False):
        print("  + progress")
        print("Done: 1 added / 0 updated / 0 unchanged — 9 chunks in store")

    monkeypatch.setattr(cli_module, "build", lambda cfg: (None, None))
    monkeypatch.setattr(cli_module, "cmd_ingest", fake_cmd_ingest)

    import contextlib, io
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        resp = handle_message(msg(7, "tools/call",
                                  {"name": "brain_ingest",
                                   "arguments": {}}), brain())
    text = resp["result"]["content"][0]["text"]
    assert "Done: 1 added" in text            # the summary reaches the host
    assert len(text.splitlines()) <= 3        # progress noise is truncated
    assert captured.getvalue() == ""          # nothing leaked into real stdout


def test_protocol_version_constant_is_valid():
    assert PROTOCOL_VERSION.count("-") == 2


def test_file_title_fallback_chain(tmp_path):
    """Hit-card titles: frontmatter title: > first heading > name: > None."""
    brain = Brain()
    cases = {
        "title.md": "---\ntitle: 显式标题\n---\nbody",
        "heading.md": "# 正文一级标题\nbody",
        "name.md": "---\nname: zcode-slug\n---\n# Heading wins over name",
        "none.md": "plain text, no markers",
    }
    paths = {}
    for name, text in cases.items():
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        paths[name] = str(p)

    assert brain._file_title(paths["title.md"]) == "显式标题"
    assert brain._file_title(paths["heading.md"]) == "正文一级标题"
    # heading takes priority over name:
    assert brain._file_title(paths["name.md"]) == "Heading wins over name"
    assert brain._file_title(paths["none.md"]) is None
    assert brain._file_title(str(tmp_path / "missing.md")) is None

    # cache: same result on second call, fresh read after the file changes
    assert brain._file_title(paths["title.md"]) == "显式标题"
    (tmp_path / "title.md").write_text("---\ntitle: 新标题\n---\n", encoding="utf-8")
    assert brain._file_title(paths["title.md"]) == "新标题"


def test_file_title_ignores_quoted_yaml_in_body(tmp_path):
    """A body quoting a yaml example (line starting `title: …`) used to win
    over the real first heading; title/name keys now only match inside the
    frontmatter block, headings only in the body."""
    brain = Brain()
    p = tmp_path / "essay.md"
    p.write_text("# 论文\n\nbody\n\n---\n示例：\ntitle: 这是一个假标题\n", encoding="utf-8")
    assert brain._file_title(str(p)) == "论文"

    # title in frontmatter still wins over the heading
    p2 = tmp_path / "both.md"
    p2.write_text("---\ntitle: 正式标题\n---\n# 正文标题\n", encoding="utf-8")
    assert brain._file_title(str(p2)) == "正式标题"

    # name: still the fallback for zcode-style memories (no heading at all)
    p3 = tmp_path / "slug.md"
    p3.write_text("---\nname: zcode-slug\n---\nplain prose", encoding="utf-8")
    assert brain._file_title(str(p3)) == "zcode-slug"
