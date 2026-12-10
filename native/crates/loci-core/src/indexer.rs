//! Incremental indexing: scan sources, skip files whose content hash is
//! unchanged, reuse vectors for chunks that did not change, prune files that
//! disappeared. Same contract as `loci ingest`, so a re-run is cheap and safe.

use std::collections::{HashMap, HashSet};
use std::path::Path;

use anyhow::Result;

use crate::chunker::{split_markdown, ChunkParams};
use crate::config::Config;
use crate::embed::Embedder;
use crate::loader::{chunk_hash, scan_root, Document};
use crate::store::Store;

#[derive(Debug, Default)]
pub struct IngestReport {
    pub added: usize,
    pub updated: usize,
    pub skipped: usize,
    pub pruned: Vec<String>,
    pub chunks: usize,
    pub reused_vectors: usize,
}

/// Expand `[[sources]]` entries plus harness memory roots into documents.
pub fn collect_documents(cfg: &Config) -> Vec<Document> {
    let mut docs = Vec::new();
    let mut seen: HashSet<String> = HashSet::new();

    for source in &cfg.sources {
        for doc in scan_root(Path::new(&source.path)) {
            let key = doc.path.to_string_lossy().to_string();
            if seen.insert(key) {
                docs.push(doc);
            }
        }
    }
    // A harness root may be a directory, one file or a glob, and the harness
    // table knows how to read each kind (`harness::memory_files`). The scan
    // was handed the root's text for a directory's name, so a root written as
    // a glob matched nothing and the harness's notes were never indexed —
    // while its row in the table counted them.
    for harness in crate::harness::configured(cfg) {
        for doc in crate::harness::documents(&harness) {
            let key = doc.path.to_string_lossy().to_string();
            if seen.insert(key) {
                docs.push(doc);
            }
        }
    }
    // The directories loci writes into itself — the memories, the wiki —
    // are always part of the index, as in the Python build: a note put there
    // by hand, by a sync or by the other build is found by the next ingest.
    // Indexed only when the config listed them, they were not, and what the
    // prune step below keeps is what this function returns.
    for dir in cfg.curated_dirs() {
        for doc in scan_root(&dir) {
            let key = doc.path.to_string_lossy().to_string();
            if seen.insert(key) {
                docs.push(doc);
            }
        }
    }
    docs
}

pub fn ingest(
    cfg: &Config,
    store: &mut Store,
    embedder: &dyn Embedder,
    force: bool,
) -> Result<IngestReport> {
    // Missing vaults must not look like deleted documents to the prune step.
    // A source may be one file, as in the Python build's scanner.
    for source in &cfg.sources {
        let path = Path::new(&source.path);
        if !path.is_dir() && !path.is_file() {
            anyhow::bail!("source directory unavailable; index left unchanged: {}", source.path);
        }
    }
    // One vector space per index. A second model is refused before anything
    // is touched — the prune step included.
    if !force {
        store.require_embed(embedder.model())?;
    }
    let was_empty = store.count()? == 0;
    let unstamped = store.meta("embed_model")?.is_none();
    let mut embedded_dim: Option<usize> = None;

    let mut report = IngestReport::default();
    let docs = collect_documents(cfg);
    let keep: HashSet<String> = docs
        .iter()
        .map(|d| d.path.to_string_lossy().to_string())
        .collect();

    // prune files that no longer exist before indexing, so a moved file does
    // not leave its old chunks behind
    let existing = store.sources()?;
    for gone in existing.iter().filter(|s| !keep.contains(*s)) {
        store.delete_source(gone)?;
        report.pruned.push(gone.clone());
    }

    for doc in &docs {
        let path = doc.path.to_string_lossy().to_string();
        if !force {
            if let Some(hash) = store.indexed_hash(&path)? {
                if hash == doc.hash {
                    report.skipped += 1;
                    continue;
                }
                report.updated += 1;
            } else {
                report.added += 1;
            }
        } else {
            report.added += 1;
        }

        let (size, overlap) = chunk_params(cfg, &path);
        let chunks = split_markdown(&doc.body, ChunkParams { size, overlap });
        if chunks.is_empty() {
            store.delete_source(&path)?;
            continue;
        }

        let texts: Vec<String> = chunks.iter().map(|c| c.text.clone()).collect();
        let chashes: Vec<String> = texts.iter().map(|t| chunk_hash(t)).collect();

        // reuse vectors for unchanged chunks: a lightly edited file should not
        // re-embed the whole thing
        let existing_map: HashMap<String, Vec<f32>> = store.reuse_map(&path)?.into_iter().collect();
        let mut vectors: Vec<Option<Vec<f32>>> = chashes
            .iter()
            .map(|h| existing_map.get(h).cloned())
            .collect();
        let missing: Vec<usize> = vectors
            .iter()
            .enumerate()
            .filter(|(_, v)| v.is_none())
            .map(|(i, _)| i)
            .collect();
        report.reused_vectors += chashes.len() - missing.len();

        if !missing.is_empty() {
            let to_embed: Vec<String> = missing.iter().map(|i| texts[*i].clone()).collect();
            let fresh = embedder.embed(&to_embed)?;
            if fresh.len() != missing.len() {
                anyhow::bail!(
                    "embedder returned {} vectors for {} inputs",
                    fresh.len(),
                    missing.len()
                );
            }
            for (slot, vec) in missing.iter().zip(fresh) {
                if embedded_dim.is_none() {
                    embedded_dim = Some(vec.len());
                }
                vectors[*slot] = Some(vec);
            }
        }

        let final_vectors: Vec<Vec<f32>> = vectors.into_iter().map(|v| v.unwrap_or_default()).collect();
        let pairs: Vec<(String, String)> = chunks
            .iter()
            .map(|c| (c.text.clone(), c.section.clone()))
            .collect();
        let n = store.upsert_source(&crate::store::SourceWrite {
            source: &path,
            file_hash: &doc.hash,
            mtime: doc.mtime,
            tags: &doc.tags,
            chunks: &pairs,
            chashes: &chashes,
            vectors: &final_vectors,
            links: &doc.links,
        })?;
        report.chunks += n;
    }

    // Which model the index is from is put on record only when every vector
    // in it is that model's: after a rebuild, after a first ingest, or when
    // nothing was on record. It used to be written after every ingest, a
    // no-op one included — and each ingest ended by embedding a text to
    // learn the dimension. So switching the model in config and running
    // `loci ingest` mixed the new model into the old vectors and restamped
    // the index as the new model's; and an ingest with nothing to do made an
    // embedding request anyway (one that failed whenever the endpoint was
    // down, for an index that needed nothing).
    if force || was_empty || unstamped {
        store.set_meta("embed_model", embedder.model())?;
        if let Some(dim) = embedded_dim {
            store.set_meta("embed_dim", &dim.to_string())?;
        }
    }
    store.touch()?;
    Ok(report)
}

fn chunk_params(cfg: &Config, path: &str) -> (usize, usize) {
    // `path` is the note's canonical path and the source is spelled as
    // configured; `source_under` puts them on one footing and stops at a
    // directory boundary
    for source in &cfg.sources {
        if crate::loader::source_under(path, &source.path) {
            return (
                source.chunk_size.unwrap_or(cfg.chunk.size),
                source.chunk_overlap.unwrap_or(cfg.chunk.overlap),
            );
        }
    }
    (cfg.chunk.size, cfg.chunk.overlap)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::embed::HashEmbedder;

    fn tempdir(tag: &str) -> std::path::PathBuf {
        use std::sync::atomic::{AtomicU64, Ordering};
        static SEQ: AtomicU64 = AtomicU64::new(0);
        let dir = std::env::temp_dir().join(format!(
            "loci-idx-{tag}-{}-{}",
            std::process::id(),
            SEQ.fetch_add(1, Ordering::Relaxed)
        ));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn setup() -> (std::path::PathBuf, Config, Store, HashEmbedder) {
        let dir = tempdir("src");
        std::fs::write(dir.join("a.md"), "# A\n\nhumidity sensor decision").unwrap();
        std::fs::write(dir.join("b.md"), "# B\n\nwifi retries and power").unwrap();
        let mut cfg = Config::default();
        cfg.embed.api_key = "test".into();
        cfg.sources.push(crate::config::SourceConfig {
            path: dir.to_string_lossy().to_string(),
            chunk_size: None,
            chunk_overlap: None,
        });
        let store = Store::open(dir.join("index.db")).unwrap();
        (dir, cfg, store, HashEmbedder::default())
    }

    #[test]
    fn first_run_indexes_everything() {
        let (_dir, cfg, mut store, emb) = setup();
        let r = ingest(&cfg, &mut store, &emb, false).unwrap();
        assert_eq!(r.added, 2);
        assert_eq!(store.count().unwrap(), 2);
    }

    #[test]
    fn second_run_skips_unchanged_files() {
        let (_dir, cfg, mut store, emb) = setup();
        ingest(&cfg, &mut store, &emb, false).unwrap();
        let r = ingest(&cfg, &mut store, &emb, false).unwrap();
        assert_eq!(r.skipped, 2);
        assert_eq!(r.added, 0);
        assert_eq!(store.count().unwrap(), 2);
    }

    #[test]
    fn edited_file_is_updated_and_old_chunks_replaced() {
        let (dir, cfg, mut store, emb) = setup();
        ingest(&cfg, &mut store, &emb, false).unwrap();
        std::fs::write(dir.join("a.md"), "# A\n\ncompletely different content").unwrap();
        let r = ingest(&cfg, &mut store, &emb, false).unwrap();
        assert_eq!(r.updated, 1);
        assert_eq!(store.count().unwrap(), 2, "no duplicate rows");
    }

    #[cfg(unix)]
    #[test]
    fn a_sources_chunk_size_reaches_its_own_notes_and_no_others() {
        // The per-source `chunk_size` was picked with a plain prefix of the
        // path as configured. Notes are indexed under their canonical path,
        // so a source reached through a symlink got the default size for all
        // of them — and a source `…/notes` handed its size to every note of
        // `…/notes-archive`.
        let dir = tempdir("sizes");
        let notes = dir.join("notes");
        let archive = dir.join("notes-archive");
        std::fs::create_dir_all(&notes).unwrap();
        std::fs::create_dir_all(&archive).unwrap();
        let long = "word ".repeat(60);
        std::fs::write(notes.join("a.md"), &long).unwrap();
        std::fs::write(archive.join("b.md"), &long).unwrap();
        std::os::unix::fs::symlink(&notes, dir.join("link")).unwrap();
        let source = |path: &Path, size: Option<usize>| crate::config::SourceConfig {
            path: path.to_string_lossy().to_string(),
            chunk_size: size,
            chunk_overlap: size.map(|_| 0),
        };
        let emb = HashEmbedder::default();
        let chunks_of = |cfg: &Config, db: &Path, note: &Path| -> usize {
            let mut store = Store::open(db).unwrap();
            ingest(cfg, &mut store, &emb, true).unwrap();
            store
                .texts_of(&note.canonicalize().unwrap().to_string_lossy())
                .unwrap()
                .len()
        };

        let mut cfg = Config::default();
        cfg.embed.api_key = "test".into();
        cfg.sources = vec![source(&dir.join("link"), Some(50))];
        assert_eq!(chunks_of(&cfg, &dir.join("one.db"), &notes.join("a.md")), 6,
                   "the size did not reach the notes through the symlink");

        let mut cfg = Config::default();
        cfg.embed.api_key = "test".into();
        cfg.sources = vec![source(&notes, Some(50)), source(&archive, None)];
        assert_eq!(chunks_of(&cfg, &dir.join("two.db"), &notes.join("a.md")), 6);
        assert_eq!(chunks_of(&cfg, &dir.join("two.db"), &archive.join("b.md")), 1,
                   "the neighbour's size was handed to it");
    }

    #[test]
    fn deleted_file_is_pruned() {
        let (dir, cfg, mut store, emb) = setup();
        ingest(&cfg, &mut store, &emb, false).unwrap();
        std::fs::remove_file(dir.join("b.md")).unwrap();
        let r = ingest(&cfg, &mut store, &emb, false).unwrap();
        assert_eq!(r.pruned.len(), 1);
        assert_eq!(store.count().unwrap(), 1);
    }

    #[test]
    fn missing_source_does_not_prune_existing_index() {
        let (dir, cfg, mut store, emb) = setup();
        ingest(&cfg, &mut store, &emb, false).unwrap();
        let moved = dir.with_extension("offline");
        std::fs::rename(&dir, &moved).unwrap();
        let error = ingest(&cfg, &mut store, &emb, false).unwrap_err();
        assert!(error.to_string().contains("index left unchanged"));
        assert_eq!(store.count().unwrap(), 2);
        std::fs::rename(&moved, &dir).unwrap();
    }

    #[test]
    fn unchanged_chunks_reuse_their_vectors() {
        let (dir, cfg, mut store, emb) = setup();
        ingest(&cfg, &mut store, &emb, false).unwrap();
        // append a section: the first chunk is unchanged
        let mut text = std::fs::read_to_string(dir.join("a.md")).unwrap();
        text.push_str("\n\n## Extra\n\nmore notes here");
        std::fs::write(dir.join("a.md"), text).unwrap();
        let r = ingest(&cfg, &mut store, &emb, false).unwrap();
        assert!(r.reused_vectors >= 1, "{r:?}");
    }

    #[test]
    fn embedding_fingerprint_is_recorded() {
        let (_dir, cfg, mut store, emb) = setup();
        ingest(&cfg, &mut store, &emb, false).unwrap();
        assert_eq!(store.meta("embed_model").unwrap().as_deref(), Some("hash-64"));
        assert_eq!(store.meta("embed_dim").unwrap().as_deref(), Some("64"));
    }

    /// The hash embedder under another name: a second embedding model.
    struct OtherModel(HashEmbedder);

    impl Embedder for OtherModel {
        fn embed(&self, texts: &[String]) -> Result<Vec<Vec<f32>>> {
            self.0.embed(texts)
        }
        fn model(&self) -> &str {
            "another-model"
        }
    }

    #[test]
    fn a_second_embedding_model_is_refused_until_the_index_is_rebuilt() {
        // One vector space per index. A different model over the same index
        // mixes vector spaces: retrieval is poisoned — silently, when the
        // dimensions happen to match. The Python build refuses it at the
        // store ("embedding model changed … Re-run with --force"); this one
        // mixed, and then wrote the new model's name over the index.
        let (dir, cfg, mut store, emb) = setup();
        ingest(&cfg, &mut store, &emb, false).unwrap();
        std::fs::write(dir.join("c.md"), "# C\n\na third document about power").unwrap();

        let error = ingest(&cfg, &mut store, &OtherModel(HashEmbedder::default()), false).unwrap_err();
        assert!(format!("{error:#}").contains("embedding model changed"), "{error:#}");
        assert!(format!("{error:#}").contains("hash-64") && format!("{error:#}").contains("another-model"), "{error:#}");
        // nothing was touched: the new file is not in, the old vectors still are, on record as theirs
        assert_eq!(store.count().unwrap(), 2);
        assert!(!store.sources().unwrap().iter().any(|s| s.ends_with("c.md")));
        assert_eq!(store.meta("embed_model").unwrap().as_deref(), Some("hash-64"));

        // --force rebuilds, and then it is the first model that no longer fits
        let r = ingest(&cfg, &mut store, &OtherModel(HashEmbedder::default()), true).unwrap();
        assert_eq!(r.added, 3);
        assert_eq!(store.meta("embed_model").unwrap().as_deref(), Some("another-model"));
        assert!(ingest(&cfg, &mut store, &emb, false).unwrap_err().to_string().contains("embedding model changed"));
    }

    /// An embedder that must not be asked for anything.
    struct NoRequests;

    impl Embedder for NoRequests {
        fn embed(&self, _texts: &[String]) -> Result<Vec<Vec<f32>>> {
            anyhow::bail!("made an embedding request")
        }
        fn model(&self) -> &str {
            "hash-64"
        }
    }

    #[test]
    fn an_ingest_with_nothing_to_embed_makes_no_embedding_request() {
        // Every ingest ended by embedding one text to learn the model's
        // dimension — a no-op ingest too, so `loci ingest` on an unchanged
        // index failed whenever the endpoint was down, and cost a request
        // whenever it was up.
        let (_dir, cfg, mut store, emb) = setup();
        ingest(&cfg, &mut store, &emb, false).unwrap();
        let r = ingest(&cfg, &mut store, &NoRequests, false).unwrap();
        assert_eq!(r.skipped, 2);
    }
}
