# loci memory — reproducible benchmark report

Synthetic data only. No real chats, credentials or private vaults are used. Every figure below comes from a checked-in run file.

## What is being measured

- **Replay** (`python -m benchmarks.memory run --track replay`): a scripted extractor supplies the facts, so this measures governance — what is written, refused, superseded, and what answers at a given instant. It says nothing about model extraction.
- **Live** (`--track live`): skipped without credentials. No result is fabricated and no percentage is shown for a system that did not run.
- **Retrieval** (`python -m benchmarks.retrieval_compare`): the same documents and questions through two keyword systems.

### Memory — fixed clock 2026-06-01T00:00:00+00:00

corpus checksum `23205d23b53a421a`

| system | split | supported | unsupported | errors | value correct | forbidden/stale leaks | evidence hit@1 |
|---|---|---:|---:|---:|---:|---:|---:|
| loci | dev | 52 | 0 | 0 | 52 | 0 | 50 |
| loci | holdout | 34 | 0 | 0 | 34 | 0 | 34 |

An `unsupported` query is a capability the system declared it lacks. It is never folded into `miss`, and neither is `error`.

### Retrieval

- loci-vault: evidence hit@1 5/5, MRR 1.0, p50 0.019 ms, p95 0.042 ms (n=5)
- bm25: evidence hit@1 5/5, MRR 1.0, p50 0.017 ms, p95 0.029 ms (n=5)
- qmd: unsupported — 'qmd' is not installed — no result reported

### Deliberately not reported

No composite total score. No extraction precision/recall without a live model. No Mem0, QMD or Basic Memory result while those packages are absent from this environment. Unsupported systems are listed, not scored as zero and not quietly dropped.
