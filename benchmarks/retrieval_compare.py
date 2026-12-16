"""Offline, reproducible comparison of retrieval systems on one fixed corpus.

    python -m benchmarks.retrieval_compare

Two systems share exactly the same documents and the same questions:

  loci-vault    loci's read-only Markdown index: BM25 with CJK bigrams plus
                heading breadcrumbs fed into ranking
  bm25          a plain BM25 reference over the same chunks, no breadcrumbs

QMD is listed when requested and reported as `unsupported` when it is not
installed. Nothing is installed by this script and nothing is inferred.

Hits are judged two ways, kept separate because one flatters the other:
  file        the right source file was retrieved
  evidence    the right file AND the right section AND the quote inside it

Latency is measured on the search call only, in milliseconds, with the count
beside every percentile. No model is involved and no composite score is made.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

VAULT = ROOT / "tests/fixtures/obsidian-vault"
CASES = ROOT / "tests/fixtures/obsidian-cases.jsonl"
OUT = ROOT / "benchmarks/out"


def _systems(wanted: list[str]) -> dict:
    known = {
        "loci-vault": ("loci.offline", "open_vault"),
        "bm25": ("loci.bm25", "BM25"),
        "qmd": ("qmd", None),
    }
    out = {}
    for name in wanted:
        if name not in known:
            out[name] = {"status": "unsupported", "reason": "not a known system"}
            continue
        module, _ = known[name]
        if find_spec(module) is None:
            out[name] = {"status": "unsupported",
                         "reason": f"{module!r} is not installed — no result reported"}
        else:
            out[name] = {"status": "ok"}
    return out


def _loci_vault(index, query: str, k: int) -> list[dict]:
    from loci.offline import results
    return results(index, query, k=k)


def _bm25(index, query: str, k: int) -> list[dict]:
    out = []
    for cid, score in index.score(query)[:k]:
        chunk = index._chunks[cid]
        out.append({"source": chunk["source"], "section": chunk.get("section", ""),
                    "text": chunk["text"], "score": score})
    return out


def _match(hit: dict, case: dict, vault: Path, *, evidence: bool) -> bool:
    try:
        given = Path(hit["source"])
        # hits carry paths relative to the vault; interpret them there, not
        # relative to the process's working directory
        source = (given if given.is_absolute() else vault / given).resolve().relative_to(
            vault.resolve()).as_posix()
    except (ValueError, OSError):
        return False
    if source != case["source"]:
        return False
    if not evidence:
        return True
    return (hit.get("section") == case["section"]
            and case.get("evidence", case.get("quote", "")) in hit.get("text", ""))


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    low, high = int(pos), min(int(pos) + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def run(systems: list[str], k: int = 5) -> dict:
    from loci import chunker, loaders
    from loci.bm25 import BM25
    from loci.offline import open_vault
    from loci.tokenizers import cjk_bigram_tokenize

    docs = loaders.scan_sources([{"path": str(VAULT)}])
    vault_index = open_vault(str(VAULT))
    corpus, chunks = {}, {}
    for doc in docs:
        for part in chunker.split_markdown(doc["content"], 800, 100):
            cid = f"{len(chunks):04d}"
            chunks[cid] = {"source": str(Path(doc["path"]).resolve().relative_to(
                VAULT.resolve())), "section": part["section"], "text": part["text"]}
            corpus[cid] = ((part["section"] or "") + "\n" + part["text"])
    plain = BM25(corpus, tokenizer=cjk_bigram_tokenize)
    plain._chunks = chunks

    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines()
             if line.strip()]
    report = {"corpus": str(VAULT.relative_to(ROOT)), "questions": len(cases),
              "k": k, "judgement": "file = right source; evidence = file + section + quote",
              "systems": _systems(systems)}
    runnable = {"loci-vault": lambda q: _loci_vault(vault_index, q, k),
                "bm25": lambda q: _bm25(plain, q, k)}
    for name, system in report["systems"].items():
        if system["status"] != "ok":
            continue
        if name not in runnable:
            system.update({"status": "unsupported",
                           "reason": "installed but no adapter in this benchmark yet"})
            continue
        query = runnable[name]
        file_hits, evidence_hits, reciprocal, latency = 0, 0, [], []
        per_case = []
        for case in cases:
            started = time.perf_counter()
            hits = query(case["query"])
            latency.append((time.perf_counter() - started) * 1000)
            ranks = [i for i, h in enumerate(hits, 1)
                     if _match(h, case, VAULT, evidence=False)]
            eranks = [i for i, h in enumerate(hits, 1)
                      if _match(h, case, VAULT, evidence=True)]
            file_hits += bool(ranks)
            evidence_hits += bool(eranks)
            reciprocal.append(1 / ranks[0] if ranks else 0.0)
            per_case.append({"query": case["query"], "file_rank": ranks[0] if ranks else None,
                             "evidence_rank": eranks[0] if eranks else None})
        n = len(cases)
        system.update({
            "file_hit1": sum(c["file_rank"] == 1 for c in per_case),
            "file_hit5": sum(c["file_rank"] is not None and c["file_rank"] <= 5
                             for c in per_case),
            "evidence_hit1": sum(c["evidence_rank"] == 1 for c in per_case),
            "evidence_hit5": sum(c["evidence_rank"] is not None and c["evidence_rank"] <= 5
                                 for c in per_case),
            "mrr": round(sum(reciprocal) / n, 4) if n else 0.0,
            "latency_ms": {"p50": round(statistics.median(latency), 3),
                           "p95": round(_percentile(latency, 0.95), 3),
                           "n": len(latency)},
            "per_case": per_case,
        })
    return report


def render(report: dict) -> str:
    lines = ["# Offline retrieval comparison", "",
             f"corpus: `{report['corpus']}` · questions: {report['questions']} · "
             f"k: {report['k']}", "",
             f"judgement: {report['judgement']}", "",
             "| system | status | file@1 | file@5 | evidence@1 | evidence@5 | MRR | "
             "p50 ms | p95 ms |", "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, s in report["systems"].items():
        if s["status"] != "ok":
            lines.append(f"| {name} | unsupported | — | — | — | — | — | — | — |")
            continue
        lat = s["latency_ms"]
        lines.append(f"| {name} | ok | {s['file_hit1']} | {s['file_hit5']} | "
                     f"{s['evidence_hit1']} | {s['evidence_hit5']} | {s['mrr']} | "
                     f"{lat['p50']} | {lat['p95']} |")
    lines += ["", "Unsupported means the package is absent or has no adapter here; "
              "it is never scored as zero and never hidden.", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="benchmarks.retrieval_compare")
    ap.add_argument("--systems", default="loci-vault,bm25,qmd")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)
    report = run([s.strip() for s in args.systems.split(",") if s.strip()], args.k)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "retrieval.json").write_text(json.dumps(
        {k: v for k, v in report.items()}, ensure_ascii=False, indent=2), encoding="utf-8")
    md = render(report)
    (out / "retrieval.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
