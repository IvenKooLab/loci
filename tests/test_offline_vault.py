"""Exercise the source checkout without site packages, providers or an instance."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from loci.offline import open_vault

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"


def run(tmp_path, *args, stdin=""):
    return subprocess.run(
        [sys.executable, "-S", str(ROOT / "main.py"), *args],
        cwd=tmp_path, env={**os.environ, "LOCI_HOME": str(tmp_path), "PYTHONUTF8": "1"},
        text=True, encoding="utf-8", input=stdin, capture_output=True, timeout=20)


def test_search_ignores_config_and_preserves_source(tmp_path):
    (tmp_path / "config.toml").write_text("invalid [", encoding="utf-8")
    note = tmp_path / "项目笔记.md"
    original = "---\ntags: [ops]\n---\n# 项目\n## 决策\n蓝绿发布"
    note.write_text(original, encoding="utf-8")
    (tmp_path / "other.md").write_text("蓝绿发布", encoding="utf-8")
    args = ["search", "--vault", ".", "蓝绿发布", "--tag", "ops", "--json"]
    proc = run(tmp_path, *args)
    assert proc.returncode == 0, proc.stderr
    hit, = json.loads(proc.stdout)
    assert hit["source"] == note.name and hit["section"] == "项目 > 决策"
    assert hit["text"] == "## 决策\n蓝绿发布"
    assert json.loads(run(tmp_path, *args, "--in", "other").stdout) == []
    assert note.read_text(encoding="utf-8") == original
    assert len(list(tmp_path.iterdir())) == 3


def test_vault_scope(tmp_path):
    vault = tmp_path / "vault"
    (vault / ".trash").mkdir(parents=True)
    for path in (vault / ".trash/deleted.md", vault / ".secret.md",
                 vault / "export.txt", tmp_path / "outside.md"):
        path.write_text("forbidden", encoding="utf-8")
    (vault / "real.markdown").write_text("visible", encoding="utf-8")
    if os.name != "nt":
        (vault / "alias.md").symlink_to(tmp_path / "outside.md")
        (vault / "link").symlink_to(tmp_path, target_is_directory=True)
    index = open_vault(str(vault))
    assert index.search("visible")
    assert not index.search("forbidden")


def test_stdio_search_only(tmp_path):
    (tmp_path / "bad.md").write_bytes(b"\xff")
    (tmp_path / "decision.md").write_text("# 项目\n电池续航 30 天", encoding="utf-8")
    requests = [
        ("initialize", {}), ("tools/list", {}),
        ("tools/call", {"name": "brain_search", "arguments": {"query": "电池续航"}}),
        ("tools/call", {"name": "brain_remember", "arguments": {"text": "write"}}),
        ("resources/read", {"uri": "brain://stats"}),
        ("tools/call", {"name": "brain_search", "arguments": {"query": "电池", "k": 0}}),
        ("ping", {}),
    ]
    lines = [json.dumps({"jsonrpc": "2.0", "id": i, "method": m, "params": p})
             for i, (m, p) in enumerate(requests)]
    proc = run(tmp_path, "serve", "--vault", ".", stdin="\n".join(lines) + "\n")
    assert proc.returncode == 0, proc.stderr
    init, tools, result, write, read, invalid, ping = map(json.loads, proc.stdout.splitlines())
    assert init["result"]["capabilities"] == {"tools": {}}
    assert [t["name"] for t in tools["result"]["tools"]] == ["brain_search"]
    text = result["result"]["content"][0]["text"]
    assert "decision.md > 项目" in text and "30 天" in text
    assert all("error" in r for r in (write, read, invalid))
    assert ping["result"] == {} and len(list(tmp_path.iterdir())) == 2


@pytest.mark.parametrize("case", [json.loads(line) for line in
                         (FIXTURES / "obsidian-cases.jsonl").read_text(encoding="utf-8").splitlines()])
def test_first_result_cites_evidence(case):
    index = open_vault(str(FIXTURES / "obsidian-vault"))
    hit, = index.search(case["query"], k=1)
    assert (hit["source"], hit["section"]) == (case["source"], case["section"])
    assert case["evidence"] in hit["text"]


def test_bilingual_file_retrieval():
    fixture = FIXTURES / "retrieval-eval"
    index = open_vault(str(fixture / "corpus"))
    missed = []
    cases = (fixture / "cases.jsonl").read_text(encoding="utf-8").splitlines()
    for line in cases:
        case = json.loads(line)
        hits = index.search(case["query"], k=1)
        if not hits or hits[0]["source"] != case["expect"]:
            missed.append(case["query"])
    # The English question about a Chinese-only meeting has no lexical overlap.
    assert len(cases) >= 28 and len(missed) <= 1, missed


@pytest.mark.parametrize("args", [["--since", "2025-01"], ["--rerank"], ["-k", "0"]])
def test_rejects_unsupported_search_options(tmp_path, args):
    (tmp_path / "note.md").write_text("visible", encoding="utf-8")
    proc = run(tmp_path, "search", "--vault", ".", "visible", *args)
    assert proc.returncode == 2 and not proc.stdout and "error:" in proc.stderr
