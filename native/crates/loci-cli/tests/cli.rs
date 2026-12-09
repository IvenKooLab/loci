//! The `loci` binary, run the way a user runs it.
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
