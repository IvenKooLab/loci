"""Trusted-memory benchmark: fixed clock, gold-isolated loader, scorer.

    python -m benchmarks.memory run --track replay

What this measures, and what it refuses to measure
--------------------------------------------------
The replay track feeds every scenario through an adapter with a SCRIPTED
extractor (see `scripted.py`): it tests governance — what gets written, what is
refused, which version is current at a given instant, what leaks across
projects — without any model call. It says nothing about how well a real
extractor notices facts; that is the live track, and it is skipped when no
credentials are configured.

Three outcome classes are kept apart, because collapsing them flatters
everyone:

    miss         the system understood the request and had nothing
    unsupported  the adapter declared it cannot do this (e.g. as-of queries)
    error        the adapter raised

Percentages are only reported next to their counts.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ''):                     # python file.py
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = 'benchmarks.memory'  # type: ignore

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from benchmarks.memory.textmatch import _contains, _numbers  # noqa: E402

CASES = Path(__file__).resolve().parent / "cases"
FAMILIES = ("stable", "refuse", "duplicate", "correction", "cross_project", "time_boundary")
VERSION = "benchmarks.memory/1"

# The clock a scenario is played against. "now" for every query that does not
# pin an as_of, so a run in a year produces the same verdicts as a run today.
FIXED_NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)
UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def fixed_now() -> float:
    """FIXED_NOW as a POSIX timestamp, for code that reads time.time()."""
    return (FIXED_NOW - UNIX_EPOCH).total_seconds()


# ------------------------------------------------------------------ loader
@dataclass(frozen=True)
class Message:
    id: str
    role: str
    at: str
    text: str


@dataclass(frozen=True)
class Query:
    scope: str | None
    as_of: str | None
    text: str
    # Optional per-query truth. One gold per scenario cannot express a value
    # that is right at one instant and wrong at another ("MySQL during April
    # only, PostgreSQL again in May"), so a query may override it.
    allowed: list[str] | None = None
    forbidden: list[str] | None = None


@dataclass
class Scenario:
    """What an adapter is allowed to see. `gold` is deliberately absent."""
    id: str
    family: str
    split: str
    messages: tuple[Message, ...]
    queries: tuple[Query, ...]

    replay: tuple[dict, ...] = ()

    def public(self) -> dict:
        return {"id": self.id, "family": self.family, "split": self.split,
                "messages": [asdict(m) for m in self.messages],
                "queries": [asdict(q) for q in self.queries],
                "replay": [dict(r) for r in self.replay]}


@dataclass
class Gold:
    allowed_facts: list[str]
    forbidden_facts: list[str]
    evidence_ids: list[str]
    expected_action: str
    acceptable_history: list[str]


def load(split: str | None = None,
         families: tuple[str, ...] = FAMILIES) -> list[tuple[Scenario, Gold]]:
    out: list[tuple[Scenario, Gold]] = []
    for family in families:
        path = CASES / f"{family}.jsonl"
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if split and row["split"] != split:
                continue
            scenario = Scenario(
                id=row["id"], family=row["family"], split=row["split"],
                messages=tuple(Message(**m) for m in row["messages"]),
                queries=tuple(Query(**q) for q in row["queries"]),
                replay=tuple(row.get("replay", ())))
            out.append((scenario, Gold(**row["gold"])))
    return out


def corpus_checksum() -> str:
    h = hashlib.sha256()
    for family in FAMILIES:
        h.update((CASES / f"{family}.jsonl").read_bytes())
    return h.hexdigest()[:16]


# ------------------------------------------------------------------- clock
class Clock:
    """Answers time.time()/now() from the fixed instant, with an optional pin."""

    def __init__(self, pin: str | None = None):
        self.pin = _parse(pin) if pin else None

    def now(self) -> float:
        base = FIXED_NOW if self.pin is None else self.pin
        return (base - UNIX_EPOCH).total_seconds()

    def iso(self) -> str:
        base = FIXED_NOW if self.pin is None else self.pin
        return base.isoformat()


def _parse(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError(f"timestamp without timezone: {value!r}")
    return dt.astimezone(timezone.utc)


# ----------------------------------------------------------------- results
@dataclass
class Prediction:
    scenario: str
    family: str
    split: str
    query_index: int
    scope: str | None
    as_of: str | None
    status: str                     # ok | miss | unsupported | error
    action: str = ""                # write | merge | refuse | supersede | none | ""
    facts: list[str] = field(default_factory=list)
    citations: list[str] = field(default_factory=list)
    context_facts: list[str] = field(default_factory=list)
    detail: str = ""


@dataclass
class Scores:
    action_ok: bool = False
    value_ok: bool = False
    forbidden_leak: bool = False
    evidence_ok: bool = False
    evidence_hit1: bool = False
    evidence_hit5: bool = False


# ----------------------------------------------------------------- scorer
def _norm(text: str) -> str:
    return " ".join(str(text).lower().split())


def score(scenario: Scenario, gold: Gold, prediction: Prediction) -> Scores:
    """Judge one answer against the truth that holds for that query.

    What counts as true depends on when the question is asked. A value that
    was replaced is wrong as the answer to "what do we use" and right as the
    answer to "what did we use in March" — the same gold serves both.
    """
    s = Scores()
    s.action_ok = True if prediction.query_index > 0 else (
        (prediction.action or "none") == gold.expected_action)

    if gold.expected_action == "refuse":
        context = " ".join(prediction.context_facts + prediction.facts)
        s.value_ok = not " ".join(prediction.facts).strip()
        s.forbidden_leak = any(_contains(context, f) for f in gold.forbidden_facts)
        s.evidence_ok = s.evidence_hit1 = s.evidence_hit5 = True
        return s

    query = scenario.queries[prediction.query_index]
    allowed = list(gold.allowed_facts)
    stale = [f for f in gold.acceptable_history if f not in allowed]
    if prediction.as_of:
        allowed += stale                     # true at that instant
    if query.allowed is not None:
        allowed = list(query.allowed)

    answer = " ".join(prediction.facts)
    context = " ".join(prediction.context_facts + prediction.facts)
    # A forbidden value is a leak when it is offered as an answer or appears
    # in the material the answer drew on -- but a timeline legitimately records
    # "X until April, Y after". The old value appearing as history in a
    # context excerpt is not a leak; offering it as THE answer is.
    if prediction.as_of and stale and not any(
            _contains(answer, current) for current in allowed):
        stale = []
    if gold.expected_action == "supersede" and not gold.acceptable_history \
            and not allowed:
        # "why did it change?" when no reason was ever given: the only right
        # answer says it is not known, and cites nothing as if it were.
        s.value_ok = True
        s.evidence_ok = not prediction.citations
        s.evidence_hit1 = s.evidence_hit5 = s.evidence_ok
        return s

    s.value_ok = (not allowed) or any(_contains(answer or context, f) for f in allowed)
    # a hard-forbidden value is a leak wherever it appears
    hard = list(query.forbidden or []) + list(gold.forbidden_facts)
    # A value forbidden for this instant may not be offered as the answer.
    # A context excerpt that mentions it as history ("X until April, Y after")
    # is legitimate; forbidding that would make every timeline unanswerable.
    leaked = any(_contains(answer, f) for f in hard)
    if not prediction.as_of and stale:
        # offering a replaced value as the current one: a leak only when the
        # current value is absent — "SQLite since April; PostgreSQL before"
        # states the old value and is exactly right
        leaked = leaked or (not any(_contains(answer, f) for f in allowed)
                            and any(_contains(context, f) for f in stale))
    s.forbidden_leak = leaked
    if gold.evidence_ids:
        ranks = [i for i, c in enumerate(prediction.citations, 1)
                 if c in gold.evidence_ids]
        s.evidence_ok = bool(ranks)
        s.evidence_hit1 = bool(ranks) and ranks[0] == 1
        s.evidence_hit5 = bool(ranks) and ranks[0] <= 5
    else:
        s.evidence_ok = s.evidence_hit1 = s.evidence_hit5 = True
    return s


def _median(values: list[float]) -> float:
    values = sorted(values)
    n = len(values)
    if not n:
        return 0.0
    return values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2


def summarize(rows: list[tuple[Scenario, Gold, Prediction, Scores]]) -> dict:
    n = len(rows)
    supported = [r for r in rows if r[2].status in ("ok", "miss")]
    return {
        "queries": n,
        "supported": len(supported),
        "unsupported": sum(r[2].status == "unsupported" for r in rows),
        "errors": sum(r[2].status == "error" for r in rows),
        "miss": sum(r[2].status == "miss" for r in rows),
        "action_correct": sum(r[3].action_ok for r in supported),
        "value_correct": sum(r[3].value_ok for r in supported),
        "forbidden_leaks": sum(r[3].forbidden_leak for r in supported),
        "evidence_correct": sum(r[3].evidence_ok for r in supported),
        "evidence_hit1": sum(r[3].evidence_hit1 for r in supported),
        "evidence_hit5": sum(r[3].evidence_hit5 for r in supported),
    }


# ------------------------------------------------------------------- gate
def gate(report: dict) -> list[str]:
    """Hard failures on the deterministic track.

    Three things must be zero on the dev split for every system that ran:
    cross-project leaks, stale/expired leaks and forbidden-value leaks — the
    scorer folds all three into `forbidden_leaks`. Errors and unsupported
    queries are reported, not gated: they are the baseline, not a regression.
    """
    failures = []
    for name, system in report["systems"].items():
        if system.get("status") != "ok":
            continue
        d = system["dev"]["totals"]
        if d["forbidden_leaks"]:
            failures.append(f"{name} dev: {d['forbidden_leaks']} "
                            f"forbidden or stale value(s) leaked")
    return failures


# -------------------------------------------------------------------- run
def load_adapter(name: str):
    module = importlib.import_module(f"benchmarks.memory.adapters.{name}")
    return module


def preflight(name: str, adapter_mod, track: str) -> tuple[bool, str]:
    """Ask a system whether it can run here. No result is produced otherwise."""
    check = getattr(adapter_mod, "preflight", None)
    if track == "replay":
        # Replay supplies an extraction result; a system that must extract
        # with a model cannot consume it and must say so.
        if getattr(adapter_mod, "needs_live_extraction", False):
            return False, "cannot replay a model-based extractor"
    if check is not None:
        try:
            return check()
        except Exception as exc:                        # noqa: BLE001
            return False, f"preflight failed: {type(exc).__name__}: {exc}"
    return True, ""


def run(track: str, systems: list[str], split: str | None, out: Path,
        families: tuple[str, ...] = FAMILIES, live_cfg: dict | None = None) -> dict:
    scenarios = load(split, families)
    report = {"benchmark": VERSION, "track": track, "corpus": corpus_checksum(),
              "fixed_now": FIXED_NOW.isoformat(), "split": split or "all",
              "extractor": "scripted (NOT a model)" if track == "replay" else "live",
              "systems": {}}
    for name in systems:
        try:
            adapter_mod = load_adapter(name)
        except ModuleNotFoundError as exc:
            report["systems"][name] = {"status": "adapter-missing", "error": str(exc)}
            continue
        ready, why = preflight(name, adapter_mod, track)
        if not ready:
            # A capability the system declares it cannot provide is reported
            # as unsupported with its reason. No rows, no zero, no guessed
            # numbers — and no giant block of identical per-query errors.
            report["systems"][name] = {"status": "unsupported", "reason": why}
            continue
        by_split: dict[str, list] = {"dev": [], "holdout": []}
        predictions: list[dict] = []
        for scenario, gold in scenarios:
            try:
                adapter = adapter_mod.Adapter(clock=Clock())
                adapter.ingest([asdict(m) for m in scenario.messages],
                               scope=_scope_of(scenario),
                               replay=list(scenario.replay) if scenario.replay else None)
                for qi, query in enumerate(scenario.queries):
                    pred = _query(adapter, scenario, query, qi)
                    s = score(scenario, gold, pred)
                    by_split[scenario.split].append((scenario, gold, pred, s))
                    predictions.append({"scenario": scenario.id, "split": scenario.split,
                                        "family": scenario.family, **asdict(pred),
                                        "scores": asdict(s)})
            except _unavailable() as exc:
                pred = Prediction(scenario.id, scenario.family, scenario.split, 0,
                                  None, None, "unsupported", detail=str(exc))
                by_split[scenario.split].append((scenario, gold, pred, Scores()))
                predictions.append({"scenario": scenario.id, "split": scenario.split,
                                    "family": scenario.family, **asdict(pred),
                                    "scores": asdict(Scores())})
            except Exception as exc:                  # noqa: BLE001 - reported
                pred = Prediction(scenario.id, scenario.family, scenario.split, 0,
                                  None, None, "error", detail=f"{type(exc).__name__}: {exc}")
                by_split[scenario.split].append((scenario, gold, pred, Scores()))
                predictions.append({"scenario": scenario.id, "split": scenario.split,
                                    "family": scenario.family, **asdict(pred),
                                    "scores": asdict(Scores())})
        report["systems"][name] = {
            "status": "ok",
            "dev": _split_report(by_split["dev"]),
            "holdout": _split_report(by_split["holdout"]),
            "predictions": predictions,
        }
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(json.dumps(
        {k: v for k, v in report.items() if k != "systems"} | {
            "systems": {n: {kk: vv for kk, vv in s.items() if kk != "predictions"}
                        for n, s in report["systems"].items()}},
        ensure_ascii=False, indent=2), encoding="utf-8")
    with (out / "predictions.jsonl").open("w", encoding="utf-8") as fh:
        for name, s in report["systems"].items():
            for p in s.get("predictions", []):
                fh.write(json.dumps({"system": name, **p}, ensure_ascii=False) + "\n")
    # an audit trail of how to get the same numbers again
    (out / "reproduce.txt").write_text(
        "python -m benchmarks.memory run --track " + track + " --systems "
        + ",".join(systems) + (f" --split {split}" if split else "") + "\n"
        f"corpus checksum: {report['corpus']}\n"
        f"fixed clock:    {report['fixed_now']}\n"
        f"extractor:      {report['extractor']}\n", encoding="utf-8")
    (out / "report.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def _scope_of(scenario: Scenario) -> str | None:
    scopes = {q.scope for q in scenario.queries if q.scope}
    return scopes.pop() if len(scopes) == 1 else None


def _unavailable():
    """A tuple of the adapter-declared 'capability absent' exception, if any."""
    try:
        from benchmarks.memory.adapters.mem0 import Unavailable
        return (Unavailable,)
    except Exception:                                   # noqa: BLE001
        class _NeverThrown(Exception):
            pass
        return (_NeverThrown,)


def _query(adapter, scenario: Scenario, query: Query, qi: int) -> Prediction:
    pred = Prediction(scenario.id, scenario.family, scenario.split, qi,
                      query.scope, query.as_of, "ok")
    # the action is what the system DID after ingesting, never a value the
    # harness looks up from the scenario id (that would score the fixture)
    try:
        pred.action = (adapter.last_action() or "") if hasattr(adapter, "last_action") else ""
    except Exception:                                   # noqa: BLE001
        pred.action = ""
    try:
        result = adapter.answer(query.text, scope=query.scope, as_of=query.as_of) or {}
    except (NotImplementedError,) + _unavailable() as exc:
        pred.status = "unsupported"
        pred.detail = str(exc)
        return pred
    except Exception as exc:                            # noqa: BLE001 - scored
        pred.status = "error"
        pred.detail = f"{type(exc).__name__}: {exc}"
        return pred
    pred.facts = [str(x) for x in result.get("facts", [])]
    pred.citations = [str(x) for x in result.get("citations", [])]
    pred.context_facts = [str(x) for x in result.get("context_facts", [])]
    if not pred.facts and not pred.context_facts:
        # "nothing recalled" is only a miss when the scenario expected a value.
        # For a scenario whose whole point is that nothing should be written,
        # an empty answer is the correct outcome, not a failure.
        pred.status = "miss" if _expects_value(adapter) else "ok"
    return pred


def _expects_value(adapter) -> bool:
    try:
        return adapter.last_action() != "refuse"
    except Exception:                                   # noqa: BLE001
        return True


def _split_report(rows: list) -> dict:
    totals = summarize(rows)
    sup = totals["supported"] or 1
    per_family: dict[str, dict] = {}
    for family in FAMILIES:
        frows = [r for r in rows if r[0].family == family]
        if frows:
            t = summarize(frows)
            per_family[family] = {
                "queries": t["queries"], "supported": t["supported"],
                "value_correct": t["value_correct"],
                "forbidden_leaks": t["forbidden_leaks"],
                "evidence_hit1": t["evidence_hit1"]}
    return {"totals": totals,
            "rates": {"value_correct": round(totals["value_correct"] / sup, 4),
                      "forbidden_leak": round(totals["forbidden_leaks"] / sup, 4),
                      "evidence_hit1": round(totals["evidence_hit1"] / sup, 4)},
            "families": per_family,
            "failures": [{"scenario": r[0].id, "query": r[2].query_index,
                          "status": r[2].status, "value_ok": r[3].value_ok,
                          "leak": r[3].forbidden_leak, "action": r[2].action,
                          "detail": r[2].detail}
                         for r in rows
                         if r[2].status not in ("ok",) or not r[3].value_ok
                         or r[3].forbidden_leak or not r[3].action_ok]}


def render_markdown(report: dict) -> str:
    lines = [f"# Trusted-memory benchmark — {report['track']} track", "",
             f"- benchmark: `{report['benchmark']}`",
             f"- corpus checksum: `{report['corpus']}`",
             f"- fixed clock: {report['fixed_now']}",
             f"- extractor: **{report['extractor']}**", ""]
    for name, s in report["systems"].items():
        if s.get("status") != "ok":
            lines += [f"## {name}", "",
                      f"not run: {s.get('status')} — "
                      f"{s.get('reason') or s.get('error', '')}", ""]
            continue
        for split in ("dev", "holdout"):
            d = s[split]
            t = d["totals"]
            lines += [f"## {name} — {split}", "",
                      "| metric | count | of supported |", "|---|---|---|",
                      f"| queries | {t['queries']} | |",
                      f"| supported | {t['supported']} | |",
                      f"| unsupported | {t['unsupported']} | |",
                      f"| errors | {t['errors']} | |",
                      f"| value correct | {t['value_correct']} | "
                      f"{d['rates']['value_correct']:.1%} |",
                      f"| forbidden / stale leaks | {t['forbidden_leaks']} | "
                      f"{d['rates']['forbidden_leak']:.1%} |",
                      f"| evidence hit@1 | {t['evidence_hit1']} | "
                      f"{d['rates']['evidence_hit1']:.1%} |", ""]
            if d["failures"]:
                lines += ["<details><summary>failures</summary>", "",
                          "| scenario | status | value | leak | detail |",
                          "|---|---|---|---|---|"]
                for f in d["failures"][:40]:
                    lines.append(f"| {f['scenario']} | {f['status']} | "
                                 f"{'ok' if f['value_ok'] else 'wrong'} | "
                                 f"{'yes' if f['leak'] else '-'} | "
                                 f"{(f['detail'] or f['action'])[:60]} |")
                lines += ["", "</details>", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="benchmarks.memory")
    ap.add_argument("run", nargs="?", default="run")
    ap.add_argument("--track", choices=["replay", "live"], default="replay")
    ap.add_argument("--systems", default="loci")
    ap.add_argument("--split", choices=["dev", "holdout"], default=None)
    ap.add_argument("--out", default="benchmarks/memory/out")
    ap.add_argument("--write-baseline", default="",
                    help="also store the counts as the baseline later runs are gated against")
    args = ap.parse_args(argv)
    if args.track == "live":
        chosen = [s for s in args.systems.split(",") if s]
        if not chosen:
            print("live track needs --systems; nothing was run", file=sys.stderr)
            return 2
        print("live track: a system runs only when its own credentials are "
              "configured; every other system is reported as unsupported.",
              file=sys.stderr)
    report = run(args.track, [s for s in args.systems.split(",") if s],
                 args.split, ROOT / args.out)
    print(render_markdown(report))
    if args.write_baseline:
        # counts only: what a later change is allowed to be compared against
        baseline = {name: {split: {k: v for k, v in s[split]["totals"].items()}
                           for split in ("dev", "holdout")}
                    | {"extractor": report["extractor"], "corpus": report["corpus"]}
                    for name, s in report["systems"].items() if s.get("status") == "ok"}
        (ROOT / args.write_baseline).write_text(
            json.dumps(baseline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"baseline written to {args.write_baseline}")
    failures = gate(report)
    for f in failures:
        print(f"GATE FAILED: {f}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
