//! The `loci` binary, run the way a user runs it.
use std::io::{BufRead as _, Read as _};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicU64, Ordering};

/// A directory no test has used before.
fn scratch(what: &str) -> PathBuf {
    static SEQ: AtomicU64 = AtomicU64::new(0);
    let dir = std::env::temp_dir().join(format!(
        "loci-cli-{what}-{}-{}",
        std::process::id(),
        SEQ.fetch_add(1, Ordering::Relaxed)
    ));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

/// `loci` started in `cwd` with the environment a user would have: `HOME`
/// is `home`, and `LOCI_HOME` is `loci_home` or unset. Stdout and stderr
/// together.
fn loci_from(cwd: &Path, home: &Path, loci_home: Option<&Path>, args: &[&str]) -> (bool, String) {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_loci"));
    cmd.current_dir(cwd).env("HOME", home).args(args);
    match loci_home {
        Some(home) => cmd.env("LOCI_HOME", home),
        None => cmd.env_remove("LOCI_HOME"),
    };
    let out = cmd.output().unwrap();
    let text = format!("{}{}",
                       String::from_utf8_lossy(&out.stdout),
                       String::from_utf8_lossy(&out.stderr));
    (out.status.success(), text)
}

/// `loci …` with its config and index inside `dir`, started there.
fn loci(dir: &Path, args: &[&str]) -> (bool, String) {
    let mut all = vec![
        "--config", "config.toml", "--db", "index.db",
    ];
    all.extend(args);
    loci_from(dir, dir, None, &all)
}

/// One request to the console, as the bytes of it; the status and all that
/// came back.
fn console(port: u16, request: &str) -> Option<(u16, String)> {
    use std::io::Write as _;
    let mut stream = std::net::TcpStream::connect(("127.0.0.1", port)).ok()?;
    stream.set_read_timeout(Some(std::time::Duration::from_secs(20))).ok()?;
    stream.write_all(request.as_bytes()).ok()?;
    let mut text = String::new();
    std::io::Read::read_to_string(&mut stream, &mut text).ok()?;
    let status = text.split_whitespace().nth(1)?.parse().ok()?;
    Some((status, text))
}

/// A console the test started, and what it prints — held, so the pipe stays
/// open for it to print into. The caller kills it.
struct Running {
    child: std::process::Child,
    // held, not read: dropped, it would close the console's stdout under it
    #[allow(dead_code)]
    printed: std::io::BufReader<std::process::ChildStdout>,
    port: u16,
}

/// `loci gui` in `dir`, with `flags`, on a port the system picks for it —
/// none is picked here and handed over, so none can be taken in between —
/// waited for until it has printed where it listens.
fn gui_up(dir: &Path, flags: &[&str]) -> Running {
    let mut child = Command::new(env!("CARGO_BIN_EXE_loci"))
        .current_dir(dir)
        .env("HOME", dir)
        .env_remove("LOCI_HOME")
        .args(["--config", "config.toml", "gui", "--port", "0"])
        .args(flags)
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .unwrap();
    let mut printed = std::io::BufReader::new(child.stdout.take().unwrap());
    let mut first = String::new();
    if printed.read_line(&mut first).unwrap() == 0 {
        // what it said, before saying it exited
        let mut said = String::new();
        child.stderr.take().unwrap().read_to_string(&mut said).unwrap();
        let status = child.wait().unwrap();
        panic!("loci gui exited before it answered ({status}): {said}");
    }
    let port = first
        .rsplit_once("127.0.0.1:")
        .and_then(|(_, rest)| rest.split('/').next())
        .and_then(|p| p.parse().ok())
        .unwrap_or_else(|| panic!("no address in what loci gui printed: {first:?}"));
    Running { child, printed, port }
}

#[test]
fn doctor_offline_does_not_call_the_embedding_endpoint_reachable() {
    // --offline swaps the embedder for a local one. The doctor's "ping" then
    // succeeded without a packet leaving the machine, and it printed
    // `✓ embed endpoint reachable` for an endpoint it had never talked to.
    let dir = scratch("doctor");
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n\n\
         [embed]\nbase_url = \"http://127.0.0.1:9/v1\"\napi_key = \"not-a-real-key\"\n\
         model = \"text-embedding-3-small\"\n",
        dir.to_string_lossy()
    )).unwrap();

    let (ok, text) = loci(&dir, &["--offline", "doctor"]);
    assert!(!text.contains("reachable"), "{text}");
    assert!(text.contains("not checked"), "{text}");
    assert!(ok, "nothing was claimed, so nothing failed:\n{text}");

    // asked for real, the same endpoint is refused — nothing listens there
    let (ok, text) = loci(&dir, &["doctor"]);
    assert!(!text.contains("embed endpoint reachable"), "{text}");
    assert!(!ok, "{text}");
}

#[test]
fn search_does_not_embed_with_another_model_than_the_index() {
    // An index built --offline is the hash embedder's. Searched with a model
    // from config, the query vector came from another space and the ranking
    // was noise that looked like a ranking. The Python build refuses:
    // "embedding model changed … Re-run with --force to rebuild".
    let dir = scratch("model");
    std::fs::write(dir.join("a.md"), "humidity sensor notes").unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n\n\
         [embed]\nbase_url = \"http://127.0.0.1:9/v1\"\napi_key = \"not-a-real-key\"\n\
         model = \"text-embedding-3-small\"\n",
        dir.to_string_lossy()
    )).unwrap();
    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");

    // said before any request — the endpoint here is not even there
    let (ok, text) = loci(&dir, &["search", "humidity"]);
    assert!(!ok, "{text}");
    assert!(text.contains("embedding model changed"), "{text}");
    assert!(text.contains("--force"), "{text}");

    // --offline ranks by keywords and embeds nothing
    let (ok, text) = loci(&dir, &["--offline", "search", "humidity"]);
    assert!(ok, "{text}");
    assert!(text.contains("a.md"), "{text}");
}

#[test]
fn offline_ingest_needs_no_embedding_key() {
    // --offline is "run without any network: deterministic hash embedder".
    // `loci ingest --offline` demanded an embedding key all the same, so
    // the offline tour of the pipeline could not even start.
    let dir = scratch("offline");
    std::fs::write(dir.join("a.md"), "humidity sensor notes").unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n", dir.to_string_lossy())).unwrap();

    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");
    assert!(text.contains("1 added"), "{text}");
    let (ok, text) = loci(&dir, &["--offline", "search", "humidity"]);
    assert!(ok, "{text}");
    assert!(text.contains("a.md"), "{text}");

    // online it is still the first thing a user hits, and it says so
    let (ok, text) = loci(&dir, &["ingest"]);
    assert!(!ok, "{text}");
    assert!(text.contains("embed.api_key"), "{text}");
}

#[test]
fn a_tilde_in_the_config_is_the_home_directory() {
    // `path = "~/notes"` is how everyone writes a path in a config. The
    // native build took it literally: `loci ingest` answered "source
    // directory unavailable: ~/notes", a harness with
    // `paths = ["~/.codex/memories"]` held nothing, quietly, and a store at
    // `~/index.db` was created under a directory named `~` inside whatever
    // directory the command ran from. The Python build expands `~` in every
    // path.
    let home = scratch("home");
    let away = scratch("away");
    std::fs::create_dir_all(home.join("notes")).unwrap();
    std::fs::create_dir_all(home.join("agent-notes")).unwrap();
    std::fs::write(home.join("notes/a.md"), "humidity sensor notes").unwrap();
    std::fs::write(home.join("agent-notes/m.md"), "an agent's note about humidity").unwrap();
    std::fs::write(home.join("config.toml"), concat!(
        "[[sources]]\npath = \"~/notes\"\n\n",
        "[[harness]]\nname = \"my-agent\"\ntype = \"generic\"\npaths = [\"~/agent-notes\"]\n\n",
        "[store]\npath = \"~/index.db\"\n",
    )).unwrap();

    let config = home.join("config.toml").to_string_lossy().to_string();
    let (ok, text) = loci_from(&away, &home, None, &["--config", &config, "--offline", "ingest"]);
    assert!(ok, "{text}");
    assert!(text.contains("2 added"), "{text}");
    assert!(home.join("index.db").is_file(), "{text}");
    assert!(!away.join("~").exists(), "a directory named ~ under {away:?}");

    let (ok, text) = loci_from(&away, &home, None, &["--config", &config, "--offline", "search", "humidity"]);
    assert!(ok, "{text}");
    assert!(text.contains("notes/a.md") && text.contains("agent-notes/m.md"), "{text}");
}

#[test]
fn loci_home_anchors_the_instance_wherever_the_command_runs() {
    // "Point each MCP client at the same LOCI_HOME so they share the same
    // config, index and memory files." The native build never looked at it:
    // with no --config it read ./config.toml from the launch directory, and
    // every relative path in a config followed the process directory — and
    // an MCP host launches its servers wherever it likes, so its loci
    // answered from an empty index of its own.
    let home = scratch("home");
    let away = scratch("away");
    std::fs::create_dir_all(home.join("notes")).unwrap();
    std::fs::write(home.join("notes/a.md"), "humidity sensor notes").unwrap();
    std::fs::write(home.join("config.toml"), "[[sources]]\npath = \"notes\"\n\n[store]\npath = \"index.db\"\n").unwrap();

    // indexed from inside the instance, as a first run is
    let (ok, text) = loci_from(&home, &home, None, &["--offline", "ingest"]);
    assert!(ok, "{text}");

    // …and found from anywhere, given LOCI_HOME and no --config at all
    let (ok, text) = loci_from(&away, &home, Some(&home), &["--offline", "search", "humidity"]);
    assert!(ok, "{text}");
    assert!(text.contains("a.md"), "{text}");
    assert!(!away.join("index.db").exists(), "a second, empty index: {text}");
    let (ok, text) = loci_from(&away, &home, Some(&home), &["--offline", "ingest"]);
    assert!(ok, "{text}");
    assert!(!away.join("index.db").exists(), "{text}");
}

#[test]
fn the_mcp_server_reads_its_config_from_loci_home() {
    // The README points every MCP client at one instance with
    //   "env": { "LOCI_HOME": "/path/to/instance" }
    // and no --config. The server read ./config.toml from wherever its host
    // happened to launch it, so each client got an instance of its own.
    use std::io::Write as _;
    use std::process::Stdio;
    let home = scratch("mcp-home");
    let mut child = Command::new(env!("CARGO_BIN_EXE_loci-mcp"))
        .current_dir(scratch("mcp-cwd"))
        .env("LOCI_HOME", &home)
        .env_remove("BRAIN_EMBED_API_KEY")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child.stdin.take().unwrap()
        .write_all(b"{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\",\"params\":{}}\n")
        .unwrap();
    let out = child.wait_with_output().unwrap();
    let stdout = String::from_utf8_lossy(&out.stdout).to_string();
    let stderr = String::from_utf8_lossy(&out.stderr).to_string();
    assert!(out.status.success(), "{stdout}{stderr}");
    assert!(stdout.contains("\"id\":1"), "the session was answered: {stdout}");
    assert!(stderr.contains(&home.join("config.toml").display().to_string()),
            "it looked in LOCI_HOME: {stderr}");
}

#[test]
fn a_harness_root_given_as_a_bare_glob_starts_where_the_command_runs() {
    // `paths = ["*.md"]` has no directory in front of its pattern. The split
    // that tells the walk where to start took "." for that directory and
    // then cut its length off the pattern as if it were one: "*.md" looked
    // for a file named ".md" and matched nothing. A multi-byte character
    // first ("笔记*.md") put the cut inside the character: `loci harness`
    // panicked, and so did the MCP server on brain_harness.
    let dir = scratch("bare-glob");
    std::fs::write(dir.join("a.md"), "about humidity").unwrap();
    std::fs::write(dir.join("笔记1.md"), "多字节文件名的笔记").unwrap();
    std::fs::write(dir.join("b.txt"), "not a note").unwrap();
    std::fs::create_dir_all(dir.join("sub")).unwrap();
    std::fs::write(dir.join("sub/deep.md"), "deeper").unwrap();
    let files_for = |paths: &str| {
        std::fs::write(
            dir.join("config.toml"),
            format!("[[harness]]\nname = \"mine\"\npaths = [{paths}]\n"),
        )
        .unwrap();
        let (ok, text) = loci(&dir, &["harness", "--json"]);
        assert!(ok, "{paths} panicked or failed:\n{text}");
        text
    };

    let text = files_for("\"笔记*.md\"");
    assert!(text.contains("\"files\": 1"), "笔记*.md:\n{text}");

    let text = files_for("\"*.md\"");
    assert!(text.contains("\"files\": 2"), "*.md:\n{text}");

    // `**` is every depth, as it is for a root with a directory in front
    let text = files_for("\"**/*.md\"");
    assert!(text.contains("\"files\": 3"), "**/*.md:\n{text}");
}

#[test]
fn a_source_that_names_one_file_is_indexed() {
    // "A path may name one file", says the Python build's scanner — and a
    // fix there made it true. This build refused such a source as a
    // directory that was unavailable: `loci ingest` indexed nothing, of any
    // source, and said the index was left unchanged.
    let dir = scratch("single-file");
    std::fs::write(dir.join("one.md"), "humidity sensor notes").unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n", dir.join("one.md").to_string_lossy())).unwrap();

    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");
    assert!(text.contains("1 added"), "{text}");
    let (ok, text) = loci(&dir, &["--offline", "search", "humidity"]);
    assert!(ok && text.contains("one.md"), "{text}");

    // a source that is not there at all is still refused, index unchanged
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n", dir.join("gone.md").to_string_lossy())).unwrap();
    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(!ok, "{text}");
    assert!(text.contains("unavailable"), "{text}");
}

#[test]
fn a_harness_root_written_as_a_glob_is_indexed_by_its_notes() {
    // A harness root may be a glob — `paths = ["~/vault/**/*.md"]` is how the
    // config example shows it, and the harness table expands it. The ingest
    // handed the pattern to the directory scan as if it were a directory's
    // name: nothing matched, "Done: 0 added", and the harness's notes were
    // never searchable — while its row in the table counted them.
    let dir = scratch("harness-glob");
    std::fs::create_dir_all(dir.join("projects/one/memory")).unwrap();
    std::fs::write(dir.join("projects/one/memory/note.md"),
                   "an agent's note about humidity").unwrap();
    std::fs::write(dir.join("projects/one/scratch.md"), "not under a memory dir").unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[harness]]\nname = \"mine\"\npaths = [\"{}/projects/*/memory/*.md\"]\n",
        dir.display())).unwrap();

    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");
    assert!(text.contains("1 added"), "{text}");
    let (ok, text) = loci(&dir, &["--offline", "search", "humidity"]);
    assert!(ok && text.contains("note.md"), "{text}");
}

#[test]
fn retrieval_settings_that_cannot_be_used_are_said_and_replaced() {
    // `top_k = 0` answered every search with "(no results)". A negative
    // `rrf_k` — the denominator of every fused score, 1 / (rrf_k + rank +
    // 1) — made it zero for one rank: that candidate scored infinity and
    // jumped to the top of every search, over the hit that ranked first.
    // Neither said a word. The Python build answers both with a warning and
    // the default.
    let dir = scratch("retrieval-config");
    std::fs::write(dir.join("hit.md"), "humidity humidity humidity humidity sensor notes").unwrap();
    for i in 0..12 {
        std::fs::write(dir.join(format!("f{i:02}.md")), format!("filler note {i} about humidity")).unwrap();
    }
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n[retrieval]\ntop_k = 0\nrrf_k = -10\n", dir.to_string_lossy())).unwrap();
    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");
    assert!(text.contains("retrieval.top_k") && text.contains("retrieval.rrf_k"),
            "neither was said:\n{text}");

    let (ok, text) = loci(&dir, &["--offline", "search", "humidity"]);
    assert!(ok, "{text}");
    let first = text.lines().find(|l| l.starts_with("[1]"))
        .and_then(|l| l.lines().next().map(str::to_string))
        .unwrap_or_default();
    assert!(first.contains("hit.md"), "the hit that ranked first is not first:\n{text}");
}

#[test]
fn the_top_k_section_of_an_existing_config_is_read() {
    // `[top_k] search` is where the Python build keeps the number of hits per
    // search, and what config.example.toml ships. The native build read only
    // its own `retrieval.top_k`: a config that said `search = 12` was
    // answered with 5, and nothing said so.
    let dir = scratch("top-k-section");
    for i in 0..13 {
        std::fs::write(dir.join(format!("n{i:02}.md")), format!("note {i}: humidity sensor")).unwrap();
    }
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n[top_k]\nsearch = 12\n", dir.to_string_lossy())).unwrap();
    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");
    let (ok, text) = loci(&dir, &["--offline", "search", "humidity"]);
    assert!(ok, "{text}");
    let hits = text.lines().filter(|l| l.starts_with('[') && l.contains("] /")).count();
    assert_eq!(hits, 12, "{text}");
    // and the setting is in what `stats` reports
    let (ok, text) = loci(&dir, &["--offline", "stats"]);
    assert!(ok && text.contains("top_k=12"), "{text}");
}

#[test]
fn a_migrated_instance_opens_its_store_beside_the_chroma_directory() {
    // The Python build keeps a Chroma *directory* where `[store] path` says:
    // "./chroma_db" by default, and in config.example.toml. An instance that
    // has run the Python build has one, and every native command died on it:
    // "open store: unable to open database file: ./chroma_db: Error code 14".
    let dir = scratch("chroma-dir");
    std::fs::write(dir.join("a.md"), "humidity sensor notes").unwrap();
    std::fs::create_dir(dir.join("chroma_db")).unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n[store]\npath = \"./chroma_db\"\n", dir.to_string_lossy())).unwrap();
    let args = ["--config", "config.toml", "--offline", "ingest"];
    let (ok, text) = loci_from(&dir, &dir, None, &args);
    assert!(ok, "{text}");
    assert!(dir.join("chroma_db.index.db").is_file(), "{text}");
    // the Chroma directory is left to the Python build
    assert_eq!(std::fs::read_dir(dir.join("chroma_db")).unwrap().count(), 0);
    let (ok, text) = loci_from(&dir, &dir, None,
        &["--config", "config.toml", "--offline", "search", "humidity"]);
    assert!(ok && text.contains("a.md"), "{text}");
}

#[test]
fn a_fresh_instance_leaves_the_store_path_to_the_python_build() {
    // The other order: the native build runs first where nothing is at
    // `[store] path = "./chroma_db"` yet, and made a *file* of that name —
    // from then on the Python build could not start there at all
    // ("InternalError: File exists (os error 17)"), with nothing to say why.
    let dir = scratch("chroma-fresh");
    std::fs::write(dir.join("a.md"), "humidity sensor notes").unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n[store]\npath = \"./chroma_db\"\n", dir.to_string_lossy())).unwrap();
    let args = ["--config", "config.toml", "--offline", "ingest"];
    let (ok, text) = loci_from(&dir, &dir, None, &args);
    assert!(ok, "{text}");
    assert!(dir.join("chroma_db.index.db").is_file(), "{text}");
    assert!(!dir.join("chroma_db").exists(),
            "the Python build's store path was taken: {:?}",
            std::fs::read_dir(&dir).unwrap().flatten().map(|e| e.file_name()).collect::<Vec<_>>());
}

#[test]
fn a_sources_entry_without_a_path_is_skipped_not_fatal() {
    // One malformed `[[sources]]` entry — its path commented out, say — was
    // a parse error on every command, `doctor` included. The Python build
    // skips the entry with a warning and carries on with the others.
    let dir = scratch("bad-source");
    std::fs::write(dir.join("a.md"), "humidity sensor notes").unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\nname = \"no path here\"\n\n[[sources]]\npath = {:?}\n",
        dir.to_string_lossy())).unwrap();
    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");
    assert!(text.contains("[[sources]] entry without a valid path skipped"), "{text}");
    // `doctor` runs — it used to die on the parse before saying anything.
    // (It still exits non-zero here: this test has no embedding key.)
    let (_, text) = loci(&dir, &["--offline", "doctor"]);
    assert!(text.contains("sources") && text.contains("1 directories"), "{text}");
    let (ok, text) = loci(&dir, &["--offline", "search", "humidity"]);
    assert!(ok && text.contains("a.md"), "{text}");
}

#[test]
fn numbers_written_the_way_the_python_build_takes_them_are_not_fatal() {
    // `size = 1200.0`, `overlap = "150"`, `search = "3"`: all three are
    // numbers to the Python build, and to this one they were a parse error
    // on every command.
    let dir = scratch("sloppy-numbers");
    std::fs::write(dir.join("a.md"), "humidity sensor notes").unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n[chunk]\nsize = 1200.0\noverlap = \"150\"\n\
         [top_k]\nsearch = \"3\"\n[retrieval]\nrrf_k = 45\n", dir.to_string_lossy())).unwrap();
    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");
    let (ok, text) = loci(&dir, &["--offline", "stats"]);
    assert!(ok && text.contains("top_k=3") && text.contains("rrf_k=45"), "{text}");
}

#[test]
fn the_memories_and_wiki_directories_are_part_of_the_index() {
    // The Python build indexes the instance's own notes — `memories/`, the
    // `wiki/` — whether or not the config lists them: a note put there by
    // hand, by a sync or by the other build is found by the next ingest. The
    // native build indexed only what the config listed.
    let dir = scratch("curated");
    std::fs::create_dir(dir.join("notes")).unwrap();
    std::fs::write(dir.join("notes").join("a.md"), "humidity sensor notes").unwrap();
    std::fs::create_dir(dir.join("memories")).unwrap();
    std::fs::write(dir.join("memories").join("2026-12-10-note.md"),
                   "the attic sensor is a SHT45").unwrap();
    std::fs::create_dir_all(dir.join("pages").join("nested")).unwrap();
    std::fs::write(dir.join("pages").join("nested").join("page.md"),
                   "a wiki page about the attic").unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n[wiki]\npath = \"pages\"\n",
        dir.join("notes").to_string_lossy())).unwrap();
    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");
    let (ok, text) = loci(&dir, &["--offline", "search", "SHT45"]);
    assert!(ok && text.contains("2026-12-10-note.md"), "{text}");
    let (ok, text) = loci(&dir, &["--offline", "search", "wiki page attic"]);
    assert!(ok && text.contains("page.md"), "{text}");
    // and they are pruned like any source when a note goes away
    std::fs::remove_file(dir.join("memories").join("2026-12-10-note.md")).unwrap();
    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");
    let (ok, text) = loci(&dir, &["--offline", "search", "SHT45"]);
    assert!(ok && text.contains("(no results)"), "{text}");
}

#[test]
fn the_console_opens_the_instances_own_index() {
    // With sources configured, `loci gui` built a second index of its own
    // under ./loci-demo-notes — embedding the whole corpus again — and a
    // note made in the console was invisible to `loci search` and to
    // `loci-mcp`. The console is a front-end to the instance's index.
    let dir = scratch("gui-instance");
    std::fs::create_dir(dir.join("notes")).unwrap();
    std::fs::write(dir.join("notes").join("a.md"), "humidity sensor notes").unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n", dir.join("notes").to_string_lossy())).unwrap();
    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");

    let mut console_process = gui_up(&dir, &["--offline"]);
    let port = console_process.port;
    let body = r#"{"title":"attic","text":"the attic sensor is a BME280"}"#;
    let answer = console(port, &format!(
        "POST /memory HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n\
         Content-Length: {}\r\nConnection: close\r\n\r\n{}", body.len(), body));
    let _ = console_process.child.kill();
    let (status, text) = answer.expect("the console answered");
    assert_eq!(status, 200, "{text}");

    // the note is where the instance keeps them, and in the instance's index
    let notes: Vec<String> = std::fs::read_dir(dir.join("memories")).unwrap().flatten()
        .map(|e| e.file_name().to_string_lossy().to_string()).collect();
    assert!(notes.iter().any(|n| n.ends_with("-attic.md")), "{notes:?}");
    let (ok, text) = loci(&dir, &["--offline", "search", "BME280"]);
    assert!(ok && text.contains("-attic.md"), "{text}");
    // and the next ingest keeps it
    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");
    let (ok, text) = loci(&dir, &["--offline", "search", "BME280"]);
    assert!(ok && text.contains("-attic.md"), "{text}");
    // no second index was built beside it
    assert!(!dir.join("loci-demo-notes").exists());
}

#[test]
fn a_console_opened_with_another_model_leaves_the_instances_index_alone() {
    // The console's own index follows whatever embedder it opens with, and
    // is rebuilt when that changes. An instance's index is not its to
    // rebuild: `loci gui --offline` over a real one — or a key missing from
    // the shell — would have replaced every vector in it.
    let dir = scratch("gui-model");
    std::fs::create_dir(dir.join("notes")).unwrap();
    std::fs::write(dir.join("notes").join("a.md"), "humidity sensor notes").unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n[embed]\napi_key = \"sk-test\"\n",
        dir.join("notes").to_string_lossy())).unwrap();
    // indexed offline: one model's vectors are in the store
    let (ok, text) = loci(&dir, &["--offline", "ingest"]);
    assert!(ok, "{text}");
    // …and a console that opens with another
    let mut console = Command::new(env!("CARGO_BIN_EXE_loci"))
        .current_dir(&dir)
        .env("HOME", &dir)
        .env_remove("LOCI_HOME")
        .args(["--config", "config.toml", "gui", "--port", "0"])
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .unwrap();
    let mut gone = None;
    for _ in 0..400 {
        if let Some(status) = console.try_wait().unwrap() {
            gone = Some(status);
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
    let Some(status) = gone else {
        let _ = console.kill();
        panic!("the console started on an index of another model");
    };
    let mut text = String::new();
    console.stdout.take().unwrap().read_to_string(&mut text).unwrap();
    console.stderr.take().unwrap().read_to_string(&mut text).unwrap();
    assert!(!status.success());
    assert!(text.contains("another embedding model") && text.contains("--offline"), "{text}");
    // the index is as it was
    let (ok, text) = loci(&dir, &["--offline", "search", "humidity"]);
    assert!(ok && text.contains("a.md"), "{text}");
}

#[test]
fn a_tokenizer_this_build_does_not_have_is_said_not_slipped_past() {
    // `jieba` is the Python build's fourth tokenizer. Configured, the native
    // build ranked by keywords with `default` instead and said nothing —
    // the lexical half of every search was not the one the index was built
    // with, and nothing ranked where it should have.
    let dir = scratch("tokenizer");
    std::fs::write(dir.join("a.md"), "humidity sensor notes").unwrap();
    std::fs::write(dir.join("config.toml"), format!(
        "[[sources]]\npath = {:?}\n[bm25]\ntokenizer = \"jieba\"\n", dir.to_string_lossy())).unwrap();
    let (ok, text) = loci(&dir, &["--offline", "search", "humidity"]);
    assert!(ok, "{text}");
    assert!(text.contains("bm25.tokenizer") && text.contains("jieba"),
            "the tokenizer is named: {text}");
}
