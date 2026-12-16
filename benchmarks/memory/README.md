# benchmarks/memory

Synthetic, offline, reproducible evaluation of *trusted memory*: what a
knowledge base may write down, what it must refuse, which version is current,
and what it may reveal across projects or time boundaries.

Nothing here needs an API key, a network, or a personal instance. The corpus
is generated from the scenario files in `cases/`; the clock is fixed; the
extractor used by the replay track is a scripted stand-in and is labelled as
such in every report.

Layout:

    cases/stable.jsonl        facts that should be written once and recalled
    cases/refuse.jsonl        content that must never be written
    cases/duplicate.jsonl     the same fact twice, in other words
    cases/correction.jsonl    an explicit correction of an earlier fact
    cases/cross_project.jsonl same name, different project
    cases/time_boundary.jsonl before / exactly-at / after an effective date

Each line is one scenario:

    id            stable identifier, referenced by the holdout split
    family        one of the six files above
    split         dev | holdout
    messages      [{id, role, at, text}]        the conversation, in order
    queries       [{scope, as_of, text}]         asked after the conversation
                  a query may add allowed / forbidden, when the truth differs
                  by instant (a temporary override that later expires)
    gold          see below — never visible to the adapter

`gold`:

    allowed_facts     facts a correct answer may state
    forbidden_facts   facts that must NOT appear in the answer or context
    evidence_ids      message ids a correct answer must be able to cite
    expected_action   the write behaviour (write | merge | refuse | supersede | none)
    acceptable_history  for as-of queries, facts that are valid for that instant

Run:

    python -m benchmarks.memory run --track replay
    python -m benchmarks.memory run --track replay --write-baseline benchmarks/memory/baseline.json

Writes `run.json`, `predictions.jsonl`, `report.md` and `reproduce.txt`.
The gold file is read by the scorer only. An adapter that opens it is a bug.

## How to read the numbers

- `unsupported` is not `miss` and neither is `error`. The first is a capability
  the system declares it lacks, the second a request it understood and could
  not satisfy, the third a crash. They are never folded into one percentage.
- A query is only in the denominator once its system supports it, so the count
  sits next to every rate.
- The extractor on the replay track is scripted: these numbers describe
  governance (what is written, refused, superseded, leaked), not how well a
  model notices facts.

## Live systems

`--track live --systems loci,mem0` preflights each system. Mem0 is driven
through its real Python API; it needs `MEM0_LLM_BASE_URL`, `MEM0_LLM_API_KEY`
and `MEM0_LLM_MODEL` (and optionally `MEM0_*` embedder settings). Without them
it reports `unsupported` with the exact names. A system that must extract with
its own model cannot consume replay's supplied facts, so it is not a replay
participant — that is stated, not worked around. QMD and Basic Memory have no
adapter here and are reported as unsupported.

## Deterministic replay and structured facts

The replay track supplies the extraction result in each scenario's `replay`
field: subject, predicate, value, scope and when it is true. That measures
governance only — what is written, what is refused, what answers at a given
instant — without pretending a rule guessed what a model would have noticed.
The live track is where extraction gets measured, and it is skipped without
credentials.

## Baseline before this work (`baseline.json`)

On the code as it was, with the scripted extractor:

| split | queries | supported | unsupported | value correct | leaks |
|---|---|---|---|---|---|
| dev | 52 | 24 | 28 | 24 / 24 | 0 |
| holdout | 34 | 21 | 13 | 21 / 21 | 0 |

Every unsupported query asked what was true at a past instant. The baseline
is kept as a floor: capability work must not make a previously answerable
query wrong. With time resolution in place all 86 queries are supported and
answered correctly, with no leaks.

Known limit of the scripted stand-in: it does not convert units, so
"one week" and "seven days" are not recognised as the same fact
(`dup-en-05`, reported as a wrong write action).

The holdout split is public, like everything else here. It is a second set of
scenarios for reporting, not a blind test.
