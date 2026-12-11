//! Chunk store on SQLite: one row per chunk with its vector as a BLOB.
//!
//! Chroma was the reason the Python build needed a 40 MB native dependency and
//! a first-run telemetry opt-out. For a personal knowledge base the corpus is
//! tens of thousands of chunks at most, so a brute-force cosine over a
//! contiguous float array is both simpler and fast enough — and it makes the
//! whole index one portable file.

use std::collections::HashMap;
use std::path::{Path, PathBuf};

use anyhow::{Context, Result};
use rusqlite::{params, Connection};

#[derive(Debug, Clone)]
pub struct StoredChunk {
    pub id: String,
    pub source: String,
    pub chunk: u32,
    pub section: String,
    pub text: String,
    pub tags: String,
    pub mtime: f64,
    pub distance: Option<f32>,
}

pub struct Store {
    conn: Connection,
    path: PathBuf,
}

/// One file's worth of chunks, as handed to [`Store::upsert_source`].
pub struct SourceWrite<'a> {
    pub source: &'a str,
    pub file_hash: &'a str,
    pub mtime: f64,
    pub tags: &'a str,
    /// (text, heading breadcrumb)
    pub chunks: &'a [(String, String)],
    pub chashes: &'a [String],
    pub vectors: &'a [Vec<f32>],
    /// Outbound `[[wikilink]]` targets, de-duplicated by the loader.
    pub links: &'a [String],
}

fn now() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0)
}

fn f32_to_blob(v: &[f32]) -> Vec<u8> {
    let mut out = Vec::with_capacity(v.len() * 4);
    for x in v {
        out.extend_from_slice(&x.to_le_bytes());
    }
    out
}

fn blob_to_f32(b: &[u8]) -> Vec<f32> {
    // little-endian f32 per vector element; trailing bytes cannot occur because
    // f32_to_blob wrote them, but ignoring a partial tail beats panicking
    b.as_chunks::<4>()
        .0
        .iter()
        .map(|c| f32::from_le_bytes(*c))
        .collect()
}

/// The index was built with another embedding model — a statement about the
/// index, not about whatever was being written into it. A caller that holds
/// a user's file keeps it: deleting an upload over a config mismatch was the
/// old behaviour, in the Python console too.
#[derive(Debug)]
pub struct EmbedModelChanged(pub String);

impl std::fmt::Display for EmbedModelChanged {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for EmbedModelChanged {}

impl Store {
    pub fn open(path: impl AsRef<Path>) -> Result<Self> {
        let path = path.as_ref().to_path_buf();
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir).with_context(|| format!("create {dir:?}"))?;
        }
        let conn = Connection::open(&path).context("open store")?;
        // WAL lets readers and a writer work at once. Switching a fresh file
        // to it takes a lock the busy handler is not asked about, so a
        // second connection opening a brand-new index at the same moment
        // got "database is locked" on the spot. Ask first — an index that is
        // already WAL needs nothing — and take the switch of whoever won.
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
        loop {
            let mode: String = conn
                .pragma_query_value(None, "journal_mode", |r| r.get(0))
                .context("read journal_mode")?;
            if mode.eq_ignore_ascii_case("wal") {
                break;
            }
            let switched = conn.pragma_update(None, "journal_mode", "WAL");
            let busy = matches!(&switched,
                Err(rusqlite::Error::SqliteFailure(f, _)) if f.code == rusqlite::ErrorCode::DatabaseBusy);
            match switched {
                Ok(()) => break,
                Err(_) if busy && std::time::Instant::now() < deadline => {
                    std::thread::sleep(std::time::Duration::from_millis(20));
                }
                Err(e) => return Err(e).context("set journal_mode"),
            }
        }
        conn.execute_batch(
            r#"
            CREATE TABLE IF NOT EXISTS chunks (
                id      TEXT PRIMARY KEY,
                source  TEXT NOT NULL,
                chunk   INTEGER NOT NULL,
                section TEXT NOT NULL DEFAULT '',
                text    TEXT NOT NULL,
                tags    TEXT NOT NULL DEFAULT '',
                mtime   REAL NOT NULL DEFAULT 0,
                hash    TEXT NOT NULL DEFAULT '',
                chash   TEXT NOT NULL DEFAULT '',
                vec     BLOB NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source);
            CREATE TABLE IF NOT EXISTS files (
                path TEXT PRIMARY KEY,
                hash TEXT NOT NULL,
                mtime REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS links (
                source TEXT NOT NULL,
                target TEXT NOT NULL,
                PRIMARY KEY (source, target)
            );
            CREATE INDEX IF NOT EXISTS idx_links_source ON links(source);
            CREATE INDEX IF NOT EXISTS idx_links_target ON links(target);
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                val TEXT NOT NULL
            );
            "#,
        ).context("make the schema")?;
        Ok(Self { conn, path })
    }

    /// The embedding model every vector in this index is from — `None` while
    /// it holds none, or when nothing ever put it on record.
    pub fn built_with(&self) -> Result<Option<String>> {
        Ok(if self.count()? == 0 { None } else { self.meta("embed_model")? })
    }

    /// Refuse a second embedding model over this index.
    ///
    /// Mixing vector spaces — another model, another dimension — poisons
    /// retrieval, and silently when the dimensions happen to match. The
    /// Python build guards its collection for the same reason
    /// (`Store.ensure_embed`).
    pub fn require_embed(&self, model: &str) -> Result<()> {
        match self.built_with()? {
            Some(previous) if previous != model => Err(
                EmbedModelChanged(format!(
                    "embedding model changed: index was built with {previous}, config now has \
                     {model}. Re-run with --force to rebuild the index from scratch."
                ))
                .into(),
            ),
            _ => Ok(()),
        }
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    pub fn count(&self) -> Result<usize> {
        let n: i64 = self
            .conn
            .query_row("SELECT COUNT(*) FROM chunks", [], |r| r.get(0))?;
        Ok(n as usize)
    }

    pub fn indexed_hash(&self, path: &str) -> Result<Option<String>> {
        let mut stmt = self.conn.prepare("SELECT hash FROM files WHERE path = ?1")?;
        let mut rows = stmt.query(params![path])?;
        Ok(match rows.next()? {
            Some(r) => Some(r.get(0)?),
            None => None,
        })
    }

    pub fn sources(&self) -> Result<Vec<String>> {
        let mut stmt = self
            .conn
            .prepare("SELECT DISTINCT source FROM chunks ORDER BY source")?;
        let rows = stmt.query_map([], |r| r.get::<_, String>(0))?;
        Ok(rows.collect::<rusqlite::Result<Vec<_>>>()?)
    }

    pub fn per_source(&self) -> Result<HashMap<String, usize>> {
        let mut stmt = self
            .conn
            .prepare("SELECT source, COUNT(*) FROM chunks GROUP BY source")?;
        let rows = stmt.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?)))?;
        let mut out = HashMap::new();
        for row in rows {
            let (src, n) = row?;
            out.insert(src, n as usize);
        }
        Ok(out)
    }

    pub fn delete_source(&self, source: &str) -> Result<()> {
        self.conn.execute("DELETE FROM chunks WHERE source = ?1", params![source])?;
        self.conn.execute("DELETE FROM files WHERE path = ?1", params![source])?;
        self.conn.execute("DELETE FROM links WHERE source = ?1", params![source])?;
        Ok(())
    }

    /// Replace every chunk of `source`. Idempotent: re-indexing a file never
    /// leaves duplicates behind.
    pub fn upsert_source(&self, doc: &SourceWrite<'_>) -> Result<usize> {
        let SourceWrite { source, file_hash, mtime, tags, chunks, chashes, vectors, links } = doc;
        // &self on purpose: rusqlite's unchecked_transaction only needs a
        // shared connection, and this keeps the store shareable behind Arc
        let tx = self.conn.unchecked_transaction()?;
        tx.execute("DELETE FROM chunks WHERE source = ?1", params![source])?;
        {
            let mut stmt = tx.prepare(
                "INSERT INTO chunks (id, source, chunk, section, text, tags, mtime, hash, chash, vec)
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10)",
            )?;
            for (i, (text, section)) in chunks.iter().enumerate() {
                let id = format!("{source}::{i}");
                stmt.execute(params![
                    id,
                    source,
                    i as i64,
                    section,
                    text,
                    tags,
                    mtime,
                    file_hash,
                    chashes.get(i).cloned().unwrap_or_default(),
                    f32_to_blob(&vectors[i])
                ])?;
            }
        }
        {
            // outbound links are rebuilt wholesale: the file changed, so its
            // link set may have too, and stale edges would haunt the graph
            tx.execute("DELETE FROM links WHERE source = ?1", params![source])?;
            let mut stmt = tx.prepare(
                "INSERT OR IGNORE INTO links (source, target) VALUES (?1, ?2)",
            )?;
            for target in links.iter() {
                if !target.is_empty() {
                    stmt.execute(params![source, target])?;
                }
            }
        }
        tx.execute(
            "INSERT INTO files (path, hash, mtime) VALUES (?1, ?2, ?3)
             ON CONFLICT(path) DO UPDATE SET hash = excluded.hash, mtime = excluded.mtime",
            params![source, file_hash, mtime],
        )?;
        tx.commit()?;
        Ok(chunks.len())
    }

    /// Existing chunk texts for a file, keyed by content hash, so an unchanged
    /// chunk keeps its vector on re-index.
    pub fn reuse_map(&self, source: &str) -> Result<HashMap<String, Vec<f32>>> {
        let mut stmt = self
            .conn
            .prepare("SELECT chash, vec FROM chunks WHERE source = ?1")?;
        let rows = stmt.query_map(params![source], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, Vec<u8>>(1)?))
        })?;
        let mut out = HashMap::new();
        for row in rows {
            let (chash, blob) = row?;
            if !chash.is_empty() {
                out.insert(chash, blob_to_f32(&blob));
            }
        }
        Ok(out)
    }

    /// All chunks as (id, text) — the corpus the BM25 side is built over.
    pub fn all_texts(&self) -> Result<Vec<(String, String)>> {
        let mut stmt = self.conn.prepare("SELECT id, text FROM chunks")?;
        let rows = stmt.query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?;
        Ok(rows.collect::<rusqlite::Result<Vec<_>>>()?)
    }

    /// One source's chunk texts in reading order — the `brain://note/…`
    /// resource. Empty when nothing under that path is indexed.
    pub fn texts_of(&self, source: &str) -> Result<Vec<String>> {
        let mut stmt = self
            .conn
            .prepare("SELECT text FROM chunks WHERE source = ?1 ORDER BY chunk")?;
        let rows = stmt.query_map(params![source], |r| r.get::<_, String>(0))?;
        Ok(rows.collect::<rusqlite::Result<Vec<_>>>()?)
    }

    /// Brute-force cosine. Vectors are stored L2-normalized by the embedder, so
    /// a dot product is the cosine similarity.
    pub fn vector_search(&self, query: &[f32], limit: usize) -> Result<Vec<StoredChunk>> {
        let mut stmt = self.conn.prepare(
            "SELECT id, source, chunk, section, text, tags, mtime, vec FROM chunks",
        )?;
        let rows = stmt.query_map([], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, i64>(2)?,
                r.get::<_, String>(3)?,
                r.get::<_, String>(4)?,
                r.get::<_, String>(5)?,
                r.get::<_, f64>(6)?,
                r.get::<_, Vec<u8>>(7)?,
            ))
        })?;

        let mut scored: Vec<(f32, StoredChunk)> = Vec::new();
        for row in rows {
            let (id, source, chunk, section, text, tags, mtime, blob) = row?;
            let v = blob_to_f32(&blob);
            if v.len() != query.len() {
                continue; // different embedding model; the fingerprint check catches it
            }
            let dot: f32 = v.iter().zip(query).map(|(a, b)| a * b).sum();
            scored.push((
                dot,
                StoredChunk {
                    id,
                    source,
                    chunk: chunk as u32,
                    section,
                    text,
                    tags,
                    mtime,
                    distance: Some(1.0 - dot),
                },
            ));
        }
        scored.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
        Ok(scored.into_iter().take(limit).map(|(_, c)| c).collect())
    }

    /// `{source: [outbound targets]}` — the wikilink graph, same shape as the
    /// Python build's link_map.
    pub fn link_map(&self) -> Result<Vec<(String, Vec<String>)>> {
        let mut stmt = self.conn.prepare(
            "SELECT source, target FROM links ORDER BY source, target",
        )?;
        let rows = stmt.query_map([], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
        })?;
        let mut out: Vec<(String, Vec<String>)> = Vec::new();
        for row in rows {
            let (src, tgt) = row?;
            match out.last_mut() {
                Some((s, targets)) if *s == src => targets.push(tgt),
                _ => out.push((src, vec![tgt])),
            }
        }
        Ok(out)
    }

    /// Every chunk as an export row (JSON value), for `loci export`.
    pub fn dump_rows(&self) -> Result<Vec<serde_json::Value>> {
        let mut stmt = self.conn.prepare(
            "SELECT id, source, chunk, section, text, tags, mtime, hash, chash, vec
             FROM chunks ORDER BY source, chunk",
        )?;
        let rows = stmt.query_map([], |r| {
            Ok((
                r.get::<_, String>(0)?, r.get::<_, String>(1)?, r.get::<_, i64>(2)?,
                r.get::<_, String>(3)?, r.get::<_, String>(4)?, r.get::<_, String>(5)?,
                r.get::<_, f64>(6)?, r.get::<_, String>(7)?, r.get::<_, String>(8)?,
                r.get::<_, Vec<u8>>(9)?,
            ))
        })?;
        let mut out = Vec::new();
        for row in rows {
            let (id, source, chunk, section, text, tags, mtime, hash, chash, blob) = row?;
            let vec: Vec<f32> = blob_to_f32(&blob);
            let links = self
                .conn
                .prepare("SELECT target FROM links WHERE source = ?1 ORDER BY target")?
                .query_map(params![source], |r| r.get::<_, String>(0))?
                .filter_map(Result::ok)
                .collect::<Vec<String>>();
            // one comma-joined string, on every row of the file's: the shape
            // of the Python build's `loci export`, whose readers split on
            // the comma — an array would meet `.split(",")`
            let joined = links.join(",");
            out.push(serde_json::json!({
                "id": id, "source": source, "chunk": chunk, "section": section,
                "text": text, "tags": tags, "mtime": mtime, "hash": hash,
                "chash": chash, "vec": vec, "links": joined,
            }));
        }
        Ok(out)
    }

    pub fn get_many(&self, ids: &[String]) -> Result<Vec<StoredChunk>> {
        let mut out = Vec::new();
        let mut stmt = self.conn.prepare(
            "SELECT id, source, chunk, section, text, tags, mtime FROM chunks WHERE id = ?1",
        )?;
        for id in ids {
            let mut rows = stmt.query(params![id])?;
            if let Some(r) = rows.next()? {
                out.push(StoredChunk {
                    id: r.get(0)?,
                    source: r.get(1)?,
                    chunk: r.get::<_, i64>(2)? as u32,
                    section: r.get(3)?,
                    text: r.get(4)?,
                    tags: r.get(5)?,
                    mtime: r.get(6)?,
                    distance: None,
                });
            }
        }
        Ok(out)
    }

    // ---- embedding-space fingerprint ----

    pub fn set_meta(&self, key: &str, val: &str) -> Result<()> {
        self.conn.execute(
            "INSERT INTO meta (key, val) VALUES (?1, ?2)
             ON CONFLICT(key) DO UPDATE SET val = excluded.val",
            params![key, val],
        )?;
        Ok(())
    }

    pub fn meta(&self, key: &str) -> Result<Option<String>> {
        let mut stmt = self.conn.prepare("SELECT val FROM meta WHERE key = ?1")?;
        let mut rows = stmt.query(params![key])?;
        Ok(match rows.next()? {
            Some(r) => Some(r.get(0)?),
            None => None,
        })
    }

    pub fn touch(&self) -> Result<()> {
        self.set_meta("updated_at", &now().to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A directory no test has used before.
    fn fresh_dir(what: &str) -> PathBuf {
        // unique per call: tests in one binary run concurrently, and a shared
        // path made them see each other's rows
        use std::sync::atomic::{AtomicU64, Ordering};
        static SEQ: AtomicU64 = AtomicU64::new(0);
        let dir = std::env::temp_dir().join(format!(
            "loci-{what}-{}-{}",
            std::process::id(),
            SEQ.fetch_add(1, Ordering::Relaxed)
        ));
        let _ = std::fs::remove_dir_all(&dir);
        dir
    }

    fn store() -> Store {
        Store::open(fresh_dir("store").join("index.db")).unwrap()
    }

    fn vec(v: &[f32]) -> Vec<f32> {
        let n = v.iter().map(|x| x * x).sum::<f32>().sqrt();
        if n == 0.0 { v.to_vec() } else { v.iter().map(|x| x / n).collect() }
    }

    #[test]
    fn a_new_index_opened_from_several_threads_at_once_opens_for_all_of_them() {
        // The first open of a fresh file switches it to WAL, and that switch
        // takes a lock the busy handler is not asked about. Opened from
        // several threads at once — two agent sessions starting on a new
        // LOCI_HOME — every connection but the one that switched it failed
        // on the spot: "database is locked".
        for _ in 0..8 {
            let db = fresh_dir("open").join("index.db");   // does not exist yet
            let barrier = std::sync::Arc::new(std::sync::Barrier::new(16));
            let handles: Vec<_> = (0..16)
                .map(|_| {
                    let db = db.clone();
                    let barrier = std::sync::Arc::clone(&barrier);
                    std::thread::spawn(move || {
                        barrier.wait();
                        Store::open(&db).map(|_| ())
                    })
                })
                .collect();
            for h in handles {
                h.join().unwrap().expect("opened");
            }
            let mode: String = Connection::open(&db).unwrap()
                .pragma_query_value(None, "journal_mode", |r| r.get(0)).unwrap();
            assert_eq!(mode.to_ascii_lowercase(), "wal");
        }
    }

    #[test]
    fn a_second_writer_waits_for_its_turn_instead_of_failing() {
        // The console opens the store for every request, so writes from
        // several connections overlap as a matter of course: they wait for
        // the lock (SQLite's busy handler) and all of them land.
        let s = store();
        let db = s.path().to_path_buf();
        let barrier = std::sync::Arc::new(std::sync::Barrier::new(8));
        let handles: Vec<_> = (0..8)
            .map(|i| {
                let db = db.clone();
                let barrier = std::sync::Arc::clone(&barrier);
                std::thread::spawn(move || {
                    barrier.wait();
                    for round in 0..12 {
                        let store = Store::open(&db)?;
                        let chunks = vec![(format!("doc {i} {round}"), String::new())];
                        let (source, other) = (format!("/doc-{i}.md"), format!("/other-{i}.md"));
                        // as the console does it: read first (the vectors to
                        // reuse), embed, then write
                        store.reuse_map(&source)?;
                        std::thread::sleep(std::time::Duration::from_millis(2));
                        store.upsert_source(&SourceWrite {
                            source: &source, file_hash: "h", mtime: 0.0, tags: "",
                            chunks: &chunks, chashes: &["c".to_string()],
                            vectors: &[vec(&[1.0, 0.0])], links: &[],
                        })?;
                        store.delete_source(&other)?;
                        store.set_meta(&format!("key-{i}"), "v")?;
                    }
                    Ok::<(), anyhow::Error>(())
                })
            })
            .collect();
        for h in handles {
            h.join().unwrap().expect("every write went through");
        }
        assert_eq!(s.count().unwrap(), 8);
    }

    #[test]
    fn upsert_replaces_instead_of_duplicating() {
        let s = store();
        let chunks = vec![("a".to_string(), "S".to_string())];
        for h in ["h1", "h2"] {
            s.upsert_source(&SourceWrite {
                source: "/f.md", file_hash: h, mtime: 0.0, tags: "",
                chunks: &chunks, chashes: &["c1".to_string()],
                vectors: &[vec(&[1.0, 0.0])], links: &[],
            }).unwrap();
        }
        assert_eq!(s.count().unwrap(), 1);
        assert_eq!(s.indexed_hash("/f.md").unwrap().as_deref(), Some("h2"));
    }

    #[test]
    fn vector_search_orders_by_similarity() {
        let s = store();
        let a_chunks = vec![("x".to_string(), String::new())];
        s.upsert_source(&SourceWrite {
            source: "/a.md", file_hash: "h", mtime: 0.0, tags: "",
            chunks: &a_chunks, chashes: &["c".to_string()], vectors: &[vec(&[1.0, 0.0])], links: &[],
        }).unwrap();
        let b_chunks = vec![("y".to_string(), String::new())];
        s.upsert_source(&SourceWrite {
            source: "/b.md", file_hash: "h", mtime: 0.0, tags: "",
            chunks: &b_chunks, chashes: &["c".to_string()], vectors: &[vec(&[0.0, 1.0])], links: &[],
        }).unwrap();
        let hits = s.vector_search(&vec(&[0.9, 0.1]), 2).unwrap();
        assert_eq!(hits[0].source, "/a.md");
        assert!(hits[0].distance.unwrap() < hits[1].distance.unwrap());
    }

    #[test]
    fn reuse_map_survives_reindex() {
        let s = store();
        let chunks = vec![("x".to_string(), String::new())];
        s.upsert_source(&SourceWrite {
            source: "/a.md", file_hash: "h", mtime: 0.0, tags: "",
            chunks: &chunks, chashes: &["chash1".to_string()], vectors: &[vec(&[1.0, 0.0])], links: &[],
        }).unwrap();
        let map = s.reuse_map("/a.md").unwrap();
        assert!(map.contains_key("chash1"));
        assert_eq!(map["chash1"], vec![1.0, 0.0]);
    }

    #[test]
    fn per_source_counts_and_delete() {
        let s = store();
        let chunks = vec![("x".to_string(), String::new()), ("y".to_string(), String::new())];
        s.upsert_source(&SourceWrite {
            source: "/a.md", file_hash: "h", mtime: 0.0, tags: "",
            chunks: &chunks, chashes: &["1".to_string(), "2".to_string()],
            vectors: &[vec(&[1.0, 0.0]), vec(&[1.0, 0.0])], links: &[],
        }).unwrap();
        assert_eq!(s.per_source().unwrap()["/a.md"], 2);
        s.delete_source("/a.md").unwrap();
        assert_eq!(s.count().unwrap(), 0);
        assert!(s.indexed_hash("/a.md").unwrap().is_none());
    }

    #[test]
    fn mismatched_dimensions_are_skipped_not_fatal() {
        let s = store();
        let chunks = vec![("x".to_string(), String::new())];
        s.upsert_source(&SourceWrite {
            source: "/a.md", file_hash: "h", mtime: 0.0, tags: "",
            chunks: &chunks, chashes: &["c".to_string()], vectors: &[vec(&[1.0, 0.0])], links: &[],
        }).unwrap();
        let hits = s.vector_search(&vec(&[1.0, 0.0, 0.0]), 5).unwrap();
        assert!(hits.is_empty());
    }

    #[test]
    fn links_rebuild_wholesale_on_reindex() {
        let s = store();
        let write = |s: &Store, links: &[&str]| {
            s.upsert_source(&SourceWrite {
                source: "/n.md", file_hash: "h", mtime: 0.0, tags: "",
                chunks: &[("x".to_string(), String::new())],
                chashes: &["c".to_string()], vectors: &[vec(&[1.0, 0.0])],
                links: &links.iter().map(|s| s.to_string()).collect::<Vec<_>>(),
            }).unwrap();
        };
        write(&s, &["a.md", "b.md"]);
        let m = s.link_map().unwrap();
        assert_eq!(m, vec![("/n.md".to_string(), vec!["a.md".to_string(), "b.md".to_string()])]);

        // the file changed and dropped a link: the stale edge must not survive
        write(&s, &["a.md"]);
        assert_eq!(s.link_map().unwrap(),
                   vec![("/n.md".to_string(), vec!["a.md".to_string()])]);
    }

    #[test]
    fn duplicate_targets_are_ignored() {
        let s = store();
        s.upsert_source(&SourceWrite {
            source: "/n.md", file_hash: "h", mtime: 0.0, tags: "",
            chunks: &[("x".to_string(), String::new())],
            chashes: &["c".to_string()], vectors: &[vec(&[1.0, 0.0])],
            links: &["a.md".to_string(), "a.md".to_string()],
        }).unwrap();
        assert_eq!(s.link_map().unwrap()[0].1.len(), 1);
    }

    #[test]
    fn deleting_a_source_drops_its_edges() {
        let s = store();
        s.upsert_source(&SourceWrite {
            source: "/gone.md", file_hash: "h", mtime: 0.0, tags: "",
            chunks: &[("x".to_string(), String::new())],
            chashes: &["c".to_string()], vectors: &[vec(&[1.0])],
            links: &["other.md".to_string()],
        }).unwrap();
        s.delete_source("/gone.md").unwrap();
        assert!(s.link_map().unwrap().is_empty());
    }
}
