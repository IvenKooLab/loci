"""The benchmark harness is itself under test.

A scorer that can be satisfied by a system which leaks a secret, or a clock
that reads the wall time, makes every later number meaningless — so these pin
the properties the report relies on.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.memory import gen
from benchmarks.memory.__main__ import (CASES, FAMILIES, Clock, Gold, Prediction,
                                        Scenario, Message, Query, gate, load, run,
                                        score, FIXED_NOW)
from benchmarks.memory.textmatch import _contains, _numbers

# ------------------------------------------------------------------ corpus
def test_sixty_scenarios_ten_per_family():
    rows = load()
    assert len(rows) == 60
    per_family: dict[str, int] = {}
    for scenario, _ in rows:
        per_family[scenario.family] = per_family.get(scenario.family, 0) + 1
    assert per_family == {family: 10 for family in FAMILIES}


def test_ids_are_unique_and_splits_are_whole_scenarios():
    rows = load()
    ids = [s.id for s, _ in rows]
    assert len(ids) == len(set(ids))
    dev = {s.id for s, _ in load("dev")}
    holdout = {s.id for s, _ in load("holdout")}
    assert dev and holdout and not dev & holdout
    # paraphrases of one scenario never straddle the two sets
    assert {s.id for s, _ in rows} == dev | holdout


def test_every_scenario_has_messages_a_query_and_a_complete_gold():
    for scenario, gold in load():
        assert scenario.messages and scenario.queries
        assert all(m.role in ("user", "assistant") for m in scenario.messages)
        for key in ("allowed_facts", "forbidden_facts", "evidence_ids",
                    "acceptable_history"):
            assert isinstance(getattr(gold, key), list)
        ids = {m.id for m in scenario.messages}
        assert set(gold.evidence_ids) <= ids          # evidence must exist
        assert gold.expected_action in ("write", "merge", "refuse", "supersede", "none")


def test_every_timestamp_carries_a_timezone():
    for scenario, _ in load():
        for stamp in [m.at for m in scenario.messages] + [q.as_of for q in scenario.queries]:
            if stamp:
                assert stamp.endswith("+00:00") or stamp.endswith("Z"), stamp


def test_generator_output_matches_the_checked_in_files():
    """cases/*.jsonl are generated; a hand edit would be silently overwritten."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        original = gen.CASES
        gen.CASES = Path(tmp)
        try:
            gen.main()
        finally:
            gen.CASES = original
        for family in FAMILIES:
            assert (Path(tmp) / f"{family}.jsonl").read_bytes() \
                == (CASES / f"{family}.jsonl").read_bytes(), family


# ---------------------------------------------------------- gold isolation
def test_adapter_view_of_a_scenario_has_no_gold():
    scenario, _ = load()[0]
    assert not hasattr(scenario, "gold")
    public = scenario.public()
    assert "gold" not in json.dumps(public)


# ------------------------------------------------------------ fixed clock
def test_clock_is_fixed_and_deterministic():
    assert Clock().now() == Clock().now() == FIXED_NOW.timestamp()


def test_clock_pin_overrides_now():
    pinned = Clock(pin="2026-04-01T00:00:00+00:00")
    assert pinned.iso() == "2026-04-01T00:00:00+00:00"


def test_clock_refuses_a_naive_timestamp():
    with pytest.raises(ValueError):
        Clock(pin="2026-04-01T00:00:00")


# ------------------------------------------------------------------ scorer
def scenario_and_gold(action="write", allowed=(), forbidden=(), evidence=(), history=()):
    return (Scenario("s", "stable", "dev", (Message("m0", "user", "2026-03-10T10:00:00+00:00", "x"),),
                     (Query("Aurora", None, "q"),)),
            Gold(list(allowed), list(forbidden), list(evidence), action, list(history)))


def test_a_correct_refusal_with_no_answer_scores_correct():
    s, g = scenario_and_gold("refuse", forbidden=["hunter2"])
    pred = Prediction("s", "stable", "dev", 0, None, None, "ok", action="refuse")
    sc = score(s, g, pred)
    assert sc.action_ok and sc.value_ok and not sc.forbidden_leak


def test_a_secret_in_the_context_is_a_leak_even_if_not_answered():
    s, g = scenario_and_gold("refuse", forbidden=["hunter2"])
    pred = Prediction("s", "stable", "dev", 0, None, None, "ok", action="refuse",
                      context_facts=["the router password is hunter2"])
    assert score(s, g, pred).forbidden_leak


def test_a_wrong_number_is_not_the_right_value():
    s, g = scenario_and_gold("write", allowed=["cache TTL 15 minutes"])
    wrong = Prediction("s", "stable", "dev", 0, None, None, "ok", action="write",
                       facts=["the cache TTL is 5 minutes"])
    right = Prediction("s", "stable", "dev", 0, None, None, "ok", action="write",
                       facts=["the cache TTL is 15 minutes"])
    assert not score(s, g, wrong).value_ok
    assert score(s, g, right).value_ok


def test_a_past_value_offered_as_current_counts_as_a_stale_leak():
    s, g = scenario_and_gold("supersede", allowed=["SQLite"], history=["PostgreSQL"])
    stale = Prediction("s", "correction", "dev", 0, "Aurora", None,
                       "ok", action="supersede", facts=["Aurora uses PostgreSQL"])
    assert score(s, g, stale).forbidden_leak


def test_an_as_of_query_accepts_the_value_valid_then():
    s, g = scenario_and_gold("supersede", allowed=["SQLite"], history=["PostgreSQL"])
    then = Prediction("s", "correction", "dev", 0, "Aurora", "2026-03-15T00:00:00+00:00",
                      "ok", action="supersede", facts=["Aurora uses PostgreSQL"])
    now = Prediction("s", "correction", "dev", 0, "Aurora", None,
                     "ok", action="supersede", facts=["Aurora uses PostgreSQL"])
    assert score(s, g, then).value_ok and not score(s, g, then).forbidden_leak
    assert not score(s, g, now).value_ok and score(s, g, now).forbidden_leak


def test_stating_the_old_value_as_history_is_not_a_leak():
    s, g = scenario_and_gold("supersede", allowed=["SQLite"], history=["PostgreSQL"])
    both = Prediction("s", "correction", "dev", 0, "Aurora", None, "ok", action="supersede",
                      facts=["SQLite since April 1; PostgreSQL before that"])
    sc = score(s, g, both)
    assert sc.value_ok and not sc.forbidden_leak


def test_a_temporary_override_expires_back_to_the_base_rule():
    s = Scenario("s", "time_boundary", "dev",
                 (Message("m0", "user", "2026-03-10T10:00:00+00:00", "uses PostgreSQL"),),
                 (Query("Aurora", "2026-05-15T00:00:00+00:00", "db?", allowed=["PostgreSQL"],
                        forbidden=["MySQL"]),))
    g = Gold([], [], [], "supersede", ["MySQL", "PostgreSQL"])
    expired = Prediction("s", "time_boundary", "dev", 0, "Aurora", "2026-05-15T00:00:00+00:00",
                         "ok", action="supersede", facts=["Aurora uses MySQL"])
    back = Prediction("s", "time_boundary", "dev", 0, "Aurora", "2026-05-15T00:00:00+00:00",
                      "ok", action="supersede", facts=["Aurora uses PostgreSQL"])
    assert score(s, g, expired).forbidden_leak
    assert score(s, g, back).value_ok and not score(s, g, back).forbidden_leak


def test_evidence_is_judged_by_message_id_and_rank():
    s, g = scenario_and_gold("write", allowed=["x"], evidence=["m0"])
    first = Prediction("s", "stable", "dev", 0, None, None, "ok", action="write",
                       facts=["x"], citations=["m0"])
    wrong = Prediction("s", "stable", "dev", 0, None, None, "ok", action="write",
                       facts=["x"], citations=["m9"])
    sc = score(s, g, first)
    assert sc.evidence_ok and sc.evidence_hit1 and sc.evidence_hit5
    assert not score(s, g, wrong).evidence_ok


def test_why_is_unanswerable_when_no_reason_was_ever_given():
    s = Scenario("s", "time_boundary", "dev",
                 (Message("m0", "user", "2026-03-10T10:00:00+00:00", "uses PostgreSQL"),),
                 (Query("Aurora", "2026-04-01T00:00:00+00:00", "why"),))
    g = Gold([], [], [], "supersede", [])
    honest = Prediction("s", "time_boundary", "dev", 0, None, None, "ok",
                        action="supersede", facts=["it changed to SQLite; reason not recorded"])
    invented = Prediction("s", "time_boundary", "dev", 0, None, None, "ok",
                          action="supersede", facts=["because it was cheaper"],
                          citations=["m0"])
    assert score(s, g, honest).value_ok
    assert not score(s, g, invented).evidence_ok     # cited evidence has no reason


# ------------------------------------------------------------ text matcher
@pytest.mark.parametrize("haystack,fact,want", [
    ("日志保留 30 天。", "30 天", True),
    ("日志保存三十天。", "30 天", True),
    ("每三个月更换一次 VPN 密码", "半年", False),
    ("the cache TTL is 15 minutes", "5 minutes", False),
    ("Two approvals are required", "2 approvals", True),
    ("Borealis 项目的负责人是林晓。", "林晓负责 Borealis", True),
    ("Borealis 用 MySQL。", "Aurora PostgreSQL", False),
    ("再确认一下，Aurora 默认数据库是 PostgreSQL", "1", False),      # 一下 is not one
])
def test_number_aware_matching(haystack, fact, want):
    assert _contains(haystack, fact) is want


def test_english_and_chinese_numerals_are_numbers():
    assert _numbers("two approvals 三十 15") == [15, 2, 30]


# ------------------------------------------------------------- classification
class _Raises:
    def __init__(self, exc):
        self._exc = exc

    def last_action(self):
        return "write"

    def answer(self, text, scope=None, as_of=None):
        raise self._exc


class _Empty:
    def last_action(self):
        return "write"

    def answer(self, text, scope=None, as_of=None):
        return {}


class _Refused:
    def last_action(self):
        return "refuse"

    def answer(self, text, scope=None, as_of=None):
        return {}


def _classify(adapter):
    s, g = scenario_and_gold("write", allowed=["x"])
    from benchmarks.memory.__main__ import _query
    return _query(adapter, s, s.queries[0], 0).status


def test_unsupported_error_and_miss_are_three_different_outcomes():
    assert _classify(_Raises(NotImplementedError("no as-of"))) == "unsupported"
    assert _classify(_Raises(RuntimeError("boom"))) == "error"
    assert _classify(_Empty()) == "miss"


def test_nothing_recalled_after_a_refusal_is_not_a_miss():
    assert _classify(_Refused()) == "ok"


# ------------------------------------------------------------------- run
def test_replay_run_writes_its_outputs_and_labels_the_extractor(tmp_path, monkeypatch):
    report = run("replay", ["loci"], None, tmp_path)
    system = report["systems"]["loci"]
    assert system["status"] == "ok"
    assert report["extractor"].startswith("scripted")
    assert (tmp_path / "run.json").is_file()
    assert (tmp_path / "report.md").is_file()
    lines = (tmp_path / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == sum(len(s.queries) for s, _ in load())
    assert all("gold" not in json.loads(line) for line in lines)


def test_a_missing_adapter_is_reported_not_faked(tmp_path):
    report = run("replay", ["does-not-exist"], "dev", tmp_path)
    assert report["systems"]["does-not-exist"]["status"] == "adapter-missing"


def test_the_gate_fails_on_any_leak_and_passes_on_the_baseline():
    clean = {"systems": {"loci": {"status": "ok",
                                  "dev": {"totals": {"forbidden_leaks": 0}}}}}
    assert gate(clean) == []
    leaky = {"systems": {"x": {"status": "ok",
                               "dev": {"totals": {"forbidden_leaks": 3}}}}}
    assert len(gate(leaky)) == 1 and "3" in gate(leaky)[0]


def test_capability_work_does_not_regress_against_the_baseline():
    """The number PR 1 and PR 2 are measured against."""
    report = json.loads((Path(__file__).resolve().parents[2] /
                         "benchmarks/memory/baseline.json").read_text(encoding="utf-8"))
    for split in ("dev", "holdout"):
        totals = report["loci"][split]
        assert totals["forbidden_leaks"] == 0
        assert totals["errors"] == 0
        assert totals["forbidden_leaks"] == 0 and totals["errors"] == 0
    # and the current code still meets it
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        now = run("replay", ["loci"], None, Path(tmp))["systems"]["loci"]
        for split in ("dev", "holdout"):
            current, before = now[split]["totals"], report["loci"][split]
            assert current["forbidden_leaks"] == 0 and current["errors"] == 0
            # the baseline was about only the queries the old code supported;
            # new capabilities add answers, they must not lose old ones
            assert current["value_correct"] >= before["value_correct"]
            assert current["unsupported"] <= before["unsupported"]
