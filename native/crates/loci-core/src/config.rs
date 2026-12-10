//! config.toml, parsed with the same shape as the Python build so an existing
//! instance directory keeps working after the migration.

use std::path::{Path, PathBuf};

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};

use crate::tokenizer::Tokenizer;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LlmConfig {
    #[serde(default)]
    pub base_url: String,
    #[serde(default)]
    pub api_key: String,
    #[serde(default)]
    pub model: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SourceConfig {
    pub path: String,
    #[serde(default)]
    pub chunk_size: Option<usize>,
    #[serde(default)]
    pub chunk_overlap: Option<usize>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChunkConfig {
    #[serde(default = "default_chunk_size")]
    pub size: usize,
    #[serde(default = "default_overlap")]
    pub overlap: usize,
}

fn default_chunk_size() -> usize { 800 }
fn default_overlap() -> usize { 100 }

impl Default for ChunkConfig {
    fn default() -> Self {
        Self { size: default_chunk_size(), overlap: default_overlap() }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RetrievalConfigFile {
    #[serde(default = "yes")]
    pub hybrid: bool,
    #[serde(default = "default_rrf")]
    pub rrf_k: f64,
    #[serde(default = "default_top_k")]
    pub top_k: usize,
}

fn yes() -> bool { true }
fn default_rrf() -> f64 { 60.0 }
fn default_top_k() -> usize { 5 }

impl Default for RetrievalConfigFile {
    fn default() -> Self {
        Self { hybrid: true, rrf_k: 60.0, top_k: 5 }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Bm25Config {
    /// "default" | "cjk_bigram" | "hyphen_join"
    #[serde(default = "default_tokenizer_name")]
    pub tokenizer: String,
}

fn default_tokenizer_name() -> String { "default".into() }

impl Default for Bm25Config {
    fn default() -> Self {
        Self { tokenizer: default_tokenizer_name() }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StoreConfig {
    #[serde(default = "default_store")]
    pub path: String,
}

fn default_store() -> String { "./index.db".into() }

impl Default for StoreConfig {
    fn default() -> Self {
        Self { path: default_store() }
    }
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct HttpConfig {
    /// Where harness logos live. A bare relative path means "in the instance"
    /// (beside the store), not "beside whatever directory we were started in".
    #[serde(default)]
    pub icons: String,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct Config {
    #[serde(default)]
    pub llm: LlmConfig,
    #[serde(default)]
    pub embed: LlmConfig,
    #[serde(default)]
    pub chunk: ChunkConfig,
    /// `[top_k] search` — the Python build's key for the hits per search,
    /// and the one config.example.toml ships. It decides `retrieval.top_k`.
    #[serde(default)]
    pub top_k: TopKConfig,
    #[serde(default)]
    pub retrieval: RetrievalConfigFile,
    #[serde(default)]
    pub bm25: Bm25Config,
    #[serde(default)]
    pub store: StoreConfig,
    #[serde(default, deserialize_with = "lenient_sources")]
    pub sources: Vec<SourceConfig>,
    #[serde(default)]
    pub harness: Vec<HarnessEntry>,
    #[serde(default)]
    pub http: HttpConfig,
}

/// `[[sources]]` the way the Python build reads them: an entry without a
/// usable path is skipped with a warning. Parsed strictly, one such entry —
/// its `path` commented out, say — was an error on every command, `doctor`
/// included, and nothing could say what was wrong with the config.
fn lenient_sources<'de, D: serde::Deserializer<'de>>(deserializer: D) -> Result<Vec<SourceConfig>, D::Error> {
    Ok(match toml::Value::deserialize(deserializer)? {
        toml::Value::Array(entries) => entries.into_iter().filter_map(source_or_warning).collect(),
        _ => {
            eprintln!("[warn] [[sources]] is not a table array — none loaded");
            Vec::new()
        }
    })
}

/// One `[[sources]]` entry, or `None` after saying why it is not one.
fn source_or_warning(entry: toml::Value) -> Option<SourceConfig> {
    let path = entry.get("path").and_then(toml::Value::as_str).map(str::trim).unwrap_or("");
    let source = if path.is_empty() { None } else { entry.clone().try_into().ok() };
    if source.is_none() {
        eprintln!("[warn] [[sources]] entry without a valid path skipped: {entry}");
    }
    source
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct TopKConfig {
    /// A signed integer on purpose: `0` or negative is said and replaced,
    /// not a parse error on every command.
    #[serde(default)]
    pub search: Option<i64>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct HarnessEntry {
    pub name: String,
    #[serde(default)]
    pub r#type: String,
    #[serde(default)]
    pub paths: Vec<String>,
    #[serde(default)]
    pub display: String,
}

impl LlmConfig {
    fn with_defaults(mut self, base: &str, model: &str) -> Self {
        if self.base_url.is_empty() {
            self.base_url = base.into();
        }
        if self.model.is_empty() {
            self.model = model.into();
        }
        self
    }
}

impl Default for LlmConfig {
    fn default() -> Self {
        Self {
            base_url: "https://api.openai.com/v1".into(),
            api_key: String::new(),
            model: String::new(),
        }
    }
}

/// A path as its user wrote it, with a leading `~` as the home directory.
fn expand_tilde(path: &str) -> PathBuf {
    let home = std::env::var_os("HOME").or_else(|| std::env::var_os("USERPROFILE"));
    match (home, path.strip_prefix("~/")) {
        (Some(home), Some(rest)) => PathBuf::from(home).join(rest),
        (Some(home), None) if path == "~" => PathBuf::from(home),
        _ => PathBuf::from(path),
    }
}

impl Config {
    pub fn load(path: impl AsRef<Path>) -> Result<Self> {
        let home = std::env::var_os("LOCI_HOME").map(PathBuf::from);
        Self::load_from(path.as_ref(), home.as_deref())
    }

    /// Where the config is read from: `LOCI_HOME/config.toml` when
    /// `LOCI_HOME` is set and `path` is the default, else `path` itself.
    pub fn location(path: impl AsRef<Path>) -> PathBuf {
        let path = path.as_ref();
        match std::env::var_os("LOCI_HOME") {
            Some(home) if path == Path::new("config.toml") => {
                expand_tilde(&PathBuf::from(home).to_string_lossy()).join("config.toml")
            }
            _ => path.to_path_buf(),
        }
    }

    /// Read the config at `path`.
    ///
    /// `home` is `LOCI_HOME`: it anchors an instance, as in the Python build.
    /// With the default config path the config is read from there, and every
    /// relative path in it — the store, the sources, the harness paths, the
    /// icons — is resolved against it, so the same config works from any
    /// directory. An MCP host launches its servers wherever it likes:
    /// "Point each MCP client at the same LOCI_HOME so they share the same
    /// config, index and memory files." This build never looked at it, so its
    /// server read `./config.toml` from the launch directory and answered
    /// from an empty index of its own.
    ///
    /// Without `LOCI_HOME` a relative path is relative to the directory the
    /// command runs in — there as well.
    pub fn load_from(path: &Path, home: Option<&Path>) -> Result<Self> {
        let home = home.map(|h| expand_tilde(&h.to_string_lossy()));
        let path: PathBuf = match &home {
            Some(home) if path == Path::new("config.toml") => home.join("config.toml"),
            _ => path.to_path_buf(),
        };
        let mut cfg: Config = if path.exists() {
            let text = std::fs::read_to_string(&path)
                .with_context(|| format!("read {path:?}"))?;
            toml::from_str(&text).with_context(|| format!("parse {path:?}"))?
        } else {
            eprintln!("[warn] {} not found — using defaults \
                       (first run: cp config.example.toml config.toml)", path.display());
            Config::default()
        };
        // provider defaults mirror the Python config: embed must be an
        // embedding model, llm defaults to the cheap chat model
        cfg.llm = cfg.llm.with_defaults("https://api.openai.com/v1", "gpt-4o-mini");
        cfg.embed = cfg
            .embed
            .with_defaults("https://api.openai.com/v1", "text-embedding-3-small");
        if let Ok(v) = std::env::var("BRAIN_LLM_API_KEY") {
            cfg.llm.api_key = v;
        }
        if let Ok(v) = std::env::var("BRAIN_EMBED_API_KEY") {
            cfg.embed.api_key = v;
        }
        cfg.expand_paths();
        if let Some(home) = &home {
            cfg.anchor_at(home);
        }
        cfg.place_store_beside_a_directory();
        // An ingest refuses a tokenizer it does not have (`validate`). Search
        // ran on with `default` and said nothing, so the lexical half of a
        // search was not the one the index was built with — for a config
        // that names `jieba`, the Python build's fourth, on every query.
        if Tokenizer::from_name(&cfg.bm25.tokenizer).is_none() {
            eprintln!(
                "[warn] bm25.tokenizer = {:?} is not one this build has {:?} — \
                 ranking by keywords uses \"default\" instead",
                cfg.bm25.tokenizer,
                Tokenizer::names()
            );
        }
        cfg.usable_settings();
        Ok(cfg)
    }

    /// A retrieval setting that cannot be used is said and replaced by the
    /// default, as the Python build loads one; and `[top_k] search` — the
    /// Python build's key, and the one config.example.toml ships — decides
    /// the hits per search. This build read only its own `retrieval.top_k`,
    /// so a config that said `search = 12` answered with five and nothing
    /// said so. The shared key wins when a config has both.
    fn usable_settings(&mut self) {
        // `rrf_k` is the denominator of every fused score, 1 / (rrf_k + rank +
        // 1): negative, it is zero for one rank, that candidate scores
        // infinity, and it jumps to the top of every search over the hit that
        // ranked first. `top_k = 0` answered every search with nothing.
        // Neither said a word; both are the default now, and it is said.
        if self.retrieval.top_k == 0 {
            eprintln!(
                "[warn] retrieval.top_k = 0 is not a positive integer — using {}",
                default_top_k()
            );
            self.retrieval.top_k = default_top_k();
        }
        match self.top_k.search {
            Some(search) if search >= 1 => {
                self.retrieval.top_k = usize::try_from(search).unwrap_or(usize::MAX);
            }
            Some(search) => {
                eprintln!(
                    "[warn] top_k.search = {search} is not a positive integer — using {}",
                    default_top_k()
                );
                self.retrieval.top_k = default_top_k();
            }
            None => {}
        }
        if !self.retrieval.rrf_k.is_finite() || self.retrieval.rrf_k < 0.0 {
            eprintln!(
                "[warn] retrieval.rrf_k = {:?} is not a non-negative number — using {}",
                self.retrieval.rrf_k,
                default_rrf()
            );
            self.retrieval.rrf_k = default_rrf();
        }
    }

    /// A `[store] path` that names a directory is the Python build's Chroma
    /// store: its default is "./chroma_db", and config.example.toml ships it.
    /// One SQLite file cannot be opened there — an instance that has run the
    /// Python build had every native command die with "unable to open
    /// database file: Error code 14". And run first where nothing was there
    /// yet, this build made a *file* of that name, after which the Python
    /// build could not start there ("File exists (os error 17)") with nothing
    /// to say why.
    ///
    /// So a directory — there already, or meant by a name with no extension —
    /// gets the index beside it, as "<directory>.index.db": the same instance
    /// directory, so everything that lives beside the store — the memories,
    /// the icons — stays where it was. A file is the store whatever its name.
    fn place_store_beside_a_directory(&mut self) {
        let path = PathBuf::from(&self.store.path);
        let name = path.file_name().map(|n| n.to_string_lossy()).unwrap_or_default();
        let a_directory = path.is_dir()
            || (!path.exists() && Path::new(name.as_ref()).extension().is_none());
        if !a_directory {
            return;
        }
        let beside = path.with_file_name(format!("{name}.index.db"));
        eprintln!(
            "[note] store.path {} is the Python build's directory — this build keeps its index \
             at {}",
            path.display(),
            beside.display()
        );
        self.store.path = beside.to_string_lossy().to_string();
    }

    /// Resolve every relative configured path against `base`.
    fn anchor_at(&mut self, base: &Path) {
        let anchored = |path: &str| -> String {
            let p = Path::new(path);
            if p.is_absolute() { path.to_string() } else { base.join(p).to_string_lossy().to_string() }
        };
        self.store.path = anchored(&self.store.path);
        self.http.icons = anchored(&self.http.icons);
        for source in &mut self.sources {
            source.path = anchored(&source.path);
        }
        for harness in &mut self.harness {
            for path in &mut harness.paths {
                *path = anchored(path);
            }
        }
    }

    /// `~` at the start of a configured path is the home directory, as it is
    /// to a shell. The Python build expands it wherever a path is used; this
    /// one took it literally — `loci ingest` answered "source directory
    /// unavailable: ~/notes", a harness with `paths = ["~/.codex/memories"]`
    /// held nothing, quietly, and a store at `~/index.db` was created under a
    /// directory named `~` inside whatever directory the command ran from.
    fn expand_paths(&mut self) {
        self.store.path = expand_tilde(&self.store.path).to_string_lossy().to_string();
        self.http.icons = expand_tilde(&self.http.icons).to_string_lossy().to_string();
        for source in &mut self.sources {
            source.path = expand_tilde(&source.path).to_string_lossy().to_string();
        }
        for harness in &mut self.harness {
            for path in &mut harness.paths {
                *path = expand_tilde(path).to_string_lossy().to_string();
            }
        }
    }

    pub fn tokenizer(&self) -> Tokenizer {
        Tokenizer::from_name(&self.bm25.tokenizer).unwrap_or_default()
    }

    pub fn store_path(&self) -> PathBuf {
        PathBuf::from(&self.store.path)
    }

    /// What the index cannot be built without: the embedding key, and a
    /// source. The Python build answers every index-backed tool with its
    /// setup guidance while any of these is missing.
    pub fn missing_for_index(&self) -> Vec<String> {
        let mut missing = Vec::new();
        if self.embed.api_key.is_empty() {
            missing.push("embed.api_key is not set (config.toml or BRAIN_EMBED_API_KEY)".to_string());
        }
        if self.sources.is_empty() && self.harness.is_empty() {
            missing.push("no sources configured — add at least one [[sources]] directory".to_string());
        }
        missing
    }

    /// Problems worth refusing to start for, in the order a user hits them.
    pub fn validate(&self) -> Vec<String> {
        let mut problems = self.missing_for_index();
        if Tokenizer::from_name(&self.bm25.tokenizer).is_none() {
            problems.push(format!(
                "bm25.tokenizer = {:?} is not one of {:?}",
                self.bm25.tokenizer,
                Tokenizer::names()
            ));
        }
        problems
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn defaults_match_the_python_build() {
        let cfg = Config::default();
        assert_eq!(cfg.chunk.size, 800);
        assert_eq!(cfg.chunk.overlap, 100);
        assert_eq!(cfg.retrieval.top_k, 5);
        assert_eq!(cfg.retrieval.rrf_k, 60.0);
        assert!(cfg.retrieval.hybrid);
        assert_eq!(cfg.bm25.tokenizer, "default");
    }

    /// A config as `load` leaves it, without a file behind it.
    fn loaded(text: &str) -> Config {
        let mut cfg: Config = toml::from_str(text).unwrap();
        cfg.usable_settings();
        cfg
    }

    #[test]
    fn the_top_k_section_decides_the_hits_per_search() {
        // `[top_k] search` is the Python build's key, and config.example.toml
        // ships it; `retrieval.top_k` is this build's own. An existing
        // config's setting used to be ignored — five hits, whatever it said.
        assert_eq!(loaded("[top_k]\nsearch = 12\n").retrieval.top_k, 12);
        assert_eq!(loaded("[retrieval]\ntop_k = 8\n").retrieval.top_k, 8);
        // the shared key wins when a config has both
        assert_eq!(loaded("[top_k]\nsearch = 3\n[retrieval]\ntop_k = 8\n").retrieval.top_k, 3);
        assert_eq!(loaded("").retrieval.top_k, 5);
    }

    #[test]
    fn a_top_k_that_cannot_be_used_is_said_and_replaced() {
        // `search = -3` used to be a parse error on every command
        assert_eq!(loaded("[top_k]\nsearch = -3\n").retrieval.top_k, 5);
        assert_eq!(loaded("[top_k]\nsearch = 0\n").retrieval.top_k, 5);
    }

    #[test]
    fn a_sources_entry_without_a_path_is_skipped() {
        // As the Python build reads them: one entry without a usable path is
        // a warning, not a parse error on every command. A blank path counts.
        let cfg: Config = toml::from_str(
            "[[sources]]\nname = \"no path\"\n\
             [[sources]]\npath = \"   \"\n\
             [[sources]]\npath = \"/notes\"\nchunk_size = 1200\n").unwrap();
        assert_eq!(cfg.sources.len(), 1);
        assert_eq!(cfg.sources[0].path, "/notes");
        assert_eq!(cfg.sources[0].chunk_size, Some(1200));
        // not a table array at all: none loaded
        let cfg: Config = toml::from_str("[sources]\npath = \"/notes\"\n").unwrap();
        assert!(cfg.sources.is_empty());
    }

    #[test]
    fn a_store_path_that_is_a_directory_puts_the_index_beside_it() {
        // The Python build's store is a directory — "./chroma_db" by default.
        // One SQLite file cannot be opened at that path.
        let dir = std::env::temp_dir().join(format!("loci-store-dir-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("chroma_db")).unwrap();
        let path = dir.join("config.toml");
        std::fs::write(&path, format!("[store]\npath = {:?}\n",
            dir.join("chroma_db").to_string_lossy())).unwrap();
        let cfg = Config::load_from(&path, None).unwrap();
        assert_eq!(cfg.store_path(), dir.join("chroma_db.index.db"));
        // beside: the instance is still the directory that holds them both
        assert_eq!(cfg.store_path().parent(), Some(dir.as_path()));
        // a file, or nothing yet, is the store as written
        std::fs::write(&path, "[store]\npath = \"index.db\"\n").unwrap();
        let cfg = Config::load_from(&path, None).unwrap();
        assert_eq!(cfg.store_path(), PathBuf::from("index.db"));
        // nothing there yet, under a name with no extension: the Python build
        // makes a directory there, and a file of that name blocks it
        std::fs::remove_dir_all(dir.join("chroma_db")).unwrap();
        std::fs::write(&path, format!("[store]\npath = {:?}\n",
            dir.join("chroma_db").to_string_lossy())).unwrap();
        let cfg = Config::load_from(&path, None).unwrap();
        assert_eq!(cfg.store_path(), dir.join("chroma_db.index.db"));
        assert!(!dir.join("chroma_db").exists());
        // a file is the store whatever its name
        std::fs::write(dir.join("plain"), b"").unwrap();
        std::fs::write(&path, format!("[store]\npath = {:?}\n",
            dir.join("plain").to_string_lossy())).unwrap();
        assert_eq!(Config::load_from(&path, None).unwrap().store_path(), dir.join("plain"));
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn parses_a_real_config() {
        let text = r#"
[embed]
api_key = "sk-x"
model = "text-embedding-3-small"

[bm25]
tokenizer = "cjk_bigram"

[[sources]]
path = "/notes"
chunk_size = 1200
"#;
        let cfg: Config = toml::from_str(text).unwrap();
        assert_eq!(cfg.tokenizer(), Tokenizer::CjkBigram);
        assert_eq!(cfg.sources[0].chunk_size, Some(1200));
        assert!(cfg.validate().is_empty());
    }

    #[test]
    fn unknown_tokenizer_is_reported() {
        let cfg: Config = toml::from_str("[bm25]\ntokenizer = \"nope\"\n").unwrap();
        let problems = cfg.validate();
        assert!(problems.iter().any(|p| p.contains("bm25.tokenizer")));
    }

    #[test]
    fn missing_key_and_sources_are_reported() {
        let cfg = Config::default();
        let problems = cfg.validate();
        assert!(problems.iter().any(|p| p.contains("embed.api_key")));
        assert!(problems.iter().any(|p| p.contains("sources")));
    }

    #[test]
    fn a_tilde_in_a_path_is_the_home_directory() {
        // `path = "~/notes"` is how everyone writes a path in a config
        let mut cfg: Config = toml::from_str(
            "[[sources]]\npath = \"~/notes\"\n\
             [[harness]]\nname = \"a\"\npaths = [\"~/agent\", \"/elsewhere\"]\n\
             [store]\npath = \"~/index.db\"\n[http]\nicons = \"~/icons\"\n").unwrap();
        let home = PathBuf::from(std::env::var("HOME").unwrap());
        cfg.expand_paths();
        assert_eq!(PathBuf::from(&cfg.sources[0].path), home.join("notes"));
        assert_eq!(PathBuf::from(&cfg.harness[0].paths[0]), home.join("agent"));
        assert_eq!(cfg.harness[0].paths[1], "/elsewhere");
        assert_eq!(PathBuf::from(&cfg.store.path), home.join("index.db"));
        assert_eq!(PathBuf::from(&cfg.http.icons), home.join("icons"));
        // a path with nothing to expand is left as it is
        assert_eq!(expand_tilde("notes/v2"), PathBuf::from("notes/v2"));
        assert_eq!(expand_tilde("/root/~x"), PathBuf::from("/root/~x"));
    }

    #[test]
    fn loci_home_anchors_the_instance() {
        use std::sync::atomic::{AtomicU64, Ordering};
        static SEQ: AtomicU64 = AtomicU64::new(0);
        let home = std::env::temp_dir().join(format!(
            "loci-home-{}-{}", std::process::id(), SEQ.fetch_add(1, Ordering::Relaxed)));
        let _ = std::fs::remove_dir_all(&home);
        std::fs::create_dir_all(&home).unwrap();
        std::fs::write(home.join("config.toml"), concat!(
            "[[sources]]\npath = \"notes\"\n",
            "[[harness]]\nname = \"a\"\npaths = [\"agents\", \"/elsewhere\"]\n",
            "[store]\npath = \"index.db\"\n",
        )).unwrap();

        // the default path means "the instance's config"
        let cfg = Config::load_from(Path::new("config.toml"), Some(&home)).unwrap();
        assert_eq!(cfg.store_path(), home.join("index.db"));
        assert_eq!(PathBuf::from(&cfg.sources[0].path), home.join("notes"));
        assert_eq!(PathBuf::from(&cfg.harness[0].paths[0]), home.join("agents"));
        assert_eq!(cfg.harness[0].paths[1], "/elsewhere", "an absolute path stays");

        // an explicit path elsewhere is that file, anchored all the same
        let elsewhere = home.join("other.toml");
        std::fs::copy(home.join("config.toml"), &elsewhere).unwrap();
        let cfg = Config::load_from(&elsewhere, Some(&home)).unwrap();
        assert_eq!(cfg.store_path(), home.join("index.db"));

        // no LOCI_HOME: relative paths are left to the directory the command runs in
        let cfg = Config::load_from(&elsewhere, None).unwrap();
        assert_eq!(cfg.store_path(), PathBuf::from("index.db"));
        assert_eq!(cfg.sources[0].path, "notes");
        let _ = std::fs::remove_dir_all(&home);
    }
}
