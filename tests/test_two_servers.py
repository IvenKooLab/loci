"""Two tools on one computer run two `loci-mcp` processes against one instance.

They share the config, the index and the memories directory through the same
`LOCI_HOME` — that is the point of loci. A server cannot see another's writes
in its own memory: it has to find them where they were put, without being
restarted.
"""
import hashlib
import http.server
import json
import math
import os
import queue
import subprocess
import sys
import threading

import loci.cli as cli_module
import loci.mcp_server as mcp
from conftest import FakeEmbedder, make_cfg, patch_brain_config
from loci.mcp_server import Brain, handle_message
from loci.store import Store


def two_servers(monkeypatch, tmp_path):
    """Two servers on one instance: the real store and the real pipeline,
    offline. Nothing is in the index yet."""
    cfg = patch_brain_config(monkeypatch, tmp_path)
    cfg.memories["path"] = str(tmp_path / "memories")
    monkeypatch.setattr(cli_module, "build",
                        lambda cfg: (FakeEmbedder(), Store(cfg.store["path"])))
    return Brain(), Brain()


def ask(server, name, **arguments):
    resp = handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": name, "arguments": arguments}}, server)
    return resp["result"]["content"][0]["text"]


def test_a_memory_retracted_through_one_server_is_gone_from_the_other(monkeypatch, tmp_path):
    # A retracted memory is not allowed to come back through another tool's
    # server, which may still hold the note's vector in memory.
    a, b = two_servers(monkeypatch, tmp_path)
    ask(a, "brain_remember", text="The attic sensor is a BME280 on address 0x76",
        title="Attic sensor")
    assert "BME280" in ask(b, "brain_search", query="attic sensor BME280")
    ask(a, "brain_forget", query="attic-sensor")
    assert "BME280" not in ask(b, "brain_search", query="attic sensor BME280")


def test_a_note_edited_on_disk_is_searched_as_it_is_now(monkeypatch, tmp_path):
    # The other way round: the note is on disk, in the memories both servers
    # share, and it changed under one of them.
    a, b = two_servers(monkeypatch, tmp_path)
    ask(a, "brain_remember", text="The attic sensor is a BME280 on address 0x76",
        title="Attic sensor")
    assert "BME280" in ask(b, "brain_search", query="attic sensor BME280")
    (note,) = (tmp_path / "memories").glob("*-attic-sensor.md")
    note.write_text(note.read_text(encoding="utf-8").replace("BME280", "SHT45"), encoding="utf-8")
    ask(b, "brain_ingest")
    assert "SHT45" in ask(b, "brain_search", query="attic sensor SHT45")


def test_ingest_through_a_server_that_predates_the_memories_dir_keeps_them(monkeypatch, tmp_path):
    # The memories directory is created by the first `remember`, usually after
    # a tool's server has loaded its config. An `ingest` through that server
    # scanned without the directory and pruned every memory as gone: the tool
    # had forgotten all it remembered, until it was restarted.
    notes = tmp_path / "notes"
    notes.mkdir()
    cfg = make_cfg(tmp_path, [{"path": str(notes)}])
    cfg.llm["api_key"] = cfg.embed["api_key"] = "test-key"
    cfg.memories["path"] = str(tmp_path / "memories")
    monkeypatch.setattr(mcp.config, "load", lambda path="config.toml": cfg)
    monkeypatch.setattr(cli_module, "build",
                        lambda cfg: (FakeEmbedder(), Store(cfg.store["path"])))
    server = Brain()
    assert [s["path"] for s in cfg.sources] == [str(notes)]     # as loaded: no memories dir yet
    ask(server, "brain_remember", text="The attic sensor is a BME280 on address 0x76",
        title="Attic sensor")
    assert "BME280" in ask(server, "brain_search", query="attic sensor BME280")
    assert "pruned" not in ask(server, "brain_ingest")
    assert "BME280" in ask(server, "brain_search", query="attic sensor BME280"), \
        "ingest took the memories for gone"


class _Embeddings(http.server.BaseHTTPRequestHandler):
    """An OpenAI-shaped `/embeddings` that answers offline: a bag of words."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        items = body.get("input")
        items = items if isinstance(items, list) else [items]
        data = []
        for i, item in enumerate(items):
            text = item if isinstance(item, str) else item.get("content", "")
            vector = [0.0] * 64
            for token in text.lower().split():
                vector[int(hashlib.md5(token.encode()).hexdigest()[:8], 16) % 64] += 1.0
            norm = math.sqrt(sum(x * x for x in vector)) or 1.0
            data.append({"object": "embedding", "index": i,
                         "embedding": [x / norm for x in vector]})
        payload = json.dumps({"object": "list", "data": data, "model": body.get("model", "fake"),
                              "usage": {"prompt_tokens": 1, "total_tokens": 1}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class _Process:
    """One `loci-mcp`, as an MCP host starts it: a process of its own."""

    def __init__(self, home):
        self.proc = subprocess.Popen(
            [sys.executable, "-c", "from loci.mcp_server import serve; serve()"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1, env=dict(os.environ, LOCI_HOME=str(home)))
        self._lines = queue.Queue()
        threading.Thread(target=lambda: [self._lines.put(line) for line in self.proc.stdout],
                         daemon=True).start()
        self._id = 0
        self._rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

    def _send(self, message):
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def _rpc(self, method, params):
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        while True:
            message = json.loads(self._lines.get(timeout=120))
            if message.get("id") == self._id:
                return message

    def call(self, name, **arguments):
        reply = self._rpc("tools/call", {"name": name, "arguments": arguments})
        assert "error" not in reply, reply
        return reply["result"]["content"][0]["text"]

    def stop(self):
        self.proc.kill()
        self.proc.wait(timeout=30)


def test_two_processes_on_a_fresh_instance_share_what_is_remembered(tmp_path):
    # What two tools on one computer actually are: two processes, one
    # LOCI_HOME, and a fresh instance with nothing ingested yet. In a real
    # process the first note remembered through one left the other's every
    # search failing — "Error creating hnsw segment reader: Nothing found on
    # disk" — until it was restarted; two clients in one process never show
    # it, so this one runs the processes.
    endpoint = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Embeddings)
    threading.Thread(target=endpoint.serve_forever, daemon=True).start()
    home = tmp_path / "home"
    (home / "notes").mkdir(parents=True)
    url = f"http://127.0.0.1:{endpoint.server_address[1]}/v1"
    (home / "config.toml").write_text(
        f'[llm]\napi_key = "test-key"\nmodel = "fake-chat"\nbase_url = "{url}"\n'
        f'[embed]\napi_key = "test-key"\nmodel = "fake-embed"\nbase_url = "{url}"\n'
        f'[store]\npath = "{home / "chroma"}"\n[memories]\npath = "{home / "memories"}"\n'
        f'[[sources]]\npath = "{home / "notes"}"\n', encoding="utf-8")
    a, b = _Process(home), _Process(home)
    try:
        assert "(no results)" in b.call("brain_search", query="attic sensor")
        a.call("brain_remember", text="The attic sensor is a BME280 on address 0x76",
               title="Attic sensor")
        assert "BME280" in b.call("brain_search", query="attic sensor BME280"), \
            "the other tool's server does not find what was just remembered"
        assert "BME280" in b.call("brain_search", query="address 0x76")
    finally:
        for server in (a, b):
            server.stop()
        endpoint.shutdown()
