# Console documentation screenshots

The light screenshots show the developer workspace with the Atlas sensor
decision open. The dark screenshots show the same decision in search with
the evidence pane and citation action. The preview serves the shipped UI
and fictional data only. Search hits and scores are fixed fixtures.

Run from the repository root with Python 3.11+ and Playwright for Node.js
with Chromium installed. In separate terminals run

```sh
python3 scripts/preview_console.py --port 18895
node scripts/capture_console.cjs
```

The capture script uses a 1280 × 800 viewport at 1.5× scale. Set
`CHROME_PATH` to select a local Chrome executable. English, Japanese and
Korean READMEs use the English UI. Both Chinese READMEs use the Simplified
Chinese UI.

## `loci demo` card

`demo-offline.png` is rendered from the real output of `loci demo --no-input`
against the corpus shipped in `src/loci/demo_notes/` — no hand-written text.
The corpus path is shortened to `./loci-demo-notes` and the per-query timings
are normalised, since both are environment noise; everything else is verbatim.

To reproduce:

```bash
python scripts/render_demo_card.py
```

## `loci-mcp` session

`mcp-tools.png` is captured from the real `loci-mcp` binary answering a
three-message session (`initialize`, `tools/list`, `prompts/list`), then
rendered — the tool names, descriptions and protocol version are the binary's
own output, not a mock. Reproduce with:

```bash
cargo build -p loci-cli --manifest-path native/Cargo.toml
printf '%s\n' '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  | ./native/target/debug/loci-mcp --config your/config.toml
```
