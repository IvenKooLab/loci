# loci memory — reproducible benchmark report

Synthetic data only. No real chats, credentials or private vaults are used. Every figure below comes from a checked-in run file.

## What is being measured

- **Replay** (`python -m benchmarks.memory run --track replay`): a scripted extractor supplies the facts, so this measures governance — what is written, refused, superseded, and what answers at a given instant. Retrieval runs through loci's production index and timeline, with deterministic token-hash vectors in place of a paid embedder; no benchmark-only ranking is used. It says nothing about model extraction.
- **Live** (`--track live`): each system is preflighted. A system runs only with its own credentials; every other one is reported as unsupported with the exact missing setting. No result is fabricated and no percentage is shown for a system that did not run.
- **Retrieval** (`python -m benchmarks.retrieval_compare`): the same documents and questions through two keyword systems.

### Memory — fixed clock 2026-06-01T00:00:00+00:00

corpus checksum `23205d23b53a421a`

| system | split | supported | unsupported | errors | value correct | forbidden/stale leaks | evidence hit@1 |
|---|---|---:|---:|---:|---:|---:|---:|
| loci | dev | 52 | 0 | 0 | 51 | 0 | 49 |
| loci | holdout | 34 | 0 | 0 | 31 | 0 | 31 |

An `unsupported` query is a capability the system declared it lacks. It is never folded into `miss`, and neither is `error`.

### Retrieval

- loci-vault: evidence hit@1 5/5, MRR 1.0, p50 0.024 ms, p95 0.043 ms (n=5)
- bm25: evidence hit@1 5/5, MRR 1.0, p50 0.019 ms, p95 0.024 ms (n=5)
- qmd: unsupported — 'qmd' is not installed — no result reported

### Deliberately not reported

No composite total score. No extraction precision/recall without a live model. No competitor result without its configured credentials (a package being installed is not the same as being runnable). Unsupported systems are listed with the reason, not scored as zero and not quietly dropped.
