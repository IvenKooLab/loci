//! Hybrid retrieval: vector recall fused with BM25 over Reciprocal Rank Fusion.
//!
//! RRF is used instead of score addition because the two halves are not
//! commensurable — cosine distance is bounded, BM25 is not — so only the rank
//! within each list is trusted. `rrf_k` = 60 is the constant from the original
//! paper and matches the Python implementation, so rankings survive migration.

use std::collections::HashMap;

use anyhow::Result;

use crate::bm25::{Bm25Index, Bm25Params};
use crate::embed::Embedder;
use crate::store::{Store, StoredChunk};
use crate::tokenizer::{identifier_runs, Tokenizer};

#[derive(Debug, Clone)]
pub struct RetrievalConfig {
    pub top_k: usize,
    pub hybrid: bool,
    /// Rank by BM25 alone. For the offline demo (the hash embedder measures
    /// token overlap, not meaning — calling that "vector search" would be a
    /// claim it cannot back) and for users who want pure keyword retrieval.
    pub lexical_only: bool,
    pub rrf_k: f64,
    pub tokenizer: Tokenizer,
    /// Chunks retained per query across both halves before truncation.
    pub fetch_factor: usize,
}

impl Default for RetrievalConfig {
    fn default() -> Self {
        Self {
            top_k: 5,
            hybrid: true,
            lexical_only: false,
            rrf_k: 60.0,
            tokenizer: Tokenizer::Default,
            fetch_factor: 4,
        }
    }
}

/// One fused hit, carrying everything a citation needs.
#[derive(Debug, Clone)]
pub struct Hit {
    pub id: String,
    pub source: String,
    pub section: String,
    pub text: String,
    pub tags: String,
    pub distance: Option<f32>,
    /// Rank-based fusion score; higher is better, not comparable across queries.
    pub score: f64,
}

#[derive(Debug, Clone, Default)]
pub struct Filters {
    pub tag: Option<String>,
    pub path_contains: Option<String>,
    pub since: Option<f64>,
}

impl Filters {
    pub fn is_empty(&self) -> bool {
        self.tag.is_none() && self.path_contains.is_none() && self.since.is_none()
    }

    fn matches(&self, h: &StoredChunk) -> bool {
        if let Some(tag) = &self.tag {
            // exact membership, not substring: `--tag rag` must not hit "storage"
            let want = tag.to_lowercase();
            let hit = h
                .tags
                .split(',')
                .any(|t| t.trim().to_lowercase() == want);
            if !hit {
                return false;
            }
        }
        if let Some(p) = &self.path_contains {
            let needle = p.to_lowercase().replace('\\', "/");
            if !h.source.to_lowercase().replace('\\', "/").contains(&needle) {
                return false;
            }
        }
        if let Some(since) = self.since {
            if h.mtime < since {
                return false;
            }
        }
        true
    }
}

pub struct Retriever<'a> {
    store: &'a Store,
    embedder: &'a dyn Embedder,
    cfg: RetrievalConfig,
    /// BM25 over the whole corpus, built lazily and reused while the store is
    /// unchanged — rebuilding it per query was the single biggest cost in the
    /// Python implementation.
    bm25: Option<Bm25Index>,
    bm25_key: Option<usize>,
}

impl<'a> Retriever<'a> {
    pub fn new(store: &'a Store, embedder: &'a dyn Embedder, cfg: RetrievalConfig) -> Self {
        Self { store, embedder, cfg, bm25: None, bm25_key: None }
    }

    /// Drop the cached lexical index; call after any write to the store.
    pub fn invalidate(&mut self) {
        self.bm25 = None;
        self.bm25_key = None;
    }

    /// Lexical ranking for `query`, rebuilding the index only when the corpus
    /// size changed. Returns owned pairs so callers do not hold a borrow.
    /// Identifier-shaped literals in a query, lowercased.
    ///
    /// Plain words and pure numbers are excluded — they match too much text to
    /// be a precise signal.
    fn identifier_terms(query: &str) -> Vec<String> {
        let lowered = query.to_lowercase();
        identifier_runs(&lowered)
            .into_iter()
            .filter(|t| t.len() >= 3 && !t.chars().all(|c| c.is_ascii_digit()))
            .collect()
    }

    fn lexical_score(&mut self, query: &str) -> Result<Vec<(String, f64)>> {
        let count = self.store.count()?;
        let stale = self.bm25.is_none() || self.bm25_key != Some(count);
        let tokenizer = self.cfg.tokenizer;
        if stale {
            let docs = self.store.all_texts()?;
            self.bm25 = Some(Bm25Index::build(
                docs.iter().map(|(id, t)| (id.as_str(), t.as_str())),
                tokenizer,
                Bm25Params::default(),
            ));
            self.bm25_key = Some(count);
        }
        Ok(self
            .bm25
            .as_ref()
            .expect("just built")
            .score(query, tokenizer))
    }

    /// Reciprocal Rank Fusion over several ranked lists.
    fn fuse(&self, lists: &[Vec<(String, f64)>]) -> Vec<(String, f64)> {
        let mut scores: HashMap<String, f64> = HashMap::new();
        for list in lists {
            for (rank, (id, _)) in list.iter().enumerate() {
                *scores.entry(id.clone()).or_insert(0.0) += 1.0 / (self.cfg.rrf_k + rank as f64 + 1.0);
            }
        }
        let mut out: Vec<(String, f64)> = scores.into_iter().collect();
        out.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));
        out
    }

    pub fn search(&mut self, query: &str, filters: &Filters, k: Option<usize>) -> Result<Vec<Hit>> {
        // A host may send any integer for k — u64::MAX has reached this line.
        // More hits than chunks cannot be returned, so k is bounded by the
        // store first: `limit * fetch_factor` overflowed on it, and the panic
        // took the whole MCP process down instead of answering the request.
        let limit = k.unwrap_or(self.cfg.top_k).min(self.store.count()?);
        if query.trim().is_empty() || limit == 0 {
            return Ok(Vec::new());
        }
        let fetch = if self.cfg.hybrid || self.cfg.lexical_only || !filters.is_empty() {
            limit.saturating_mul(self.cfg.fetch_factor).max(1)
        } else {
            limit.max(1)
        };

        let mut by_id: HashMap<String, StoredChunk> = HashMap::new();
        let mut ranked_lists: Vec<Vec<(String, f64)>> = Vec::new();

        if self.cfg.lexical_only {
            // keyword-only: BM25 ranks, and the chunks themselves are pulled by
            // id — no embedding call, no vector half
            let lexical = self.lexical_score(query)?;
            let top: Vec<(String, f64)> = lexical.into_iter().take(fetch).collect();
            let ids: Vec<String> = top.iter().map(|(id, _)| id.clone()).collect();
            for chunk in self.store.get_many(&ids)? {
                by_id.insert(chunk.id.clone(), chunk);
            }
            ranked_lists.push(top);
        } else {
            // the index's vectors are one model's: a query vector from another
            // is a point in another space, and the ranking it produces is noise
            self.store.require_embed(self.embedder.model())?;
            let query_vec = self.embedder.embed(&[query.to_string()])?;
            let query_vec = query_vec
                .into_iter()
                .next()
                .ok_or_else(|| anyhow::anyhow!("embedder returned no vector"))?;

            let vector_hits = self.store.vector_search(&query_vec, fetch)?;
            by_id.extend(
                vector_hits
                    .iter()
                    .map(|h| (h.id.clone(), h.clone())),
            );
            ranked_lists.push(
                vector_hits
                    .iter()
                    .enumerate()
                    .map(|(r, h)| (h.id.clone(), -(r as f64)))
                    .collect(),
            );

            if self.cfg.hybrid {
                let lexical = self.lexical_score(query)?;
                let top: Vec<(String, f64)> = lexical.into_iter().take(fetch).collect();
                let missing: Vec<String> = top
                    .iter()
                    .filter(|(id, _)| !by_id.contains_key(id))
                    .map(|(id, _)| id.clone())
                    .collect();
                for chunk in self.store.get_many(&missing)? {
                    by_id.insert(chunk.id.clone(), chunk);
                }
                ranked_lists.push(top);
            }
        }

        let mut fused = self.fuse(&ranked_lists);

        // Exact-literal channel for identifier-shaped queries: a specific
        // symbol should not have to win a semantic ranking. Additive — it
        // promotes chunks containing the literal string, never drops one.
        let terms = Self::identifier_terms(query);
        if !terms.is_empty() {
            let texts = self.store.all_texts()?;
            let mut boost: HashMap<String, f64> = HashMap::new();
            for (id, text) in &texts {
                let lowered = text.to_lowercase();
                let hits = terms.iter().filter(|t| lowered.contains(t.as_str())).count();
                if hits > 0 {
                    boost.insert(id.clone(), hits as f64);
                }
            }
            if !boost.is_empty() {
                for (id, score) in fused.iter_mut() {
                    if let Some(b) = boost.get(id) {
                        *score += b;
                    }
                }
                // a literal match outside the fused candidates is a channel of
                // its own; it must be able to surface, so give it an entry —
                // and its chunk, which no ranking loaded: the look-up below
                // goes by chunk, and skipped every such entry
                let known: std::collections::HashSet<String> =
                    fused.iter().map(|(id, _)| id.clone()).collect();
                let extra: Vec<(String, f64)> = boost
                    .iter()
                    .filter(|(id, _)| !known.contains(*id))
                    .map(|(id, b)| (id.clone(), *b))
                    .collect();
                let unloaded: Vec<String> = extra
                    .iter()
                    .filter(|(id, _)| !by_id.contains_key(id))
                    .map(|(id, _)| id.clone())
                    .collect();
                for chunk in self.store.get_many(&unloaded)? {
                    by_id.insert(chunk.id.clone(), chunk);
                }
                fused.extend(extra);
                fused.sort_by(|a, b| {
                    b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal)
                });
            }
        }

        let mut out = Vec::new();
        for (id, score) in fused {
            let Some(chunk) = by_id.get(&id) else { continue };
            if !filters.matches(chunk) {
                continue;
            }
            out.push(Hit {
                id: chunk.id.clone(),
                source: chunk.source.clone(),
                section: chunk.section.clone(),
                text: chunk.text.clone(),
                tags: chunk.tags.clone(),
                distance: chunk.distance,
                score,
            });
            if out.len() == limit {
                break;
            }
        }
        Ok(out)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::embed::HashEmbedder;

    fn seeded() -> (Store, HashEmbedder) {
        use std::sync::atomic::{AtomicU64, Ordering};
        static SEQ: AtomicU64 = AtomicU64::new(0);
        let dir = std::env::temp_dir().join(format!(
            "loci-ret-{}-{}",
            std::process::id(),
            SEQ.fetch_add(1, Ordering::Relaxed)
        ));
        let _ = std::fs::remove_dir_all(&dir);
        let store = Store::open(dir.join("index.db")).unwrap();
        let emb = HashEmbedder::default();

        for (src, text, tags) in [
            ("/aurora/decisions.md", "the SHT45 replaced the BME280 for humidity accuracy", "aurora,hardware"),
            ("/aurora/notes.md", "wifi retries cost 120 mAh during the storm", "aurora,ops"),
            ("/reading/list.md", "a book about voltage references and grounding", "reading"),
        ] {
            let v = emb.embed(&[text.to_string()]).unwrap();
            let chunks = vec![(text.to_string(), "S".to_string())];
            store
                .upsert_source(&crate::store::SourceWrite {
                    source: src,
                    file_hash: "h",
                    mtime: 1_700_000_000.0,
                    tags,
                    chunks: &chunks,
                    chashes: &["c".to_string()],
                    links: &[],
                    vectors: &v,
                })
                .unwrap();
        }
        (store, emb)
    }

    #[test]
    fn finds_the_relevant_chunk() {
        let (store, emb) = seeded();
        let mut r = Retriever::new(&store, &emb, RetrievalConfig::default());
        let hits = r.search("SHT45 humidity", &Filters::default(), None).unwrap();
        assert!(!hits.is_empty());
        assert!(hits[0].source.contains("decisions"));
        assert_eq!(hits[0].section, "S");
    }

    #[test]
    fn a_huge_k_returns_every_hit_instead_of_panicking() {
        // `brain_search` with `k: u64::MAX` reached `limit * fetch_factor`,
        // overflowed, and the panic ended the MCP process: no answer to that
        // request and a dead pipe for every later one.
        let (store, emb) = seeded();
        let mut r = Retriever::new(&store, &emb, RetrievalConfig::default());
        let hits = r.search("humidity", &Filters::default(), Some(usize::MAX)).unwrap();
        assert_eq!(hits.len(), 3);                       // the whole corpus, once each
        let mut ids: Vec<&str> = hits.iter().map(|h| h.id.as_str()).collect();
        ids.sort_unstable();
        ids.dedup();
        assert_eq!(ids.len(), hits.len());

        // keyword-only ranks by BM25, so only the note that has the word is a
        // hit — but it is answered, not a panic
        let mut r = Retriever::new(
            &store,
            &emb,
            RetrievalConfig { lexical_only: true, ..Default::default() },
        );
        let hits = r.search("humidity", &Filters::default(), Some(usize::MAX)).unwrap();
        assert_eq!(hits.len(), 1);
        assert!(hits[0].source.contains("decisions"));
    }

    #[test]
    fn tag_filter_is_exact_membership() {
        let (store, emb) = seeded();
        let mut r = Retriever::new(&store, &emb, RetrievalConfig::default());
        let f = Filters { tag: Some("ops".into()), ..Default::default() };
        let hits = r.search("wifi", &f, None).unwrap();
        assert!(!hits.is_empty());
        assert!(hits.iter().all(|h| h.tags.split(',').any(|t| t.trim() == "ops")));

        // "op" must not match "ops"
        let f = Filters { tag: Some("op".into()), ..Default::default() };
        assert!(r.search("wifi", &f, None).unwrap().is_empty());
    }

    #[test]
    fn path_filter_narrows() {
        let (store, emb) = seeded();
        let mut r = Retriever::new(&store, &emb, RetrievalConfig::default());
        let f = Filters { path_contains: Some("reading".into()), ..Default::default() };
        let hits = r.search("voltage", &f, None).unwrap();
        assert!(hits.iter().all(|h| h.source.contains("reading")));
    }

    #[test]
    fn k_limits_results() {
        let (store, emb) = seeded();
        let mut r = Retriever::new(&store, &emb, RetrievalConfig::default());
        assert!(r.search("a", &Filters::default(), Some(1)).unwrap().len() <= 1);
    }

    #[test]
    fn blank_query_returns_nothing() {
        let (store, emb) = seeded();
        let mut r = Retriever::new(&store, &emb, RetrievalConfig::default());
        assert!(r.search("   ", &Filters::default(), None).unwrap().is_empty());
    }

    #[test]
    fn vector_only_mode_still_works() {
        let (store, emb) = seeded();
        let cfg = RetrievalConfig { hybrid: false, ..Default::default() };
        let mut r = Retriever::new(&store, &emb, cfg);
        assert!(!r.search("SHT45", &Filters::default(), None).unwrap().is_empty());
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
    fn a_query_is_not_embedded_with_another_model_than_the_index() {
        // The index's vectors are one model's; a query vector from another
        // model is a point in another space. The comparison is meaningless
        // and says nothing — every search after a model change in config
        // ranked by noise. The Python build refuses at the store
        // ("embedding model changed … Re-run with --force").
        let (store, emb) = seeded();
        store.set_meta("embed_model", emb.model()).unwrap();   // as an ingest records it
        let other = OtherModel(HashEmbedder::default());
        let mut r = Retriever::new(&store, &other, RetrievalConfig::default());
        let error = r.search("humidity", &Filters::default(), None).unwrap_err();
        assert!(format!("{error:#}").contains("embedding model changed"), "{error:#}");

        // keyword-only ranks by BM25 and embeds nothing: nothing to refuse
        let mut r = Retriever::new(&store, &other, RetrievalConfig { lexical_only: true, ..Default::default() });
        assert!(!r.search("humidity", &Filters::default(), None).unwrap().is_empty());
    }

    #[test]
    fn cache_invalidates_when_corpus_changes() {
        let (store, emb) = seeded();
        // scope the retriever so the store can be written afterwards
        let first = {
            let mut r = Retriever::new(&store, &emb, RetrievalConfig::default());
            r.search("humidity", &Filters::default(), None).unwrap()
        };
        let v = emb
            .embed(&["a brand new note about humidity sensors".to_string()])
            .unwrap();
        let chunks = vec![(
            "a brand new note about humidity sensors".to_string(),
            String::new(),
        )];
        store
            .upsert_source(&crate::store::SourceWrite {
                source: "/new.md",
                file_hash: "h",
                mtime: 1.0,
                tags: "",
                chunks: &chunks,
                chashes: &["c".to_string()],
                vectors: &v,
                links: &[],
            })
            .unwrap();
        let second = {
            let mut r = Retriever::new(&store, &emb, RetrievalConfig::default());
            r.search("humidity", &Filters::default(), None).unwrap()
        };
        assert!(
            second.iter().any(|h| h.source == "/new.md"),
            "{first:?} {second:?}"
        );
    }

    /// Identifiers must be findable by their exact spelling (review thread:
    /// "searching for a specific symbol shouldn't depend on the semantic
    /// ranking"). `user_id` and `user-id` are different strings and must
    /// surface different documents.
    #[test]
    fn exact_identifier_beats_the_vector_favourite() {
        use crate::store::SourceWrite;
        let dir = std::env::temp_dir().join(format!("loci-ident-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let store = Store::open(dir.join("index.db")).unwrap();
        let emb = HashEmbedder::default();
        let docs = [
            ("/a.md", "the user id column is set during signup; user table has id"),
            ("/b.md", "call the user_id field from the API response"),
            ("/c.md", "use user-id in the header when proxying to the legacy service"),
        ];
        for (src, text) in docs {
            let vec = emb.embed(&[text.to_string()]).unwrap();
            let chunks = crate::chunker::split_markdown(
                text, crate::chunker::ChunkParams { size: 400, overlap: 0 });
            let pairs: Vec<(String, String)> = chunks
                .iter().map(|c| (c.text.clone(), c.section.clone())).collect();
            store.upsert_source(&SourceWrite {
                source: src, file_hash: "h", mtime: 0.0, tags: "",
                chunks: &pairs,
                chashes: &pairs.iter().map(|(t, _)| crate::loader::chunk_hash(t)).collect::<Vec<_>>(),
                vectors: &vec.into_iter().take(pairs.len()).collect::<Vec<_>>(),
                links: &[],
            }).unwrap();
        }
        let mut r = Retriever::new(&store, &emb, RetrievalConfig::default());

        let underscore = r.search("user_id", &Filters::default(), Some(3)).unwrap();
        assert_eq!(underscore[0].source, "/b.md", "got {:?}",
                   underscore.iter().map(|h| &h.source).collect::<Vec<_>>());

        let hyphen = r.search("user-id", &Filters::default(), Some(3)).unwrap();
        assert_eq!(hyphen[0].source, "/c.md", "got {:?}",
                   hyphen.iter().map(|h| &h.source).collect::<Vec<_>>());
    }

    /// A symbol named once in a long note, against six short notes that are
    /// all about the rest of the question: the semantic ranking is right to
    /// favour the short ones, and the exact-literal channel is the note's only
    /// way in.
    #[test]
    fn a_literal_match_outside_the_candidates_still_surfaces() {
        use crate::store::SourceWrite;
        let dir = std::env::temp_dir().join(format!("loci-buried-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let store = Store::open(dir.join("index.db")).unwrap();
        let emb = HashEmbedder::default();
        let filler: String = "the quarterly report covers regional budgets staffing and timelines for the rollout ".repeat(14);
        let mut docs: Vec<(String, String)> = (0..6)
            .map(|i| (format!("/short-{i}.md"),
                      format!("configure the kubernetes sidecar proxy, variant {i}: injection and ports")))
            .collect();
        docs.push(("/buried.md".to_string(), format!("{filler} the user_id column {filler}")));
        for (src, text) in &docs {
            // one chunk a note, whatever its length: the comparison is between notes
            let pairs: Vec<(String, String)> = vec![(text.clone(), String::new())];
            let vectors = emb.embed(&pairs.iter().map(|(t, _)| t.clone()).collect::<Vec<_>>()).unwrap();
            store.upsert_source(&SourceWrite {
                source: src, file_hash: "h", mtime: 0.0, tags: "",
                chunks: &pairs,
                chashes: &pairs.iter().map(|(t, _)| crate::loader::chunk_hash(t)).collect::<Vec<_>>(),
                vectors: &vectors,
                links: &[],
            }).unwrap();
        }
        // vector-only keeps one candidate for k = 1: the top semantic hit, a
        // short note. The long note is in no ranking's candidates, and the
        // literal channel is its only way in.
        let mut r = Retriever::new(&store, &emb, RetrievalConfig { hybrid: false, ..Default::default() });
        let hits = r.search("configure the kubernetes sidecar proxy for user_id",
                            &Filters::default(), Some(1)).unwrap();
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].source, "/buried.md",
                   "the only note that names user_id: {:?}", hits.iter().map(|h| &h.source).collect::<Vec<_>>());

        // hybrid: BM25 finds a rare word on its own, whatever its length
        let mut r = Retriever::new(&store, &emb, RetrievalConfig::default());
        let hits = r.search("configure the kubernetes sidecar proxy for user_id",
                            &Filters::default(), Some(1)).unwrap();
        assert_eq!(hits[0].source, "/buried.md");
    }
}
