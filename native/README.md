# loci (native)

A native build of [loci](https://github.com/IvenKooLab/loci): the same hybrid
retrieval pipeline, with no Python runtime to install.

**Status:** the retrieval core, CLI, MCP server, local console and Tauri shell
are available. The native build implements a subset of the Python interface;
it does not yet provide harness file browsing or digest generation.

**MCP is the primary interface.** loci is listed as an MCP server (Glama and
elsewhere) and that is how it is meant to be used: mount it in Claude Desktop,
Cursor, Cline or any other host and the assistant gets the knowledge base as
tools. A console or a desktop shell are alternate front-ends to the same index
— never a requirement, never a replacement.

```json
{
  "mcpServers": {
    "loci": { "command": "/path/to/loci-mcp", "args": ["--config", "/path/to/config.toml"] }
  }
}
```

Tools: `brain_search` (hybrid retrieval, cited excerpts), `brain_stats` (what is
indexed), `brain_harness` (harness discovery), and `brain_ingest` (pick up
edited notes). Resources: `brain://stats` plus
one `brain://note/<urlencoded path>` per source file. Prompts: `brain-briefing`,
`contradiction-check`.

## Why a native build

The Python build depends on `chromadb` (a large native wheel) and an
interpreter, which makes "download and run" a multi-step install on Windows and
macOS. The retrieval half of loci is a few hundred lines of well-specified
behaviour, so it ports cleanly — and the index becomes one SQLite file instead
of a database directory.

## What is here

| crate | contents |
|---|---|
| `crates/loci-core` | chunking, tokenizers, BM25, embeddings, store, loader, indexer, retriever, harness, migrate, config, **mcp** |
| `crates/loci-cli` | `loci` (ingest / search / stats / harness / import / export / gui / doctor) and `loci-mcp` |

## Fidelity to the Python build

The port is behaviour-preserving where it matters and verified by tests:

- **Chunking** — heading breadcrumbs, fenced code never cut, sliding window for
  long prose, tiny tail windows merged.
- **`default` tokenizer is frozen** — latin runs whole, CJK single chars, and
  *no* hyphen joining. An instance that never chose a tokenizer must rank what
  it ranked before.
- **`cjk_bigram`** — overlapping CJK bigrams, so `检索` matches inside
  `全文检索` while `定期检查索引` produces no `检索` bigram. This is the one
  that fixes the decoy problem without a dictionary dependency.
- **BM25** — k1 = 1.5, b = 0.75, the same idf form.
- **RRF** — `rrf_k` = 60 over vector and lexical lists; only ranks are fused,
  because cosine distance and BM25 scores are not commensurable.
- **Incremental ingest** — content hashes skip unchanged files, per-chunk hashes
  reuse vectors, vanished files are pruned.

## Quick start

```bash
cargo run -p loci-cli -- --offline gui  # offline demo console, no key
```

Then point it at real notes:

```toml
# config.toml
[embed]
api_key = "sk-…"
model = "text-embedding-3-small"

[[sources]]
path = "~/notes"
```

```bash
cargo run -p loci-cli -- ingest
cargo run -p loci-cli -- search "why did we drop the BME280"
cargo run -p loci-cli -- doctor
```

`loci gui` then opens that instance's own index — the one `ingest`, `search`
and `loci-mcp` use — so a note made in the console is found by all of them.
Start it with the index's embedding model: opened with another (`--offline`
over an index built with a real one), it refuses rather than rebuild. With no
sources configured it serves the demo corpus.


## Harness discovery

`loci harness` reports the memory directories of the AI coding tools installed
on this machine — detected by probe (install home, app bundle, env var), not by
trusting config:

```
$ loci harness
harness                type       files chunks  last update      summary
------------------------------------------------------------------------
ZCode                  zcode         31      0  2026-08-25 02:30 missing
Codex                  codex          4      0  2026-08-25 01:38 missing
DeepSeek Harness       generic      325      0  2026-08-23 07:42 missing
Claude Code            codex          0      0  —                missing (2 root(s) missing)
```

A tool that is not installed is absent rather than empty, and a configured tool
whose directory vanished says so. `brain_harness` exposes the same over MCP;
the console renders it as cards. Adding a tool needs config, not code:
`[[harness]]` overrides or extends the built-in registry, and `paths` accepts
globs.

Logos come from the instance's `icons/` directory (`[http] icons` overrides
it); a bare relative path means "in the instance", not "wherever the process
started". Drop `zcode-logo.png`, `codex-openai.png`, `claude-code.svg`,
`deepseek.svg` in there and the console renders them; without the files it
falls back to the emoji rather than showing a broken image.

Decision history (`loci history`), cross-file verification and ask-time supersession warnings are Python-only. The native console's `ask` retrieves and answers with citations, without those; the `loci` command has no `ask`. Identifier matching (tokenizer + exact-literal channel) is in both builds.

Structured state (`brain_state_save`/`brain_state_get`), the citation ledger
and `memory-health` are likewise Python-only for now — the native MCP surface
does not expose them yet.

Harness file browsing and digest generation are currently Python-only. The
native console reports that file browsing is unavailable and does not generate
digests.

## Migrating from the Python build

ChromaDB is only readable from Python, so the two builds cannot share a store —
but they can share data. Export from Python, import here:

```bash
# once, in the Python build
loci export ./loci-index.jsonl

# then, in the native build
loci import ./loci-index.jsonl
loci stats            # confirm the chunk count
```

The same `config.toml` keeps working. Its `[store] path` names a directory to
the Python build (`./chroma_db` by default, and in `config.example.toml`), and
one SQLite file cannot live there. A directory — one that is there, or one a
name without an extension means — gets the index beside it as
`chroma_db.index.db`: nothing is written into the Chroma directory, whichever
build ran first. A path with an extension is the SQLite file itself, and
`loci --db` overrides both.

The import carries file hashes and chunk fingerprints, so the next `ingest`
skips unchanged files instead of re-embedding your whole library. It refuses to
run when the export's embedding model differs from your `[embed]` config —
same dimension does not mean same vector space — and `--force` overrides that
if you know the vectors are compatible.

`loci export` writes the same JSONL, so a native index can be backed up and
restored, or moved to another machine, without embedding anything again. The
Python build has no `import` yet: going back to it means letting it index the
notes again.

## Building

Requires Rust 1.80+. See `crates/loci-core/src/*.rs` for per-module tests
(`cargo test`).

> On macOS 15+ with only Command Line Tools, the default SDK may ship `.tbd`
> stubs whose target list omits `arm64`, which makes every link fail with
> `unknown architecture`. If you hit it: `export SDKROOT=$(xcrun --show-sdk-path)`
> against a working SDK (e.g. `MacOSX15.4.sdk`), or delete the stale SDK from
> `/Library/Developer/CommandLineTools/SDKs/`. The pin is machine-local and
> deliberately untracked — do not commit it.
