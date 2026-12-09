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

/// `loci …` with its config and index inside `dir`; stdout and stderr together.
fn loci(dir: &Path, args: &[&str]) -> (bool, String) {
    let out = Command::new(env!("CARGO_BIN_EXE_loci"))
        .arg("--config").arg(dir.join("config.toml"))
        .arg("--db").arg(dir.join("index.db"))
        .args(args)
        .output()
        .unwrap();
    let text = format!("{}{}",
                       String::from_utf8_lossy(&out.stdout),
                       String::from_utf8_lossy(&out.stderr));
    (out.status.success(), text)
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
