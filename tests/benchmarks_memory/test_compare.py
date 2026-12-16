"""Public comparison: honest about what ran and what did not."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks import report
from benchmarks import retrieval_compare as rc


def test_both_keyword_systems_are_scored_on_the_same_questions():
    r = rc.run(["loci-vault", "bm25", "qmd"])
    assert r["questions"] == 5
    a, b = r["systems"]["loci-vault"], r["systems"]["bm25"]
    for s in (a, b):
        assert s["status"] == "ok"
        assert s["evidence_hit1"] == s["evidence_hit5"] == 5
        assert s["mrr"] == 1.0
        assert s["latency_ms"]["n"] == 5
        assert s["latency_ms"]["p50"] <= s["latency_ms"]["p95"]


def test_qmd_is_unsupported_not_zero():
    r = rc.run(["qmd"])
    s = r["systems"]["qmd"]
    assert s["status"] == "unsupported" and "no result reported" in s["reason"]
    assert "evidence_hit1" not in s


def test_file_hit_is_judged_separately_from_evidence_hit():
    """A hit in the right file but the wrong section must not count as evidence."""
    case = {"source": "Projects/传感器决策.md", "section": "wrong section",
            "evidence": "BME280 长期湿度读数漂移"}
    hit = {"source": "Projects/传感器决策.md", "section": "温室项目 > 传感器选型",
           "text": "选用 SHT45，因为 BME280 长期湿度读数漂移"}
    assert rc._match(hit, case, rc.VAULT, evidence=False)
    assert not rc._match(hit, case, rc.VAULT, evidence=True)


def test_an_unknown_system_is_not_silently_dropped():
    r = rc.run(["not-a-system"])
    assert r["systems"]["not-a-system"]["status"] == "unsupported"


def test_report_never_fabricates_a_live_result():
    text = report.render({}, {})
    assert "No composite total score" in text
    assert "runs only with its own credentials" in text
    assert "No result is fabricated" in text
    assert "| loci | dev |" not in text          # no invented table


def test_report_strips_absolute_paths():
    # _safe is applied at load time; a reason containing a private path must
    # not survive into the published text
    loaded = report._safe({"reason": "cannot read /Users/someone/secret/qmd"})
    assert loaded["reason"] == "cannot read <path>"
    text = report.render(
        {"fixed_now": "x", "systems": {"loci": {"status": "ok",
          "dev": {"totals": {"supported": 1, "unsupported": 0, "errors": 0,
                             "value_correct": 1, "forbidden_leaks": 0,
                             "evidence_hit1": 1}}, "holdout": {"totals": {}}}}},
        {"questions": 1, "systems": {"qmd": {"status": "unsupported",
                                             "reason": "not installed"}}})
    assert "unsupported — not installed" in text


def test_report_writes_the_file(capsys):
    root = Path(__file__).resolve().parents[2]
    out = "benchmarks/out/PUBLIC-test.md"
    assert report.main(["--memory", "benchmarks/memory/baseline.json",
                        "--retrieval", "benchmarks/out/retrieval.json",
                        "--out", out]) == 0
    assert (root / out).is_file()
    (root / out).unlink()
    assert "reproducible benchmark report" in capsys.readouterr().out


def test_mem0_is_unsupported_with_the_exact_missing_settings(monkeypatch):
    from benchmarks.memory.adapters import mem0
    for name in ("MEM0_LLM_BASE_URL", "MEM0_LLM_API_KEY", "MEM0_LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    # Never point a vendor library's HOME inside the checkout: mem0 and its
    # dependencies write machine-specific state there, which then ends up in
    # a commit. Use a real temp directory.
    import shutil
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="loci-mem0-test-"))
    try:
        monkeypatch.setenv("MEM0_HOME", str(tmp))
        ready, why = mem0.preflight()
        assert not ready
        # CI does not install the optional competitor package; a developer
        # machine might. Both must be reported honestly, neither fabricated.
        if "not installed" in why:
            assert "mem0ai" in why
        else:
            assert "missing" in why and "MEM0_LLM_API_KEY" in why
            assert "no extraction is possible" in why
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_live_reports_unsupported_instead_of_fabricating_a_score(tmp_path, monkeypatch):
    from benchmarks.memory import __main__ as bm
    import benchmarks.memory.adapters.mem0 as mem0
    monkeypatch.setattr(mem0, "preflight",
                        lambda: (False, "missing MEM0_LLM_API_KEY"))
    report = bm.run("live", ["mem0"], None, tmp_path)
    system = report["systems"]["mem0"]
    assert system["status"] == "unsupported"
    assert system["reason"] == "missing MEM0_LLM_API_KEY"
    assert "dev" not in system and "holdout" not in system


def test_replay_never_pretends_a_model_extractor_can_consume_supplied_facts(tmp_path):
    from benchmarks.memory import __main__ as bm
    report = bm.run("replay", ["mem0"], "dev", tmp_path)
    assert report["systems"]["mem0"]["status"] == "unsupported"
    assert "cannot replay" in report["systems"]["mem0"]["reason"]
