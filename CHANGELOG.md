# Changelog

## v0.12.0 — 2026-12-30

The desktop and web consoles now share three workspaces. Save a project decision, turn a clipping into an article draft, or build a study plan from reading notes. Each saved entry is a Markdown file you can find again and cite. This release also fixes project filtering in historical search and moves macOS notes outside the application bundle.

### Added

- **Developer workspace.** Keep project decisions and coding assistant notes together. Fetch recent activity from a public GitHub repository on demand and choose what to save.
- **Creator workspace.** Paste source material or import a local RSS or Atom file. Rate topics on five weighted criteria and organize excerpts into a Markdown draft offline. On a model-enabled service, editors can explicitly send the title and notes for drafting and review the result before replacing the text.
- **Personal workspace.** Save reading highlights and long-term memories. Turn a list of topics into a dated study checklist.
- **Search and citations.** Press `⌘ K` or `Ctrl K` to search. Select a passage to see its source and copy the citation. All nine views share light and dark themes. The graph shows note and link counts and offers a layout reset.
- **Downloads.** The Apple silicon desktop app opens an offline demo library and is not notarized by Apple. The native CLI archive includes `loci` and `loci-mcp`. The Python wheel requires Python 3.11 or newer.

### Fixed

- **Back up before upgrading on macOS.** If your old app contains `Contents/MacOS/loci-demo-notes`, back up that folder before replacing the app. The new location is `~/Library/Application Support/io.github.IvenKooLab.loci/loci-demo-notes`. First launch copies a legacy folder only if it is still beside the running executable and the destination does not exist. Existing libraries are never merged automatically.
- Historical and fallback search results now respect project and other filters. Correction links survive Windows path separators.
- Graph labels avoid collisions. Long search paths fit narrow windows, and local activity records use a local identity label.

## v0.11.0 — 2026-12-16

The first release of trusted memory: a model may propose a fact, but the user's
own words, the project it belongs to, and the instant it was true decide what
is written and what an answer may say. Sixty synthetic scenarios, ten in each
of six families, run on a fixed clock; the replay track uses loci's production
retriever, and every capability a system declares it lacks is reported as
unsupported rather than scored as zero. The three gaps found by independent
acceptance of the first four batches are fixed here, each with its own
regression test. No competitor result is claimed without its credentials.

### Added
- **Trusted capture** (`loci capture`, `loci review`, MCP `brain_capture`,
  `[capture] mode`): a model may propose memories, never decide them. A
  proposal is written only when its evidence is a verbatim span of something
  the *user* said, it is a durable fact rather than a guess, a question or an
  instruction addressed to an AI system, and nothing about it is uncertain
  (tentative wording, a number with no unit, a negated value). Everything
  else is held for `loci review`. The scope is set by the caller and cannot be
  chosen by the model. Messages that carry a credential are withheld locally
  before the request is built and never logged. Each candidate is claimed by
  event key, so a replayed conversation is decided once and a rejected
  proposal stays rejected; an accepted note whose indexing failed is kept and
  retried against the same file. `loci chat` now captures what the user said
  even when the knowledge base had no answer — the case it used to skip.
- **Facts know when they were true.** A note may carry `effective`,
  `expires_at`, `scope`, `override` and `supersedes` in its frontmatter.
  `search --as-of DATE`, `ask --as-of`, `mcp brain_search/brain_ask` and the
  HTTP endpoints now filter by validity **before** taking the top-k, and
  report each hit's status. `search --include-history` keeps replaced notes
  and labels them instead of quietly dropping them. `--scope` separates the
  same wording in two projects. `history --as-of DATE --json` shows what was
  in force at that instant. An expired override hands back to the rule it
  interrupted; an expired replacement hands back to nothing. Two statements
  that disagree without either replacing the other are reported as disputed
  and neither is offered as the answer.
- Search a Markdown folder without model credentials using `search --vault DIR`
  or expose only `brain_search` over stdio with `serve --vault DIR` (Python).
- **Public reproducible comparison** (`python -m benchmarks.report`): formats
  only figures written by the replay and retrieval runs; it recomputes and
  invents nothing. QMD and Mem0 are listed as unsupported when the packages
  are absent, never scored as zero and never hidden. Reports strip absolute
  paths, contain no real chats or credentials, and state plainly that there
  is no composite total score and no extraction result without a live model.
  Retrieval comparison reports file and evidence hits separately, MRR and
  p50/p95 latency beside their counts.
- BM25 now tokenizes each query and computes its term weights once per search.

### Fixed

- Same-stem notes are no longer silently overwritten in the lineage table:
  all paths are recorded in `ambiguous` and governance reports the conflict.
- **Fixed three independently reported gaps.** Two projects submitting the
  same message id and words now produce two memories: the event key includes
  the project. Accepting a correction now writes its `supersedes` link at
  write time, independently of embedding-index success, so a written decision
  no longer stays `disputed` when the index is down. Timeline and index paths
  are canonicalised together, so a symlinked root no longer makes every note
  look untracked and disables validity filtering.
- The replay adapter now uses loci's production retriever instead of a
  benchmark-only ranking. Live systems are preflighted individually: mem0 is
  driven through its real API and reports the exact missing credentials rather
  than a fabricated score.

## v0.10.3 — 2026-12-14

A fixes-only release: nothing has been added since v0.10.2, and each fix has
its own regression test. The native build was read end to end and then checked
against
the Python build rule for rule — the same randomized corpora indexed by both,
compared field by field; the Python build got a read-through of every module;
and the basic case of two AI tools on one computer, two `loci-mcp` processes
sharing one instance, was run with real processes, which found three bugs a
fresh install meets on its first day.

### Fixed
- **Console: memory titles were rendered as HTML** — the Memories list spliced
  note titles (file content that any agent with write access can set through
  `brain_remember`) into an `innerHTML` template, so a crafted title ran script
  in the admin console; server data now reaches the page as text
- **MCP stdio was decoded with the ANSI code page on Windows** — on a
  non-UTF-8 locale every CJK tool argument arrived as mojibake and the replies
  were not valid UTF-8; both protocol streams are forced to UTF-8
- **A forced index rebuild left a long-lived server unable to search** — after
  `ingest --force` replaced the collection, every later call on the old handles
  raised `NotFoundError` until restart; the pipeline is rebuilt after an ingest
  and on that error
- **The watch loop pruned an offline source** — a vault that went offline had
  its chunks wiped (`ingest` had the guard, `watch` did not)
- **`brain_forget` never removed the forgotten notes from the index** — it
  deleted by the `.trash` path instead of the note's original path
- **Two different state keys could share one record** — keys past 80 characters
  were truncated, and `Task-1` / `task-1` were one file on case-insensitive
  volumes. Keys now fold to one case and long keys end in a digest; keys are
  case-insensitive on every platform and listings show the folded key
- **Editing a memory in the console failed on Windows** (`rename` over an
  existing file) and duplicated the frontmatter into the body
- **A single-file `[[sources]]` path broke `loci ingest` and the scanner**

### Fixed (two tools on one computer, 2026-12-14)
- **A server started on an empty index could not search after another process
  wrote to it** — on a fresh instance one tool's `loci-mcp` opens the index
  while it is still empty; once another tool has remembered the first note,
  every `brain_search` in that process failed with `Error creating hnsw
  segment reader: Nothing found on disk` until the server was restarted. Two
  tools on one computer are exactly that — two processes, one `LOCI_HOME`. The
  client that went stale is closed and the pipeline reopened on that error
- **`ingest` through a server that predated the memories directory pruned
  every memory** — the directory is created by the first `remember`, after a
  tool's server has loaded its config; an `ingest` through that server scanned
  without it and took every note in it for gone, so the tool had forgotten all
  it remembered until a restart. The directory joins the sources before every
  scan now
- **Two processes opening a fresh index at once raced Chroma's
  initialisation** — three of thirty tries came away with `database is
  locked` or `table collections already exists`, and a server whose first
  build fails keeps answering "not configured" until restart. Opening a
  directory holds a lock beside it now; the same thirty rounds, none

### Fixed (a full read-through of every module)
- **MCP**: one valid-JSON-but-not-object line killed the server process for
  the session; a blank `ask`/`wiki` input reached the embedding endpoint and
  came back as a raw provider 400; `brain_governance` / `brain_quality`
  crashed on an unconfigured instance and trusted their own inputs (window,
  log rows, `stale_days`); the missing-jieba hint was printed to the protocol
  stream
- **Retrieval**: a model that wraps its JSON in a code fence silently
  disabled chat auto-extract, query rewriting (`--rewrite`), LLM reranking
  and answer verification — all four now go through one tolerant parser; bad
  ratings never reordered anything (they only inflated `distance`), so a
  bad-rated chunk kept its rank — it now moves down one result page per
  rating, after any reranking
- **Config**: the `identifier` tokenizer was registered but could not be
  selected; one malformed `[[harness]]` or `[[auth.tokens]]` entry took down
  every command that reads it (serve-http refused to start); a non-ASCII
  bearer token raised instead of being rejected; `rrf_k` was unvalidated
  (`-1` made every search fail with ZeroDivisionError)
- **Notes read correctly**: files saved with a UTF-8 BOM (frontmatter,
  first heading, supersession chains — and `config.toml`, which tomllib
  rejected outright); a trailing YAML comment became part of the value (the
  format shown in supersede's own docstring never matched its target);
  surrounding quotes were stripped one-sided
- **Notes written correctly**: tags and titles are caller input and were
  spliced into frontmatter bare — a tag with a comma broke the list, a title
  with ` #` was cut off, a newline in a title injected keys; the same for
  wiki topics and harness digests
- **ChatGPT exports**: turns without a timestamp were hoisted above the
  whole conversation (`q1 q2 a1 a2`); one malformed element broke the parse
  on every ingest pass
- **serve-http**: `--port 0` was ignored; a stalled request held its worker
  slot until restart (60 s socket timeout, 408 on a body that never
  arrives); files under a glob harness root could not be opened; the Memories
  tab of a brand-new install answered 500; upload names lost their extension
  when long and reached the disk uncreatable; a record saved under the
  pre-collision-proof state naming was not found under a differently-cased
  key on Linux
- **CLI**: `loci wiki` with no topic and `loci state save` with a scalar
  answered with a traceback; **`loci forget` now exists** — the governance
  report had been recommending a command that was not there, and its advice
  is now true for the note it is attached to
- **Harness**: chunk attribution had no directory boundary (`…/mini` claimed
  `…/minimax-h3-turing`); the last two shared staging names (harness
  digests, `.last_ask.json`); `.MD` notes could not be forgotten or
  health-checked on macOS/Linux; a hand-edited `graph.json` missing a key
  broke every graph reader

### Fixed (Python build, 2026-12-09)
- **The loopback console answered any web page the browser had open** — a
  loopback connection with no credentials is the local user, by design, but
  nothing told it apart from a request a web page made the browser send. A
  page on any site could POST a text/plain body to `/remember` (a "simple"
  request: no preflight) and write into the memory store every agent reads,
  and one that rebinds its hostname to 127.0.0.1 could read it. A request
  without a token now needs a loopback `Host`, and a write also an `Origin`
  that is the console's own; the native console and the desktop app got the
  same guard
- **State tools wrote to the process cwd** — when a state tool was the first
  call of a session nothing had loaded the config, so `brain_state_save`
  answered "saved" into `<cwd>/state` and the next `brain_state_get`, with
  the real config loaded, answered "(no such record)";
  `brain_memory_health` reported an empty instance the same way
- **A record a save had just written could be deleted, or undone** — the
  stale cleanup after a save asked `os.path.samefile` whether an old-named
  file was the record itself; when another writer replaced the record
  between its two stats, the cleanup unlinked the new one (eight threads
  saving one key; the next get answered `None`). And on a case-sensitive
  volume the legacy-name fold renamed an old-spelled file over the record a
  save had just written
- **Two threads indexing one file: the later text never reached the index** —
  a store write was a delete and then an add, and Chroma keeps the first of
  two chunks with one id without a word. The console's memory save re-indexes
  outside the pipeline lock, so two quick saves of one note raced, with no
  error anywhere. The two steps are one now
- **A file could be named after a Windows device** — a wiki topic `con` wrote
  its page to the console and died in the replace step; a state type `aux`
  could not be saved at all. Such a name gets a `+` in its stem, a character
  no slug keeps, so no other key can produce the file
- **`loci demo --reset` did not restore the pristine corpus** — it copied the
  bundled files over what was there, so a note added to the demo directory
  outlived every reset. It now clears a directory loci created from nothing
  (stamped with the path it was made for) and leaves everything else alone;
  `--dir` pointed at a file is refused in one line, not a `FileExistsError`
- **`loci wiki <topic>` without keys** answered an `openai.OpenAIError`
  traceback where `search` and `ask` print the configuration block;
  `--suggest` stays keyless
- **`loci remember` after an embedding-model change** ended with the guard's
  message and never said the note was on disk. It answers as the MCP tool
  does, and names the command that applies (`loci ingest --force`)
- **`brain_wiki` with `k=0`** distilled the default 12 excerpts anyway
  (`k or 12`), and a negative `k` was reported as an empty index; both are
  answered before anything is retrieved
- **The BM25 cache kept its key and its index in two steps** — a thread could
  come back to another thread's index under its own key, and return it. Not
  reachable today (one retriever, under one lock); pinned by a test and
  stored in one step

### Fixed (the native build — a first read end to end)
- **MCP server**: `resources/read` answered every note — and notes that were
  never indexed — with the whole corpus joined together; one byte that was
  not UTF-8 ended the session with exit 0 and nothing said; a `tools/call`
  without an id ran the tool and dropped only its answer; a JSON line that
  was not an object, and `initialized` sent with an id, got no response at
  all; a `k` too large for the machine overflowed and killed the process;
  `prompts/get` without its topic rendered a prompt nobody asked for; a
  resource URI with a loose `%` in front of a multi-byte character panicked
  and ended the session; an unconfigured instance answered `brain_ingest`
  with "ingest done: 0 added" and `brain_search` with "(no results)", where
  the Python build says it is not configured and what to do about it
- **The console's notes**: an edit saved in the editor was thrown away (the
  old body was indexed again and the save answered 200); a title and tags
  were spliced into the frontmatter bare, so a tag with a comma split in two
  and a title with ` #` was cut off; a quoted title was listed with its
  quotes on; a title in Chinese named its note `20261209-143000-.md`; two
  notes remembered in the same second left one; a delete that could not move
  the note answered "trashed"; dates were off by months (a note written on
  2026-12-09 was listed as 2026-10-07) and `created:` had no date; the
  browser was told to cache all of it for five minutes, so a saved note
  showed its old text; a note saved with a byte order mark (Notepad's "UTF-8
  with BOM") lost its frontmatter — its tags went unread, the YAML was
  indexed as its first lines, and an edit in the console wrote the tags and
  the title twice; `NOTE.MD` was not in the Memories tab and "not found" by
  name
- **A trailing YAML comment became part of a tag or a title**: `tags: [a, b]
  # why` read back as two tags, `[a` and `b]  # why`, and a hand-written
  `title: Draft #2` was listed as "Draft #2". The Python build's rule now: a
  `#` that opens the value or follows whitespace, outside quotes
- **The console's requests**: a malformed request was answered as if it said
  `{}` (`POST /ingest` with `Content-Length: abc` ran); every answer but 200
  went out as "Not Found"; a connection that went quiet held its thread for
  good; `?name=%€` killed the request thread with no response; a failed
  search answered "(no results)" and a failed question "(nothing relevant in
  the knowledge base)" — with the endpoint down; an upload answered with its
  name as an array of numbers, one over 16 MiB went in anyway, and twelve of
  one name started together overwrote each other
- **The index**: a second embedding model was mixed in on a model change (or
  `ingest --offline` over a real index), and every search after it ranked one
  model's query vector against another's; vectors landed on the wrong chunks
  when an endpoint answered out of order; a deleted note came back with the
  next ingest; notes made in the console, and uploads, left the index on the
  next ingest when the config lists sources of its own; an import could land
  in an index of another model; a new index opened twice at once failed with
  "database is locked"; a literal match outside the candidates was ranked,
  then skipped
- **Paths and config**: `LOCI_HOME` was never looked at, so each MCP client
  got an instance of its own, reading `./config.toml` from wherever its host
  launched it; `~/` in a configured path was taken literally (a store at
  `~/index.db` was created under a directory named `~`); a source was told
  from its notes by a plain string prefix — notes are indexed under their
  canonical path, so one reached through a symlink (`/tmp` on macOS is
  `/private/tmp`) or spelled with another case showed "0 chunks" in the
  Sources tab and in its harness row and never got its `chunk_size`, while
  `…/mini` claimed every chunk of `…/minimax-h3-turing`; a source that named
  one file was refused as an unavailable directory; a harness root written as
  a glob indexed none of its notes, while its row in the table counted them;
  a negative `rrf_k` scrambled every ranking (it is the denominator of every
  fused score: one candidate scored infinity and jumped to the top over the
  hit that ranked first) and `top_k = 0` emptied every search, neither said;
  `ingest --offline`
  demanded an embedding key; a tokenizer this build does not have was used
  as `default` without a word; an overlap as large as the chunk size made a
  chunk per character, and a size below 1 indexed nothing
- **Harness**: "last update" was two months off (the same 30-day months the
  Memories tab had); a root written as a bare glob (`*.md`) matched nothing,
  and one starting with a multi-byte character panicked the process; the
  scan went into hidden directories (`.trash`, `.obsidian`) and counted `._`
  sidecars and `~$` lock files where the Python build leaves them out, and
  missed `NOTE.MD`; a root using `?` or `[…]` matched nothing
- **`loci doctor --offline`** printed `✓ embed endpoint reachable` for an
  endpoint it had never talked to

### Fixed (the native build — checked against the Python build, rule for rule)
- **Uploads**: a long name lost its extension — cut at 120 characters before
  its type was read, then refused as an unsupported type — and a name Windows
  cannot create reached the disk as written: `<>:"|?*` (a colon is worse than
  forbidden: `report:evil.md` is a hidden stream of a file called `report`),
  trailing dots and spaces, control characters, and the device names (`CON.md`,
  `com1`, `COM¹`). The Python build's rule now, rule for rule, checked against
  it on 158,433 generated names
- **A file the index refused was thrown away**: an upload made over a model
  mismatch was deleted (now 409 — the file stays, and the answer says why and
  how to rebuild), and a note saved while only the index refused it was
  reported as a failed save (now 200 with `indexed: false` and the reason; the
  note is on disk)
- **`[top_k] search` was never read** — it is where the Python build keeps the
  hits per search, and what `config.example.toml` ships. A config that said
  `search = 12` answered with five, and nothing said so
- **An instance that had run the Python build could not open its store**:
  `[store] path` names a directory there (`./chroma_db` by default), and one
  SQLite file cannot live in it — every command died with "unable to open
  database file: Error code 14". Run first where nothing was at the path yet,
  the native build made a *file* of that name, and the Python build could not
  start in that directory after it. The index now goes beside the directory,
  as `chroma_db.index.db`, whichever build ran first
- **One bad entry failed the whole config**, from `doctor` too: a `[[sources]]`
  entry whose `path` was commented out or blank, and a number written the way
  the Python build takes it (`size = 1200.0`, `overlap = "150"`, `search = "3"`
  — all numbers to its `int()`). Both are read as the Python build reads them
  now: the entry is skipped with a warning that quotes it; a value that is no
  number is the default, and it is said. `rrf_k` stays an integer, as the
  Python build insists, so one config ranks the same way in either build
- **The memories and the wiki were not part of the index**. The Python build
  indexes the notes loci writes itself — `[memories] path`, `[wiki] path` —
  whether or not the config lists them, and the native build never read
  either key: a note put there by hand, by a sync or by the other build was
  found by no search. Both are read now, with the Python build's defaults,
  and an ingest scans them
- **The console built a second index instead of opening the instance's**.
  With sources configured, `loci gui` made `./loci-demo-notes` its own — the
  whole corpus embedded into a store of its own again, and a note made in the
  console invisible to `loci search` and to `loci-mcp`. It opens the
  instance's index now, and refuses, rather than rebuilds, when started with
  another embedding model than the index was built with
- **A harness digest the Python build wrote read as missing**: the table
  looked beside the store rather than in `[memories] path`, and by a slug
  that kept ASCII only — a harness named 智谱清言 was looked for as `.md`
- **A migrated index lost its wikilink graph**: the Python build's `loci
  export` writes a file's links as one comma-joined string, and `loci import`
  read only an array, so every link was dropped on the way in. Both shapes
  are read, and the native export writes the same one
- **What a note reads as** — found by indexing the same randomized corpora
  with both builds and comparing, field by field, what each made of them:
  - tags written as a block list (`tags:` then `  - adr`), the way Obsidian,
    Hugo and Jekyll write them, were never read, so such a note had none and
    a search filtered by tag did not find it;
  - an Obsidian embed (`![[photo.png]]`) counted as a link, a `[[name]]` in
    the frontmatter made an edge of its own, and one name in two cases was
    two links — the Python build's one regex, read as it matches, from the
    body;
  - an `.org` note was indexed as raw text — one chunk, no sections, its
    `#+TITLE` and `#+FILETAGS` indexed as text — and `.org_archive` was not
    read at all. `loaders._read_org` is ported line for line.
  The chunker, the frontmatter fences and the hashes agree on 215 notes;
  what still differs is a line break outside the usual three (`\x0c`,
  `\u2028`), which Python's `splitlines()` counts and this build does not.

### Fixed (Python build, 2026-12-11)
- **A note named `.markdown` was never indexed**: the scanner took `.md` and
  `.txt` only, so such a note was left out with nothing said — while
  `governance` already counted it as a note and an upload of it was refused
  as an unsupported type

### Fixed (the desktop shell)
- **A packaged app opened a window on a port nobody served** — the corpus is
  kept beside the executable, which is read-only as often as not once
  packaged: an installer's Program Files, a mounted AppImage, the place macOS
  moves a downloaded app to before launching it. The server could not start,
  its error was dropped, and the window opened anyway. The application's own
  data directory is the second choice now

## v0.10.2 — 2026-11-22

Two full hardening passes (black-box probing against a live instance, a
50-thread burst that froze it, a read-through of the v0.9.x feature modules)
plus a Windows-side audit round — every entry with its own regression test.

### Added
- **Session-style query history in the console** (the same frontend is shared
  by the Python console, the native console and the Tauri desktop shell, so
  all three get it at once). The Queries tab now has a Sessions view inspired
  by magpie's session browser: the same query log reshaped into a segmented
  source list with counts, a debounced search across question *and* result
  location, groups by the directory the answer came from, per-group paging,
  one-row-at-a-time details, and hover-revealed "run again" / copy actions.
  Select mode exports the picked queries as JSONL — directly reusable as an
  eval set. The original seven-column table is kept as a switchable view, so
  nothing familiar disappeared.

### Fixed
- **The feedback loop never worked**: `loci ask` never wrote the
  `.last_ask.json` that `loci feedback` reads — `good|bad` always answered
  "no recent ask to rate" since v0.5.0. Both ask entry points (CLI and
  MCP/HTTP) now share `citations.save_last_ask`, and `Brain.ask` gained the
  supersession annotation the CLI already had; the rater tolerates torn files
- **`loci sync` lied on failure**: every git returncode was swallowed and a
  dead remote or rejected push still printed "push done". Failures now print
  the git error tail and exit non-zero ("nothing to commit" stays a success)
- **Watch loops broke forever after an embedding model change**:
  `ingest_once` lacked the vector-space guard `cmd_ingest` has
- **Immediate-index write paths lacked the guard too** — remember / chat
  auto-extract / harness summaries hit raw chroma dimension errors, and a
  console upload **deleted the user's file** on that same mismatch (now 409
  with the file kept and `ingest --force` guidance)
- **`brain_remember` crashed after saving the note** when indexing failed —
  it now answers "stored: … not indexed: …" with the reason
- **Memory API rejected uppercase extensions**: `.MD` memories returned 404
  on read/delete and vanished from listings on case-insensitive volumes
- **Hit-card titles were hijacked by quoted yaml**: a prose line starting
  `title: …` in the body beat the real first heading (frontmatter keys are
  now scoped to the frontmatter block)
- **`/memories` dropped titles behind long frontmatter**: a 400-char head
  cap cut off `title:` lines after long description/tags entries
- **Uploads accepted Windows reserved device names** (CON.md, NUL.pdf …) —
  now refused wherever the upload directory lives
- **`loci doctor` reported a healthy LOCI_HOME deployment as "config.toml
  missing"** (it checked the process cwd, not the resolved config path)
- **A concurrent burst could freeze serve-http to connection resets**:
  `_retryable`'s reset/rebuild raced with in-flight queries and
  ThreadingHTTPServer had no load ceiling. Pipeline work is now serialized
  under a lock, the server sheds load past 16 concurrent handlers (immediate
  503), and search queries / questions are length-capped (2000/8000 chars)
- **`loci governance` scanned machine state**: `.trash` notes reported as
  live candidates, AppleDouble sidecars as duplicate-truth evidence, and
  uppercase `.MD` notes skipped — discovery rules now match `scan_sources`
- **The supersession cache never expired on deletion** and missed coarse-
  clock edits: the key was newest-mtime alone, now `(mtime_ns, size)` with
  the same pruned scan
- **ChatGPT chat-log imports scrambled conversation order**: messages
  without a `create_time` all piled up at the top in dict order — untimed
  turns now keep the export's insertion order
- **An identifier-shaped query with an explicit `k` was silently truncated
  to `top_k*4`** by the literal-match channel (`k=50` on a 30-doc corpus
  returned 20) — the cap now follows `fetch`
- **`expand_queries` turned a bare-string LLM reply into junk single-
  character "variants"** that went into retrieval — non-list replies now
  abort the rewrite
- **`/search` / `/ask` parameters arrived as user JSON**: an array in
  `tag`/`query`/`in`/`question` pierced `.lower()` as a bare 500 — string
  params are now coerced
- **`remember` tags crashed on non-string items** (`tags: ["a", 123]` →
  AttributeError, the note never written) — items are coerced now
- **One malformed `[[sources]]` entry crashed every command**: `path = 123`,
  a missing path, or a list-typed path threw at config load — bad entries are
  skipped with a pointer instead
- **harness `paths = "~/notes"` (bare string) was iterated per character**,
  registering `/` among the harness roots and poisoning chunk attribution —
  a bare string is one root
- **The overlap clamp was the bug it claimed to prevent**: "clamping to
  size-1 to avoid 1-char steps" IS a 1-char step (~len(text) near-identical
  chunks); anything past half the size now clamps to size // 2
- **graph.json kept the edges of deleted files forever** — retired decisions'
  triples kept steering `brain_graph` and wiki context; vanished files now
  lose their edges and processed marks, and the scan follows the pruned
  discovery rules
- **`split_markdown` had no defensive clamps**: per-source [[sources]]
  overrides, the demo and harness digests bypassed config.load's clamps —
  `overlap >= size` meant a <1-char step and near-identical chunks indexed
  over and over
- **Concurrent same-name uploads silently overwrote each other** (violating
  the endpoint's own "never clobber silently"), and every write path built a
  fresh chroma PersistentClient — concurrent initialization of the same
  directory raced chroma's Rust bindings. O_EXCL name claiming + one shared
  client per directory
- **state/graph/wiki writes staged through a SHARED tmp file name**, and on
  Windows the atomic replace still failed with WinError 5 whenever another
  thread held the target open for reading — all write paths now share
  `fsutil.atomic_write`: a unique per-writer tmp name plus a retry backoff
  across the collision window (POSIX rename is immune, so the first attempt
  wins there)
- **`loci bench` died on the first malformed cases line** — bad lines are
  skipped with a pointer, cases without query/expect too
- **Embedding vectors were assigned by response order, not input index**:
  some OpenAI-compatible endpoints return `data` out of order and chunk B's
  vector silently landed on chunk A (retrieval degraded with no error
  anywhere) — responses are reassembled by `index`, and a gapped or
  duplicated index list is refused instead of guessed
- **A blank `loci search ""` / `loci ask ""` reached the embedding endpoint**
  and came back as a raw provider 400 traceback — the CLI entry now rejects
  blank queries before any index or network work (the MCP layer already did)
- **`quality pin` wrote the baseline non-atomically** (a torn file reads as
  `{}` and every later compare screams drift) and `store export` staged
  through one shared `.part` name that concurrent exports interleaved —
  both go through the shared atomic-write helper now
- **`write_memory` lost one note in eight when agents remembered
  concurrently**: a shared `.md.tmp` staging name, a check-then-create
  window that let two writers pick the same path (80 writes left 79 notes),
  and an empty body dying on `splitlines()[0]` — the name is now claimed
  with `O_CREAT|O_EXCL`, the staging name is per-writer, and blank bodies
  write as "memory" notes

## v0.10.0 — 2026-11-18

A hardening release around the v0.9.0 console/graph foundation: one
community chunker fix, a ten-fix Windows pass, a five-fix macOS pass and a
Linux container fix — plus the wire-compatible capture endpoint and a
retrieval regression gate.

### Added
- **`POST /remember`** — wire-compatible memory capture for native clients
- **Exact-key state, memory health and a retrieval regression gate**
  (`scripts/eval_retrieval.py` baseline refused without a committed one;
  CI lands the gate)
- Hit cards in the console lead with **human-readable note titles**
  (frontmatter `title:` → first heading → `name:`), extracted server-side
  with an mtime cache; the tools strip returns to the board page
- `llms.txt` for AI assistants, lifecycle governance docs, share landing
  page refresh
- **`loci governance`** (MCP `brain_governance`): a read-only lifecycle scan of
  the configured sources. Reports notes whose frontmatter marks them
  superseded but which are still indexed, two active notes sharing one title
  with different bodies (`duplicate_truth`), `supersedes:` links pointing at
  missing notes, and old notes that were never cited. This is the failure mode
  behind "accuracy fell from 85% to 60% while retrieval did not change": the
  corpus still answers confidently with last quarter's policy. Nothing is
  changed — retiring stays explicit (`loci forget` / `brain_forget`), because
  auto-deleting on a heuristic is how a governance tool loses work.
- **`loci quality`** (MCP `brain_quality`): retrieval health from the query log
  already written by the console — zero-hit rate, average hits and latency,
  bad-answer rate from feedback — compared against a baseline pinned with
  `loci quality --pin`. Detects `zero_hit_spike`, `fewer_hits`,
  `feedback_degradation`, and `stale_truth` (retrieval still finds sources but
  answers got worse, which is the signature of a corpus that drifted away from
  the truth). Exits non-zero on drift, so it can run in cron/CI.
- New `[governance] stale_days` config section (default 180). Purely
  advisory — it decides when `loci governance` calls a note stale, and changes
  no retrieval behaviour.
- **Identifier matching** (review feedback on the launch post): the BM25
  tokenizer split on every non-alphanumeric run, so `user_id`, `user-id` and
  `user id` produced identical tokens and a query for one ranked the others
  equally. Two fixes, both additive — `[bm25] tokenizer = "identifier"` keeps
  each identifier whole *in addition* to the old tokens (recall cannot drop),
  and identifier-shaped queries now get an exact-literal channel in fusion, so
  a symbol no longer has to win a semantic ranking. In both builds.
- **Cross-file verification**: `loci ask --verify` now asks for the excerpts
  behind each claim (`excerpts: [1,3]`) and checks the *join* when they come
  from different files — "two accurate citations can still be joined into a
  wrong conclusion". A claim whose inference is not licensed by the sources is
  marked `⚠ cross-file inference not in the sources` with the missing step.
- **Decision history** (`loci history <note>`): `supersedes:` / `effective:`
  frontmatter records what replaced a decision and when; the command walks the
  chain oldest-first and names the current one. `loci ask` tags excerpts from
  superseded notes in the model context, so stale policy is not quoted as
  current.

### Fixed
- **Chunker ate fenced examples and citations** — restored by
  **@curforever** in [#26](https://github.com/IvenKooLab/loci/pull/26)
  (first-time contributor — thank you!), with the CommonMark fence rules
  then ported to the native Rust chunker
- **Windows (10 fixes)**: a second `serve-http` could silently share a live
  port; cp936 consoles crashed on piped emoji output; HTTP-boundary tests
  broke on symlink privileges; eval scripts crashed after scoring
  (WinError 32); tie-order listings were glob-order accidents; hit-card
  titles went stale on in-place rewrites; Word owner-lock files and
  Explorer metadata warn-spammed every ingest; rapidocr's tesseract probe
  killed a reader thread on Chinese Windows; drive-letter case zeroed a
  live source's chunk count
- **macOS (5 fixes, mirroring the Windows pass)**: hidden directories
  (`.trash`!) were indexed — **soft-deleted memories came back to life**;
  AppleDouble `._*.md` sidecars became garbage chunks; case-insensitive
  APFS volumes reported 0 chunks for differently-cased (live) source paths
  — new `loci.fsutil.realcase`; `.MD` uppercase extensions were skipped by
  harness presets; a TCC privacy block looked exactly like an empty source
- **Linux**: C-locale containers (docker without `LANG`) crashed on the
  first CJK/emoji print — the tolerant-output guard exempted ASCII streams;
  port-occupied hints gained an `ss` alternative
- README tool table drifted from the registry: it still listed 10 MCP tools
  after state + memory-health shipped (15 now), so the docs a share sends
  people to undercounted the product. `tests/test_readme_tools.py` pins the
  table to the `TOOLS` literal via `ast` (no heavy imports), both directions —
  a new tool missing from the docs, or a ghost tool left in it, fails CI.
- zh-TW / ja / ko READMEs: added the missing MCP-server badge and the
  "**MCP is the point**" positioning line (the three translations listed
  terminal/browser/MCP as equals and had no MCP badge), plus the three-way
  memory boundary and memory-health sections already present in en/zh-CN.

- **Exact-key structured state** (`brain_state_save` / `brain_state_get` /
  `brain_state_list` / `brain_state_delete`, plus `loci state` and
  `POST /state/*`): task snapshots and entity records live as plain JSON under
  `state/<type>/<key>.json` and are fetched by exact key — no embedding, no
  ranking, no dilution by similar-but-irrelevant content. Deliberately not
  indexed into vectors; the README's "What belongs where" draws the boundary
  (real-time slot state belongs in the host agent's session).
- **Memory health** (`loci memory-health`, MCP `brain_memory_health`,
  `GET /memory-health`): every search/answer that uses a memory note is
  ledgered to `citations.jsonl`; the report joins citations, corrections
  (`loci feedback bad`, which already sinks rated chunks), and age, flagging
  `corrected` and `never-cited` notes as review candidates.
- **Retrieval regression gate**: a fixed eval corpus (10 notes, en+zh) and 28
  cases scored offline with deterministic token-hash vectors; recall@1/@5 and
  MRR are compared against a committed baseline on every CI run. Hash vectors
  are not product quality — they are *stable*, which is what makes a
  regression visible.

## v0.9.0 — 2026-10-30

### Added
- **Knowledge graph** (`loci graph build|show`, MCP `brain_graph`): LLM-extracted
  entity-relation triples from memories and wiki pages, stored in a
  human-readable `graph.json` — no graph database. Edges cite their source
  files; wiki generation injects graph relations as extra context. Incremental
  per file; robust against LLMs wrapping JSON in code fences
- **OCR** (`[ocr]` extra, rapidocr): images and scanned PDFs recognized and
  indexed; `doctor` reports availability
- **HTML loader** (stdlib, zero deps): `.html/.htm` — headings → `#`, `<li>` →
  `- `, charset detection with gb18030 fallback
- **org-mode loader** (stdlib, zero deps): `#+TITLE` → h1, `#+FILETAGS` → tags,
  org links → markdown links
- **Console UI**: graph view with clickable wikilinks, embedded harness logos,
  aligned page layouts
- The version is now readable where people look for it: `loci --version`,
  a closing line in `loci doctor` (`loci 0.8.1 · python 3.12 · darwin`), the
  `serve-http` startup line, and a `v0.8.1` badge in the console header.
  `pyproject.toml` stays the only place the number is declared — the runtime
  reads installed metadata and falls back to that declaration for a source
  checkout, so the MCP handshake, the console and PyPI can no longer disagree
  after a release bump.
- Console evidence pane: clicking a search result opens the passage it came
  from, with the `file > section` breadcrumb, its tags, the similarity score
  and a copy-citation button (Esc closes it). `/search` now also returns
  `hits` alongside the unchanged `result` string, so the pane needs no extra
  retrieval; text-only clients and older console builds are unaffected.
- `loci demo`: a zero-configuration tour over six bundled fictional notes. It
  copies the corpus to `./loci-demo-notes`, chunks it with the real splitter
  and answers three example queries with BM25 only — no `config.toml`, no API
  key, no network. The point is a first run that works before a key is handed
  over; configuring `[embed]` later turns the same corpus hybrid. Ships as
  package data, so `pip install loci-rag && loci demo` is the whole setup.
  `--dir`, `--reset`, `--no-input` and `-k` cover scripting and CI.
- Pluggable BM25 tokenizers (`[bm25] tokenizer`), as opt-in names only. The
  lexical half of hybrid search is no longer hard-wired to CJK single
  characters, but **`default` is unchanged**: with no `[bm25]` section your
  rankings are identical to earlier releases. New names: `hyphen_join` (also
  indexes `wifi` for `Wi-Fi`), `cjk_bigram` (overlapping bigrams, so `检索`
  matches inside `全文检索` while `定期检查索引` stops producing a false hit;
  no dependency), and `jieba` (word segmentation, optional extra). `loci bench
  --tokenizer` runs an A/B on the same cases file. Registry from
  @hulinming's #2.

### Fixed
- Graph unique note paths, skip isolated force pairs
- Obsidian vault hardening — ingest no longer prunes offline vaults
- Console page layout alignment, graph node separation
- **Graph tab in the console**: the `[[wikilink]]` map, force-laid-out on a
  canvas — drag nodes, click for in/out links, one click to search a note.
  Targets resolve by file stem, Obsidian-style; a link to a note that does not
  exist shows as a dashed ghost node instead of disappearing. Edges rebuild on
  every ingest. Works with zero configuration and no LLM — it is drawn from
  the links the loader already extracts.
- The evidence pane renders `[[wikilinks]]` as clickable (click = search that
  note) and shows the hit's backlink count.
- `GET /graph` on both backends, same shape, so the tab cannot tell them apart.
- **Harness logos are embedded in the native binary** (they are application
  assets, per Ekko's convention). A fresh instance renders real logos with no
  files to copy; an `icons/` dir still overrides by filename. Before this,
  every instance whose working directory lacked `icons/` silently fell back
  to emoji — which is most of them.
- Harness logos: the console shows each AI tool's real logo instead of an
  emoji. The icons live in the instance's `icons/` directory, and
  `[http] icons` overrides the location. Both builds resolve a bare relative
  path against the instance (beside the store) rather than the process's
  working directory — the old behaviour meant `loci serve-http` started from
  anywhere else silently fell back to emoji.

- The native console had no `/icons/` route at all, so every `<img>` the
  Overview tab rendered was a broken image. It now serves them with the right
  MIME type, a five-minute cache header, and the same basename-only,
  no-traversal rule the Python build uses.
- A logo file present on disk now wins over the emoji fallback in both builds,
  and a missing one still falls back rather than showing a broken image.
- **Harness discovery in the native build** — the last feature the Python build
  had and it did not. `loci harness` lists which AI coding tools are installed
  on this machine, how many memory files each holds, how many are indexed, when
  they last changed, and whether its digest is stale. `brain_harness` exposes
  the same over MCP, and the console's Overview renders it as cards.
  - detection is by probe (install home, app bundle, env var), so a tool that
    is not installed is absent rather than shown empty
  - a configured tool whose directory vanished reports `(N root(s) missing)`
    instead of silently reading as "0 files"
  - `[[harness]]` in config still overrides or adds to the built-in registry
- The fingerprint is now order-stable in **both** builds. The native port sorts;
  the Python one did not, so a directory read order change made a digest look
  stale for reasons a user could not see.

- The native glob matcher mishandled `*.md` (it treated the empty prefix and
  suffix as "match nothing"), which made every flat preset — Codex, Claude —
  return no files.
- **Index migration between the two builds.** `loci export` (Python) writes the
  whole index to JSONL; `loci import <file>` (native) loads it into SQLite. The
  export is the contract — ChromaDB is only readable from Python, so the builds
  cannot share a store, but they now share data.
  - one JSON object per chunk, plus a `__meta__` trailer with the chunk count
    and the embedding fingerprint
  - the import **refuses** when the export's embedding model differs from the
    configured one: two models very often produce the same dimension, so a
    silent import would poison retrieval with distances that mean nothing.
    `--force` overrides for people who know what they are doing.
  - file hashes travel with the data, so the first `ingest` after a migration
    skips unchanged files instead of re-embedding everything
  - `loci export` also exists in the native build, so migrating back is possible
- The native build now uses **SHA-1 for file and chunk hashes**, matching the
  Python build exactly. A different algorithm would have made every file look
  changed after a migration.
- Read-side log: `GET /queries` and a **Queries** tab in the console. Writes
  were audited; reads were invisible, so "the agent gets nothing" had no
  explanation. Each row carries time, who, kind (`search`/`ask`), the query
  text, hit count, the top result's location and elapsed milliseconds — never
  the returned text. Newest 500 in memory; `[http] query_log` also appends
  them as JSONL. Logging can never fail a request.
- `loci serve-http --port 0` binds a free port and prints the one it got.
- Upload from the console: a **Sources** tab with a drop zone and file picker.
  Dropped files land in the instance's `memories/uploads/` and are indexed
  immediately — no `[[sources]]` edit, no full `ingest`, no rebuild. `.md`,
  `.txt`, `.html`, `.org` work out of the box; `.pdf`/`.docx`/images need the
  matching extra, which the tab lists from the server rather than guessing.
  Re-uploading a file you barely changed re-embeds only the changed chunks.
  Names are reduced to a bare filename (no traversal, no leading dot, no NUL),
  types are checked against the installed extras, bodies are capped at 16 MiB,
  and an existing name gets `-2` rather than being overwritten.
- The same tab lists every `[[sources]]` directory with its chunk count, so
  "which folder is this answer coming from" is answerable without the CLI.

- `[[harness]]` roots are scanned independently. A harness with several roots
  (Claude: `~/.claude/memories` plus a single `CLAUDE.md`) used to fall back to
  a *recursive* scan of its first root as soon as the harness as a whole found
  nothing, dragging deep subdirectory content into a preset defined as
  top-level only (`type = "codex"` means `*.md`).
- `paths` now accepts glob patterns (`paths = ["~/vault/**/*.md"]`), so a new
  tool needs config, not code. Glob roots keep their wildcard when resolved and
  contribute their non-wildcard prefix to chunk attribution.
- A port that is already in use names itself instead of surfacing a bare
  `OSError`: the message gives `lsof`, a free port to try, and the config key.
- The stale-digest badge tooltip read `badgeTip` literally — the i18n key was
  missing in both languages.

### Changed
- BM25 is built once per unchanged index instead of on every query. `_fuse`
  pulled every chunk out of the store and re-tokenized the whole corpus for
  each search: measured at 144 ms for 5k chunks and 291 ms for 10k, paid again
  on every keystroke in the console. The index is now cached and keyed on the
  store path, an in-process write counter (`Store` bumps it in `upsert_chunks`
  / `delete_file` / `reset`) and a digest of the chunk ids, so a CLI ingest, a
  `remember` or the console's own writes invalidate it immediately, and a
  second process writing the same directory is caught by the digest.
  Repeats drop to 7 ms at 5k chunks and 14 ms at 10k; ranking is unchanged,
  which is what the new tests assert.

## v0.8.1 — 2026-10-19

### Fixed
- Web console file access now checks resolved directory components, blocking
  sibling directories with matching prefixes and symlinks escaping memory,
  harness-source, or icon roots. Memory listings omit escaped symlinks.
- HTTP write/admin backend failures return JSON errors instead of dropping
  the connection. POST requests reject malformed/non-object JSON, invalid
  content lengths, and bodies larger than 1 MiB before dispatch.

### Documentation
- Rebuilt all five README editions (English, Simplified/Traditional Chinese,
  Japanese and Korean) around setup, the Web console and MCP integration.
- Added light/dark console screenshots using fictional, isolated demo data,
  plus a read-only preview script to reproduce them without personal data.
- Moved detailed command and configuration references into usage guides.

### Packaging
- Aligned Python package and MCP registry versions at 0.8.1.

## v0.8.0 — 2026-10-17

Harness memory hub + built-in web console, from running loci as the shared
memory layer for several AI coding tools at once.

### Added
- **Harness memory hub**: AI tools are discovered automatically, Ekko-style —
  a built-in registry (ZCode, Codex, DeepSeek Harness, Claude Code) with
  per-machine probes (home dir / app bundle / `DSH_HOME`); detected tools show
  up with their real memory stats, nothing is invented on disk. `[[harness]]`
  config entries override the registry or add other tools (type presets know
  zcode's `projects/*/memory` layout, codex-style flat dirs, and generic
  recursive scanning). `loci harness` prints
  per-tool stats (files / indexed chunks / last update / digest freshness) with
  zero LLM cost; `loci harness --summarize` distills each tool's memories into
  a digest note in the shared pool, fingerprint-gated so unchanged harnesses
  cost nothing. New MCP tool `brain_harness` (stats | summarize)
- **Web console** at `http://127.0.0.1:8765/ui` (serve-http, zero new
  dependencies): harness cards with icons, shared-memory CRUD (create / edit /
  soft-delete to `.trash`), index stats with trigger buttons for ingest and
  re-summarize, search & ask box. Opens with no login on your own machine —
  anonymous loopback connections are trusted as admin (`[http] local_admin`,
  set `false` behind a reverse proxy/tunnel) — and the UI toggles 中文/EN
  (defaults to the browser language)
- **Multi-token access control**: `[[auth.tokens]]` entries with roles —
  viewer (read-only) < editor (+ memory writes) < admin (+ ingest /
  re-summarize / audit). The legacy single `[http]` token keeps working and
  maps to admin. Write and admin actions are audited to the service log and a
  `GET /audit` ring buffer
- **`watch --auto-summarize`** (`[watch] auto_summarize = true`): refresh
  harness digests on every poll cycle — the fingerprint gate makes no-change
  cycles free

## v0.7.0 — 2026-10-13

Hardening release, driven by the first production deployment (a zcode + codex
shared-memory setup running `serve-http` under launchd, `watch`-less, for
weeks) plus a provider-neutrality pass.

### Added
- **`LOCI_HOME`** environment variable: anchor config, index, memories and
  wiki at one directory regardless of the process's cwd — service managers
  (launchd/cron/systemd) and MCP mounts no longer need a wrapper `cd`.
  Born from a dual-node (Mac + ECS) deployment
- **`.docx` salvage**: when python-docx rejects a file (e.g. a broken zip CRC
  on some member after a chat-app transfer, while `word/document.xml` is
  intact), the loader now extracts paragraph text directly from the main part
  instead of skipping the file
- "Real-world deployments" section in the READMEs, with the multi-machine
  rule of thumb: sync source files, never indexes or keys
- **Embedding vector-space guard**: the index now fingerprints which embedding
  model/dimension built it. `ingest` refuses with actionable guidance when
  `[embed]` model changes, and `--force` truly drops and rebuilds the
  collection (previously it re-embedded into the old vector space and crashed
  mid-ingest with a raw chroma error). Same-dimension model swaps are caught
  too — they used to mix two vector spaces silently and poison retrieval.
  Legacy indexes are detected from their stored vectors, no rebuild required
- **Self-healing `serve-http`**: connection-class API failures rebuild the
  pipeline and retry the request once instead of failing forever — a long-lived
  process no longer pins clients created during a momentary network outage, and
  `config.toml` edits (keys, base URLs) are picked up without a restart
- Provider quick-reference table in the READMEs and copy-paste recipes in
  `config.example.toml`: OpenAI / Zhipu / DeepSeek / Kimi / Ollama (fully
  offline, any api_key accepted)
- Regression tests for the vector-space guard (`tests/test_store_guard.py`)

### Fixed
- HTTP API 500s now log a full traceback to stderr — systemd/launchd journals
  get the story (previously a bare `TypeName: message`, with request logging
  silenced)
- MCP `brain_ingest` no longer dies on `SystemExit` (e.g. the model-change
  guard above) — the tool returns the message instead of killing the server
- `__version__` was stuck at 0.6.2 while pyproject shipped 0.6.3; both now
  read 0.7.0

### Changed
- **Provider-neutral defaults**: `[llm]`/`[embed]` now default to the OpenAI
  endpoint (`gpt-4o-mini` / `text-embedding-3-small`) instead of Zhipu. Explicit
  `config.toml`s (anything copied from the example) are unaffected; a minimal
  config that only sets an api_key now targets OpenAI

## v0.6.3 — 2026-09-26

### Fixed
- `cmd_ask` now accepts the `--rewrite` flag — every `loci ask --rewrite` call raised `TypeError` since v0.5.0 (first external contribution, by @hulinming, with regression test #1)

## v0.6.2 — 2026-09-19

### Fixed
- `serve-http`, `sync` and `bench` subcommands were missing from the CLI
  argument parser (dispatch existed, registration didn't) — found by the
  loci-dsh integration team
- HTTP API: exceptions inside handlers (e.g. an empty query reaching the
  embedder) now return a 500 JSON response instead of dropping the connection;
  malformed request bodies return 400; empty queries short-circuit with a hint
- `serve-http --host/--port` now default from the `[http]` config section as
  documented

### Added
- Ecosystem section in the README: [loci-dsh](https://github.com/IvenKooLab/loci-dsh)
  (visual plugin for DeepSeek Harness) is the first integration built on
  `loci serve-http`


## v0.6.1 — 2026-09-19

- Merge parallel development branches: knowledge graph + OCR + HTML/org-mode
  loaders + embedding-reuse regression tests, all in one release

## v0.6.0 — 2026-09-19 (superseded, incomplete)

### Added
- **Knowledge graph** (`loci graph build|show`, MCP `brain_graph`): LLM-extracted
  entity-relation triples from memories and wiki pages, stored in a
  human-readable `graph.json` next to the index — no graph database. Edges cite
  their source files; wiki generation now injects graph relations as extra
  context. Incremental per file (content-hash tracked); robust against LLMs
  wrapping JSON in code fences
- **OCR** (`[ocr]` extra, rapidocr): `.png/.jpg/.jpeg/.bmp/.webp/.tiff` files
  are recognized and indexed; scanned PDFs (near-empty text layer) fall back to
  per-page OCR automatically. `doctor` reports OCR availability
- **HTML loader**: `.html` / `.htm` via stdlib `html.parser` — headings become
  `#`-lines, `<li>` becomes `- `, script/style skipped, `<title>` surfaces only
  when the body has no headings; honors `<meta charset>` with a gb18030
  fallback for legacy Chinese exports (no new dependencies)
- **org-mode loader**: `.org` / `.org_archive` — `#+TITLE` becomes the h1 with
  `*`-sections shifted one level under it, `#+FILETAGS` become frontmatter
  tags, org links `[[url][desc]]` become markdown links (no new dependencies)
- Regression tests for chunk-level embedding reuse (shipped in v0.5, now
  pinned by tests: editing one section re-embeds only that chunk)

## v0.5.0 — 2026-09-16

### Added
- **Auto memory extraction**: `loci chat` and `brain_ask` (with `extract=true`)
  distill durable facts from conversations into memory notes automatically (mem0
  pattern; max 3 per exchange, fail-open)
- **Query rewriting**: `loci ask --rewrite` / `brain_search rewrite=true` generates
  keyword and cross-language variants of the query, retrieves per variant, and
  RRF-fuses all results (fail-open on LLM errors)
- **Chunk-level incremental indexing**: only changed chunks are re-embedded;
  unchanged chunk vectors are reused via content-hash fingerprints (`chash`)
- **HTTP REST API**: `loci serve-http` exposes search/ask/remember/stats over
  JSON + Bearer auth; new `[http]` config section
- **Git memory sync**: `loci sync push|pull` — memories and wiki directories are
  git-managed for cross-machine memory sharing ([sync] remote in config)
- **Feedback loop**: `loci feedback good|bad` rates the chunks used in the last
  ask; penalised chunks are down-weighted in future retrieval
- **Wiki topic suggestions**: `loci wiki --suggest` surfaces index terms that
  cover enough chunks but don't have a wiki page yet
- **CLI wiring completed**: `--rewrite` flag on ask, `feedback` command with
  last-ask persistence, feedback penalties wired into retrieval (two real bugs
  found by the new tests: penalties were never applied, and rewrite defaulted
  to the rerank setting)

### Fixed
- Config warnings no longer leak into MCP stdout (moved to stderr)

## v0.4.0 — 2026-09-08

### Added
- **`brain_wiki` / `loci wiki "topic"` — memory consolidation**: distills
  everything the index knows about a topic into one curated, cross-linked wiki
  page (stored in `wiki/`, indexed immediately, retrievable like any source).
  Pages cite their sources, link related topics via [[wikilinks]], and
  regenerating a topic updates its page in place (self-citations excluded so
  pages cannot grow without bound — caught by tests)
- The wiki directory auto-joins the index ([wiki] in config), alongside
  memories
- **Verified on a real corpus**: generated a Chinese wiki page on "acceleration
  routes for H3 on 2080Ti" from 12 excerpts across the minimax-h3-turing docs
  (115 s end-to-end), with accurate facts and [[wikilinks]] — see
  docs/marketing/wiki-demo-cn.md
- **Fixed during development**: wiki regeneration cited the wiki's own previous
  version as material, growing the page without bound (self-references are now
  excluded from wiki material)


## v0.3.0 — 2026-09-07

### Added
- **Cross-session memory (write + recall)**: `brain_remember` (MCP tool) and
  `loci remember` store durable notes as markdown files in a configurable
  memories directory — written atomically, indexed immediately, and shared by
  every MCP host that mounts loci (Claude Code, Qoder, Trae, Cursor, Cline …).
  Write once, recall from anywhere: `brain_search` / `brain_ask` cover memories
  and documents alike (memories carry a `memory` tag; filter with `--tag memory`).
- **`brain_forget`** and soft-delete: matching memories move to a `.trash`
  folder instead of being destroyed
- Memories directory auto-joins the index ([memories] in config, default
  ./memories) and is covered by `watch`
- Verified cross-process: IDE A writes via one loci-mcp process, IDE B recalls
  through a completely separate process

## v0.2.5 — 2026-09-07

### Fixed
- **The server no longer dies in unconfigured environments.** Found via Glama's
  hosted inspection: the server started and answered introspection, but the first
  tool call ran `config.validate()` → `SystemExit`, killing the process, so the
  follow-up ping failed ("Connection closed"). All MCP tools now respond with
  setup guidance instead; resources degrade to `brain://stats` only.
- Config warnings now print to stderr — MCP hosts no longer see non-protocol
  text on stdout.

## v0.2.3 — 2026-09-06

- **PyPI distribution name is `loci-rag`** (`pip install loci-rag`; the import
  name stays `loci`) — `loci` itself was already taken on PyPI

## v0.2.2 — 2026-09-06

Bug-hunt batch: nine confirmed bugs found by systematic edge-case review,
each pinned by a regression test.

### Fixed
- **Chunker**: heading markers inside fenced code blocks (`# comment`) no longer
  split blocks or corrupt heading breadcrumbs
- **`--tag`**: exact match against the tag list — `--tag rag` no longer matches
  `storage`
- **`--in`**: path filter is separator-agnostic — `--in docs/en` now works against
  Windows backslash paths
- **MCP**: `brain_search`'s `k` override no longer leaks into later calls; string
  `k` from hosts is coerced
- **Stale chunks**: a file that becomes chunkless (e.g. frontmatter only) now has
  its old chunks deleted instead of lingering forever
- **`links`**: inbound matching is exact (Obsidian semantics) — short note names
  like `a.md` no longer substring-match unrelated link targets
- **Wikilinks**: Obsidian embeds (`![[image.png]]`) are excluded from the link graph
- **Chatlog loader**: duplicate conversation titles are disambiguated instead of
  silently overwriting each other
- **Config**: numeric sanity — string values are coerced, `overlap >= size` is
  clamped (with a warning), garbage falls back to defaults

### Changed
- CI installs the `[pdf,docx]` extras so the office/PDF-table tests actually run
  there (they were silently skipping)

## v0.2.1 — 2026-09-05

**Renamed to `loci`** — after the method of loci, the two-thousand-year-old
memory technique: place knowledge in locations, recall it by walking the path.
Python package, CLI (`loci`, `loci-mcp`), and repository are now `loci`;
`brain://` resource URIs are unchanged. No behavior changes.

## v0.2.0 — 2026-09-05

The "memory layer" release: hybrid retrieval, MCP server, and a test suite.

### Added
- **MCP server** (`mcp_server.py`): `brain_search` / `brain_ask` / `brain_ingest`
  over stdio with zero extra dependencies — mount the second brain in Claude
  Desktop, Cursor, Cline, or any MCP host
- **Hybrid retrieval**: native ~60-line BM25 (CJK-aware tokenizer) fused with
  vector search via Reciprocal Rank Fusion; on by default (`[retrieval]` in config)
- **Optional LLM reranking** (`[retrieval] rerank` or `--rerank`): pointwise
  0–3 relevance scoring of fused candidates; fails open to the fused order on
  any error
- **Packaging** (`pyproject.toml`): `pip install loci` installs
  `loci` and `loci-mcp` console commands
- **Local cross-encoder reranking** (`--rerank local`): BAAI/bge-reranker-base
  via the optional `rerank` extra (`sentence-transformers`); ~30–70 ms for 5
  pairs on GPU, offline and free vs the LLM provider's extra call. Provider
  configurable via `[retrieval] rerank_provider`, per-call via `--rerank llm|local`
- **Chat-log loader**: ChatGPT and Claude exports (`conversations.json`) in any
  source directory expand into one document per conversation, tagged `chatlog`
- **Per-directory chunk config**: `[[sources]]` entries accept `chunk_size` /
  `chunk_overlap` overrides (deliberate `overlap = 0` is honored)
- **Office/PDF understanding**: `.pdf` pages extract as markdown with tables as
  pipe rows via PyMuPDF4LLM (pypdf plain-text fallback); `.docx` paragraphs and
  table rows via the `[docx]` extra
- **MCP resources**: `resources/list` + `resources/read` expose `brain://stats`
  and one `brain://note/…` resource per indexed file (raw markdown)
- **MCP prompts**: three ready-made templates — `brain-briefing`, `study-plan`,
  `contradiction-check` — via `prompts/list` + `prompts/get`
- **Query operators** on `search` and `ask`: `--in` (path substring),
  `--since YYYY-MM[-DD]` (file modification time), `-e "exact phrase"`,
  combinable with `--tag` and `--rerank`; file mtimes are indexed metadata now
- **`ask --verify`** (and `brain_ask verify=true`): after answering, audit the
  answer claim-by-claim against the retrieved excerpts — ✓ supported,
  ~ partial, ✗ unsupported — to catch hallucinations the citations alone
  don't reveal. Fails open: if the audit call fails, the answer still prints
- **Verified fully-offline mode**: point `base_url` at a local Ollama
  (`http://localhost:11434/v1`) and the whole pipeline — embeddings, hybrid
  retrieval, answers — runs with zero cloud calls (end-to-end tested with
  `all-minilm` + `qwen2.5:0.5b`)
- **Retrieval eval harness** (`scripts/eval_retrieval.py`): hit@k comparison of
  vector-only vs hybrid on your own labeled queries — the README number comes
  from running it on a real 174-chunk corpus (10 bilingual queries: 9/10 → 10/10)
- **CONTRIBUTING.md** and **docs/ARCHITECTURE.md**: module map, invariants,
  and extension recipes
- **Heading breadcrumbs**: chunks carry their heading path; search results and
  citations now show `file > section`
- **Frontmatter tags**: Obsidian-style `tags:` are indexed; `search --tag` filters
- **`chat`**: multi-turn Q&A loop with conversation memory (`/clear`, `/exit`)
- **`watch`**: keep the index current by polling sources — pure stdlib, no watchdog driver
- **`stats`**: chunks per source, models, retrieval settings
- **`doctor`**: health check for config, source dirs, embed/LLM endpoints and store;
  exits 1 when something is broken
- **Wikilink graph**: `[[wikilink]]` targets are indexed; the new `links`
  command (and `brain_links` MCP tool) shows what a note links to and what
  links back — Obsidian's graph view, queryable from anywhere
- **`ingest --force`**: re-embed everything, ignoring content hashes
- **Optional PDF loading**: install `pypdf` and `.pdf` files in sources are indexed
- **Tests**: 59-test offline suite (hash-based fake embedder + real ChromaDB in temp
  dirs — no API keys needed) and a GitHub Actions CI matrix for Python 3.11–3.13
- **Research**: competitive landscape study of 13 high-star tools with exact star
  data and the positioning thesis behind v0.2 (`docs/research/competitive-landscape.md`)

### Fixed
- **Deleted files are now actually pruned** from the index — v0.1 claimed this but
  `store.delete_file` was never called for vanished files
- **Short notes are no longer silently dropped**: v0.1's <30-char fragment filter
  could make a one-line note invisible to search (found by the new test suite;
  window tails now merge into their neighbor instead of vanishing)

### Changed
- Fenced code blocks are never split mid-block (oversized blocks stay whole)
- Chunk metadata gained `section` and `tags`; re-run `ingest --force` once to
  rebuild an index made with v0.1
- The entire repository was translated to English (docs, code comments, CLI
  strings, commit history)

## v0.1.0 — 2026-09-03

Initial MVP: recursive directory scan, markdown heading-aware chunking with a
sliding-window fallback, OpenAI-compatible embeddings, ChromaDB persistence with
content-hash incremental indexing, and `ingest` / `search` / `ask` CLI commands
with cited answers.
