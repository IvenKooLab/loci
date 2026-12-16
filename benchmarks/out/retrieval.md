# Offline retrieval comparison

corpus: `tests/fixtures/obsidian-vault` · questions: 5 · k: 5

judgement: file = right source; evidence = file + section + quote

| system | status | file@1 | file@5 | evidence@1 | evidence@5 | MRR | p50 ms | p95 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| loci-vault | ok | 5 | 5 | 5 | 5 | 1.0 | 0.019 | 0.042 |
| bm25 | ok | 5 | 5 | 5 | 5 | 1.0 | 0.017 | 0.029 |
| qmd | unsupported | — | — | — | — | — | — | — |

Unsupported means the package is absent or has no adapter here; it is never scored as zero and never hidden.
