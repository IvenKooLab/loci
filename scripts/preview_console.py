"""Preview the real console with synthetic data only; no config, model or DB.

Run: python scripts/preview_console.py --port 8877
Open http://127.0.0.1:8877/ui for documentation screenshots.
All mutations and model calls are disabled. Only the checked-in UI
assets are served from disk; every API response below is a fixed fixture.
"""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

WEB = Path(__file__).resolve().parents[1] / "src/loci/web"

# Avoid picking up unrelated installed wheels when documenting a checkout.
PROJECT = (WEB.parents[2] / "pyproject.toml").read_text(encoding="utf-8")
VERSION = re.search(r'^version = "([^"]+)"', PROJECT, re.MULTILINE).group(1)
HARNESSES = [
    {"name": name, "display": display, "icon": icon,
     "files": files, "chunks": chunks, "last_updated": "2026-10-19 09:30",
     "summary": {"status": "fresh"}}
    for name, display, icon, files, chunks in [
        ("codex", "Codex", "C", 8, 32),
        ("claude", "Claude Code", "A", 6, 24),
        ("dsh", "DeepSeek Harness", "D", 5, 18),
        ("zcode", "ZCode", "Z", 7, 26),
    ]
]
# read-side log fixture: same shape the server returns, fictional queries only
QUERIES = [
    {"ts": "2026-10-26 09:41:07", "label": "Demo data", "role": "viewer",
     "kind": "search", "query": "why did the humidity sensor replace the BME280",
     "hits": 4, "top": "atlas/decisions.md > ADR-001: SHT45 over BME280", "ms": 4.2},
    {"ts": "2026-10-26 09:40:51", "label": "Demo data", "role": "viewer",
     "kind": "ask", "query": "what broke in the first fortnight",
     "hits": 0, "top": "", "ms": 1.9},
    {"ts": "2026-10-26 09:38:12", "label": "Demo data", "role": "viewer",
     "kind": "search", "query": "release checklist before tagging",
     "hits": 2, "top": "atlas/release-checklist.md > Before tagging", "ms": 3.1},
]

NOTE = """# Project Atlas — demo memory

This is fictional documentation data, not a connected knowledge base.

## Release checklist

- Run the offline test suite before publishing.
- Include source references in project decisions.
- Keep credentials outside the repository.

## Shared context

The team uses Markdown notes so decisions remain readable across tools.
"""


# Fictional notes for the workspace list and its note reader.
MEMORIES = [
    ("decisions.md", "[decision] Atlas · Choosing a humidity sensor",
     "The BME280 drifted in the greenhouse. We chose the SHT45 for the next revision.\n\n"
     "## Field test\n\nCompare both sensors against the reference logger for seven days. "
     "Record humidity before sunrise and after watering.\n\n"
     "## Release gate\n\nAdd the results to [[field-notes]] before signing off on the [[release-checklist]]."),
    ("codex.md", "[agent] Codex · Offline test workflow", "Run the offline suite before tagging."),
    ("release.md", "[github] Atlas v0.4 release notes", "Added field calibration and CSV export."),
    ("power.md", "[decision] Battery life and sampling rate", "Sample every five minutes."),
    ("claude.md", "[agent] Claude Code · Review checklist", "Check source references and units."),
    ("radio.md", "[decision] ESP32-C6 radio selection", "Use the ESP32-C6 for the next revision."),
    ("release-checklist.md", "Release checklist", NOTE),
]


MEMORIES_ZH = [
    ("decisions.md", "[decision] Atlas · 温室湿度传感器选型",
     "第一版使用了 BME280。连续三次浇水后，读数都偏离了参考仪器。下一版改用 SHT45。\n\n"
     "## 现场验证\n\n两款传感器并排安装，连续记录七天。每天日出前和浇水后分别对照参考仪器。\n\n"
     "## 发布前\n\n将结果写入 [[现场记录]]，再核对 [[发布清单]]。"),
    ("codex.md", "[agent] Codex · 离线测试流程", "打标签前运行离线测试。"),
    ("release.md", "[github] Atlas v0.4 发布说明", "新增现场校准和 CSV 导出。"),
    ("power.md", "[decision] 电池续航与采样频率", "每五分钟采样一次。"),
    ("claude.md", "[agent] Claude Code · 代码审查清单", "核对引用和计量单位。"),
    ("radio.md", "[decision] 无线模块选型", "下一版采用 ESP32-C6。"),
    ("release-checklist.md", "发布清单", "检查离线测试和引用。"),
]


class Preview(BaseHTTPRequestHandler):
    @property
    def chinese(self):
        return self.headers.get("Accept-Language", "").lower().startswith("zh")

    @property
    def memories(self):
        return MEMORIES_ZH if self.chinese else MEMORIES

    def send(self, status, data, mime="application/json; charset=utf-8"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        route = urlsplit(self.path).path
        assets = {"/ui": ("index.html", "text/html; charset=utf-8"),
                  "/ui/workspace.js": ("workspace.js", "application/javascript"),
                  "/ui/app.js": ("app.js", "application/javascript"),
                  "/ui/style.css": ("style.css", "text/css")}
        if route in assets:
            name, mime = assets[route]
            return self.send(200, (WEB / name).read_bytes(), mime)
        if route == "/health":
            return self.send(200, {"status": "ok", "version": VERSION,
                                   "me": {"label": "Demo data", "role": "viewer", "preview": True}})
        if route == "/harness":
            return self.send(200, {"harness": HARNESSES})
        if route == "/harness-files":
            name = parse_qs(urlsplit(self.path).query).get("name", ["codex"])[0]
            return self.send(200, {"name": name, "display": next((h["display"] for h in HARNESSES if h["name"] == name), name), "files": [
                {"path": "/demo/atlas/decisions.md", "rel": "atlas/decisions.md", "size": len(NOTE), "mtime": "2026-10-19 09:30"},
                {"path": "/demo/atlas/release-checklist.md", "rel": "atlas/release-checklist.md", "size": 180, "mtime": "2026-10-19 09:30"},
                {"path": "/demo/preferences.md", "rel": "preferences.md", "size": 120, "mtime": "2026-10-19 09:30"}]})
        if route == "/source-file":
            return self.send(200, {"path": "/demo/atlas/decisions.md", "text": NOTE})
        if route == "/memories":
            return self.send(200, {"memories": [
                {"name": name, "title": title, "group": "shared", "harness": "",
                 "size": len(text.encode()), "mtime": f"2026-10-{26-i:02} 09:30"}
                for i, (name, title, text) in enumerate(self.memories)]})
        if route == "/memory":
            requested = parse_qs(urlsplit(self.path).query).get("name", [""])[0]
            for name, _, text in self.memories:
                if requested == name:
                    return self.send(200, {"name": name, "text": text})
            return self.send(404, {"error": "Unknown demo note"})
        if route == "/stats":
            return self.send(200, {"stats": "Demo fixture · 100 chunks · no database connected", "harness": HARNESSES})
        if route == "/audit":
            return self.send(200, {"audit": []})
        if route == "/queries":
            return self.send(200, {"queries": QUERIES})
        if route == "/graph":
            return self.send(200, {"nodes": [
                {"path": "atlas/decisions.md", "chunks": 12},
                {"path": "atlas/release-checklist.md", "chunks": 7},
                {"path": "atlas/field-notes.md", "chunks": 5},
                {"path": "notes/preferences.md", "chunks": 3},
                {"path": "notes/reading-list.md", "chunks": 4}],
                "links": [] if getattr(self.server, "isolated", False) else [["atlas/decisions.md", "release-checklist"],
                          ["atlas/field-notes.md", "decisions"],
                          ["notes/reading-list.md", "field-notes"],
                          ["atlas/decisions.md", "future-plans"]]})
        if route == "/sources":
            return self.send(200, {
                "sources": [{"path": "/demo/atlas", "chunks": 42},
                            {"path": "/demo/notes", "chunks": 18},
                            {"path": "/demo/reading", "chunks": 0}],
                "uploads_dir": "/demo/memories/uploads",
                "accepted": [".md", ".txt", ".pdf", ".docx", ".html"],
                "max_bytes": 16 << 20,
                "indexed": {"chunks": 60, "files": 4}})
        self.send(404, {"error": "not found"})

    # fixed search fixture: no retriever, no embeddings, no model call — just
    # the shape the console renders, so the evidence pane can be reviewed
    SEARCH_HITS = [
        {"source": source, "section": section, "text": text, "tags": "atlas,hardware",
         "distance": distance}
        for source, section, text, distance in [
            ("atlas/decisions.md", "ADR-001 · SHT45 over BME280",
             "The BME280 drifted after each watering. The SHT45 stayed within our tolerance "
             "in the same conditions. We chose the SHT45 despite the extra EUR 2.50 per unit.", 0.04),
            ("atlas/field-notes.md", "Greenhouse trials",
             "Both sensors ran beside the reference logger for seven days. The BME280 drifted "
             "after three watering cycles.", 0.18),
            ("atlas/release-checklist.md", "Sensor calibration",
             "Check the SHT45 readings against the reference logger before shipping revision B.", 0.31),
        ]
    ]
    SEARCH_HITS_ZH = [
        {"source": source, "section": section, "text": text, "tags": "atlas,硬件",
         "distance": distance}
        for source, section, text, distance in [
            ("atlas/decisions.md", "ADR-001 · 湿度传感器选型",
             "每次浇水后，BME280 的湿度读数都会出现偏差。相同条件下，SHT45 的误差保持在允许范围内。"
             "因此我们接受每台增加 2.50 欧元的成本，改用 SHT45。", 0.04),
            ("atlas/field-notes.md", "温室对照试验",
             "两款传感器与参考仪器并排运行七天。三次浇水后，BME280 的读数均出现偏差。", 0.18),
            ("atlas/release-checklist.md", "出厂校准",
             "第二版出厂前，核对 SHT45 和参考仪器的湿度读数。", 0.31),
        ]
    ]

    def do_POST(self):
        route = urlsplit(self.path).path
        body = self._body()
        if route == "/search":
            q = str(body.get("query", "") or "")
            hits = (self.SEARCH_HITS_ZH if self.chinese else self.SEARCH_HITS) if q else []
            text = "\n\n".join(
                f"[{i}] {h['source']} > {h['section']}\n{h['text'][:500]}"
                for i, h in enumerate(hits, 1)) or "(no results)"
            return self.send(200, {"result": text, "hits": hits})
        return self.send(403, {"error": "Read-only demo: writes and model calls are disabled."})

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return {}

    do_DELETE = do_POST

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8877)
    parser.add_argument("--isolated", action="store_true", help="Preview disconnected graph nodes")
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Preview)
    server.isolated = args.isolated
    print(f"Synthetic-data preview: http://127.0.0.1:{args.port}/ui", flush=True)
    server.serve_forever()
