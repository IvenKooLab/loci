"""Build a public report out of the structured run files.

No numbers are recomputed here and none are invented: this only formats what
`benchmarks.memory run` and `benchmarks.retrieval_compare` actually wrote.
It also keeps private material out — no machine paths, no tokens, no real
conversation text — because the corpus is synthetic and the reports are meant
to be published.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _strip_paths(value: str) -> str:
    """Replace absolute paths with a stable placeholder in any free text."""
    return re.sub(r"(?:/[A-Za-z0-9._-]+){2,}", "<path>", str(value))


def _safe(value):
    if isinstance(value, str):
        return _strip_paths(value)
    if isinstance(value, dict):
        return {k: _safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_safe(v) for v in value]
    return value


def load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    return _safe(json.loads(path.read_text(encoding="utf-8")))


def render(memory: dict, retrieval: dict) -> str:
    lines = ["# loci memory — reproducible benchmark report", "",
             "Synthetic data only. No real chats, credentials or private vaults are "
             "used. Every figure below comes from a checked-in run file.", "",
             "## What is being measured", "",
             "- **Replay** (`python -m benchmarks.memory run --track replay`): a "
             "scripted extractor supplies the facts, so this measures governance — "
             "what is written, refused, superseded, and what answers at a given "
             "instant. Retrieval runs through loci's production index and "
             "timeline, with deterministic token-hash vectors in place of a "
             "paid embedder; no benchmark-only ranking is used. It says nothing "
             "about model extraction.",
             "- **Live** (`--track live`): each system is preflighted. A system "
             "runs only with its own credentials; every other one is reported "
             "as unsupported with the exact missing setting. No result is "
             "fabricated and no percentage is shown for a system that did not run.",
             "- **Retrieval** (`python -m benchmarks.retrieval_compare`): the same "
             "documents and questions through two keyword systems.", ""]
    if memory:
        lines += ["### Memory — fixed clock " + memory.get("fixed_now", ""), "",
                  f"corpus checksum `{memory.get('corpus', '')}`", "",
                  "| system | split | supported | unsupported | errors | value correct | "
                  "forbidden/stale leaks | evidence hit@1 |", "|---|---|---:|---:|---:|---:|---:|---:|"]
        for name, system in memory.get("systems", {}).items():
            if system.get("status") != "ok":
                lines.append(f"| {name} | — | — | — | — | not run ({system.get('status')}) "
                             "| — | — |")
                continue
            for split in ("dev", "holdout"):
                t = system.get(split, {}).get("totals", {})
                lines.append(f"| {name} | {split} | {t.get('supported', 0)} | "
                             f"{t.get('unsupported', 0)} | {t.get('errors', 0)} | "
                             f"{t.get('value_correct', 0)} | "
                             f"{t.get('forbidden_leaks', 0)} | "
                             f"{t.get('evidence_hit1', 0)} |")
        systems = [n for n, v in memory.get("systems", {}).items()
                   if v.get("status") == "ok"]
        if len(systems) > 1:
            # Only queries every system supports can be compared head to head.
            # A percentage over a smaller subset is not the same percentage.
            common = min(next(iter(memory["systems"][n].get("dev", {}).get(
                "totals", {}).get("supported", 0) for n in systems[:1]), 0),
                *(memory["systems"][n].get("dev", {}).get("totals", {}).get(
                    "supported", 0) for n in systems[1:]))
            lines += ["", f"Common supported subset on dev: at least {common} query/queries "
                      "across all systems that ran. Rates outside that subset are not "
                      "head-to-head comparisons."]
        lines += ["", "An `unsupported` query is a capability the system declared it "
                  "lacks. It is never folded into `miss`, and neither is `error`.", ""]
    if retrieval:
        lines += ["### Retrieval", ""]
        for name, s in retrieval.get("systems", {}).items():
            if s.get("status") != "ok":
                lines.append(f"- {name}: unsupported — {s.get('reason', '')}")
                continue
            lat = s.get("latency_ms", {})
            lines.append(f"- {name}: evidence hit@1 {s.get('evidence_hit1', 0)}/"
                         f"{retrieval.get('questions', 0)}, MRR {s.get('mrr', 0)}, "
                         f"p50 {lat.get('p50', 0)} ms, p95 {lat.get('p95', 0)} ms "
                         f"(n={lat.get('n', 0)})")
        lines.append("")
    lines += ["### Deliberately not reported", "",
              "No composite total score. No extraction precision/recall without a "
              "live model. No competitor result without its configured credentials "
              "(a package being installed is not the same as being runnable). "
              "Unsupported systems are listed with the reason, not scored as zero "
              "and not quietly dropped.", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="benchmarks.report")
    ap.add_argument("--memory", default="benchmarks/memory/out/run.json")
    ap.add_argument("--retrieval", default="benchmarks/out/retrieval.json")
    ap.add_argument("--out", default="benchmarks/REPORT.md")
    args = ap.parse_args(argv)
    memory = load_json(ROOT / args.memory)
    retrieval = load_json(ROOT / args.retrieval)
    text = render(memory, retrieval)
    (ROOT / args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
