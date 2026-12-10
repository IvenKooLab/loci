//! MCP server over stdio: newline-delimited JSON-RPC 2.0.
//!
//! Implements what a host actually calls — `initialize`, `ping`, `tools/list`,
//! `tools/call`, `resources/list`, `resources/read`, `prompts/list`,
//! `prompts/get` — with no SDK dependency, so the binary stays a single file a
//! desktop app can ship.
//!
//! This is the primary interface, not a wrapper around the web UI: an instance
//! mounted in Claude Desktop or Cursor is the normal way loci is used, and the
//! console is an adjunct for the same index.

use std::io::{BufRead, Write};

use anyhow::Result;
use serde_json::{json, Value};

use crate::config::Config;
use crate::embed::{EmbedConfig, Embedder, HttpEmbedder};
use crate::retriever::{Filters, RetrievalConfig, Retriever};
use crate::store::Store;

pub const PROTOCOL_VERSION: &str = "2024-11-05";

pub struct McpServer {
    cfg: Config,
    store: Store,
    embedder: Box<dyn Embedder>,
}

impl McpServer {
    pub fn new(cfg: Config, store: Store, embedder: Box<dyn Embedder>) -> Self {
        Self { cfg, store, embedder }
    }

    /// Serve until stdin closes. Each line is one JSON-RPC message.
    pub fn serve(&mut self, mut input: impl BufRead, mut out: impl Write) -> Result<()> {
        // Bytes, not lines(): on a byte that is not UTF-8 lines() yields Err,
        // and the loop then stopped — the process exited 0 having said
        // nothing, and every request after that byte went unanswered. One
        // bad line is a parse error like any other; it is answered and
        // serving continues. Undecodable bytes become U+FFFD.
        let mut buf = Vec::new();
        loop {
            buf.clear();
            if input.read_until(b'\n', &mut buf)? == 0 {
                break;                                  // end of input
            }
            let line = String::from_utf8_lossy(&buf);
            if line.trim().is_empty() {
                continue;
            }
            let response = self.handle_line(&line);
            if let Some(resp) = response {
                writeln!(out, "{resp}")?;
                out.flush()?;
            }
        }
        Ok(())
    }

    /// One request in, zero or one response out (notifications get none).
    pub fn handle_line(&mut self, line: &str) -> Option<Value> {
        let req: Value = match serde_json::from_str(line) {
            Ok(v) => v,
            Err(e) => {
                return Some(json!({
                    "jsonrpc": "2.0", "id": Value::Null,
                    "error": {"code": -32700, "message": format!("parse error: {e}")}
                }))
            }
        };
        // Valid JSON, but not a request object (an array, a number, null):
        // there is no `id` to find on it, so the line read as a notification
        // and a strict client waited forever for an answer that never came.
        if !req.is_object() {
            return Some(json!({
                "jsonrpc": "2.0", "id": Value::Null,
                "error": {"code": -32600, "message": "invalid request: expected a JSON object"}
            }));
        }
        // A notification carries no id. It is never answered — and never
        // acted on: a `tools/call` without an id is not a call, but it used
        // to run and only have its response dropped, so a line nobody was
        // waiting for ingested the sources. (`initialized` arrives here too.)
        let id = req.get("id").cloned()?;
        let method = req.get("method").and_then(|m| m.as_str()).unwrap_or("");
        let params = req.get("params").cloned().unwrap_or(json!({}));

        let result = match method {
            "initialize" => Ok(json!({
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {
                    "tools": {},
                    "resources": {},
                    "prompts": {}
                },
                "serverInfo": {"name": "loci", "version": env!("CARGO_PKG_VERSION")}
            })),
            "ping" => Ok(json!({})),
            "tools/list" => Ok(json!({"tools": tool_definitions()})),
            "tools/call" => self.call_tool(&params),
            "resources/list" => Ok(json!({"resources": self.resources_list()})),
            "resources/read" => self.read_resource(&params),
            "prompts/list" => Ok(json!({"prompts": prompt_definitions()})),
            "prompts/get" => self.get_prompt(&params),
            other => Err((-32601, format!("method not found: {other}"))),
        };

        // an explicit `"id": null` is a request too, answered with that id
        Some(match result {
            Ok(value) => json!({"jsonrpc": "2.0", "id": id, "result": value}),
            Err((code, message)) => json!({
                "jsonrpc": "2.0", "id": id,
                "error": {"code": code, "message": message}
            }),
        })
    }

    fn retriever(&mut self) -> Retriever<'_> {
        let rcfg = RetrievalConfig {
            top_k: self.cfg.retrieval.top_k,
            hybrid: self.cfg.retrieval.hybrid,
            lexical_only: false,
            rrf_k: self.cfg.retrieval.rrf_k,
            tokenizer: self.cfg.tokenizer(),
            fetch_factor: 4,
        };
        Retriever::new(&self.store, self.embedder.as_ref(), rcfg)
    }

    /// The Python build's answer to an index-backed tool while the config is
    /// not ready: the server stays up, and the caller is told what to do.
    /// Without it `brain_ingest` said "ingest done: 0 added" and
    /// `brain_search` "(no results)" — which read as an empty corpus.
    fn setup_guidance(&self) -> Option<String> {
        let missing = self.cfg.missing_for_index();
        if missing.is_empty() {
            return None;
        }
        Some(format!(
            "loci is running but not configured yet, so index-backed tools are unavailable \
             in this environment. Setup (locally, where the index lives): copy \
             config.example.toml to config.toml, fill in llm/embed API keys and at least \
             one [[sources]] directory, then run `loci ingest`. After that all tools work.\n\
             \nWhat is missing:\n  {}",
            missing.join("\n  ")
        ))
    }

    fn call_tool(&mut self, params: &Value) -> Result<Value, (i64, String)> {
        let name = params.get("name").and_then(|v| v.as_str()).unwrap_or("");
        // an index-backed tool on an instance that is not configured
        if let Some(guidance) = match name {
            "brain_search" | "brain_ingest" => self.setup_guidance(),
            _ => None,
        } {
            return Ok(json!({"content": [{"type": "text", "text": guidance}]}));
        }
        let args = params.get("arguments").cloned().unwrap_or(json!({}));
        let text = match name {
            "brain_search" => {
                let query = args.get("query").and_then(|v| v.as_str()).unwrap_or("");
                if query.trim().is_empty() {
                    return Err((-32602, "query is required".into()));
                }
                let k = args.get("k").and_then(|v| v.as_u64()).map(|v| v as usize);
                let filters = Filters {
                    tag: args.get("tag").and_then(|v| v.as_str()).map(str::to_string),
                    path_contains: args.get("in").and_then(|v| v.as_str()).map(str::to_string),
                    since: None,
                };
                let hits = self
                    .retriever()
                    .search(query, &filters, k)
                    .map_err(|e| (-32603, format!("{e:#}")))?;
                if hits.is_empty() {
                    "(no results)".to_string()
                } else {
                    hits.iter()
                        .enumerate()
                        .map(|(i, h)| {
                            let where_ = if h.section.is_empty() {
                                h.source.clone()
                            } else {
                                format!("{} > {}", h.source, h.section)
                            };
                            let body: String = h.text.chars().take(500).collect();
                            format!("[{}] {}\n{}", i + 1, where_, body)
                        })
                        .collect::<Vec<_>>()
                        .join("\n\n")
                }
            }
            "brain_stats" => self.stats_text(),
            "brain_harness" => self.harness_text(),
            "brain_ingest" => {
                let embedder = self.embedder.as_ref();
                let report = crate::indexer::ingest(&self.cfg, &mut self.store, embedder, false)
                    .map_err(|e| (-32603, format!("{e:#}")))?;
                format!(
                    "ingest done: {} added / {} updated / {} skipped — {} chunks",
                    report.added,
                    report.updated,
                    report.skipped,
                    self.store.count().unwrap_or(0)
                )
            }
            other => return Err((-32602, format!("unknown tool: {other}"))),
        };
        Ok(json!({"content": [{"type": "text", "text": text}]}))
    }

    /// Which AI tools are installed here and what their memory dirs hold.
    fn harness_text(&self) -> String {
        let list = crate::harness::load(&self.cfg);
        if list.is_empty() {
            return "(no harness found — none of the known tools are installed, and no\
                     [[harness]] entries are configured)"
                .to_string();
        }
        let rows = crate::harness::stats(&self.cfg, &self.store, &list);
        let mut lines = vec![format!(
            "{:<22} {:<9} {:>5} {:>6}  {:<16} summary",
            "harness", "type", "files", "chunks", "last update"
        )];
        for r in &rows {
            let missing = if r.missing_roots > 0 {
                format!(" ({} root(s) missing)", r.missing_roots)
            } else {
                String::new()
            };
            lines.push(format!(
                "{:<22} {:<9} {:>5} {:>6}  {:<16} {}{}",
                r.display, r.kind, r.files, r.chunks,
                if r.last_updated.is_empty() { "—" } else { &r.last_updated },
                r.summary.status, missing
            ));
        }
        lines.join("\n")
    }

    fn stats_text(&self) -> String {
        let per = self.store.per_source().unwrap_or_default();
        let mut lines = vec![
            format!("store      : {}  ({} chunks)", self.store.path().display(),
                    self.store.count().unwrap_or(0)),
            format!("models     : {} (embed)", self.cfg.embed.model),
            format!("retrieval  : hybrid {} (rrf_k={}), top_k={}, tokenizer={}",
                    self.cfg.retrieval.hybrid, self.cfg.retrieval.rrf_k,
                    self.cfg.retrieval.top_k, self.cfg.bm25.tokenizer),
            "sources    :".to_string(),
        ];
        let mut rows: Vec<_> = per.into_iter().collect();
        rows.sort_by(|a, b| a.0.cmp(&b.0));
        if rows.is_empty() {
            lines.push("  (index is empty — run brain_ingest or `loci ingest`)".into());
        }
        for (path, n) in rows {
            lines.push(format!("  {path}  {n} chunks"));
        }
        lines.join("\n")
    }

    fn resources_list(&self) -> Vec<Value> {
        let mut out = vec![json!({
            "uri": "brain://stats",
            "name": "index-stats",
            "description": "What is in the index: chunks per source, models, settings.",
            "mimeType": "text/plain"
        })];
        if let Ok(per) = self.store.per_source() {
            let mut rows: Vec<_> = per.into_iter().collect();
            rows.sort_by(|a, b| a.0.cmp(&b.0));
            for (path, n) in rows {
                let name = std::path::Path::new(&path)
                    .file_name()
                    .map(|s| s.to_string_lossy().to_string())
                    .unwrap_or_else(|| path.clone());
                out.push(json!({
                    "uri": format!("brain://note/{}", urlencode(&path)),
                    "name": name,
                    "description": format!("{n} chunks"),
                    "mimeType": "text/markdown"
                }));
            }
        }
        out
    }

    fn read_resource(&self, params: &Value) -> Result<Value, (i64, String)> {
        let uri = params.get("uri").and_then(|v| v.as_str()).unwrap_or("");
        if uri == "brain://stats" {
            return Ok(json!({"contents": [{
                "uri": uri, "mimeType": "text/plain", "text": self.stats_text()
            }]}));
        }
        if let Some(rest) = uri.strip_prefix("brain://note/") {
            // the path decides what is read. It used to be decoded and dropped,
            // and every note's resource answered with the whole corpus joined
            // together — a note that was not indexed included.
            let path = urldecode(rest);
            let texts = self
                .store
                .texts_of(&path)
                .map_err(|e| (-32603, format!("{e:#}")))?;
            if texts.is_empty() {
                return Err((-32002, format!("resource not found: {uri}")));
            }
            return Ok(json!({"contents": [{
                "uri": uri, "mimeType": "text/markdown", "text": texts.join("\n\n")
            }]}));
        }
        Err((-32602, format!("unknown resource: {uri}")))
    }

    fn get_prompt(&self, params: &Value) -> Result<Value, (i64, String)> {
        let name = params.get("name").and_then(|v| v.as_str()).unwrap_or("");
        let args = params.get("arguments").cloned().unwrap_or(json!({}));
        let topic = args.get("topic").and_then(|v| v.as_str()).unwrap_or("");
        if !matches!(name, "brain-briefing" | "contradiction-check") {
            return Err((-32602, format!("unknown prompt: {name}")));
        }
        // prompts/list declares `topic` required; a get without it used to
        // render the prompt about "this topic" without saying so
        if topic.trim().is_empty() {
            return Err((-32602, "missing required argument(s): topic".into()));
        }
        let template = match name {
            "brain-briefing" => format!(
                "Search my knowledge base thoroughly for everything about {topic}. \
                 Then give me a structured briefing: (1) what I already know, \
                 (2) key decisions and their rationale, (3) open questions my notes \
                 don't answer. Cite sources for every point."
            ),
            "contradiction-check" => format!(
                "Collect everything my knowledge base says about {topic} and look for: \
                 direct contradictions between notes, claims that look outdated, and \
                 important aspects with no coverage at all. Report each finding with \
                 its sources."
            ),
            _ => unreachable!("checked above"),
        };
        Ok(json!({
            "description": name,
            "messages": [{"role": "user", "content": {"type": "text", "text": template}}]
        }))
    }
}

fn urlencode(s: &str) -> String {
    s.bytes()
        .map(|b| match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                (b as char).to_string()
            }
            other => format!("%{other:02X}"),
        })
        .collect()
}

/// Percent-decode a resource URI's path. A `%` that escapes nothing — `%zz`,
/// a `%` at the end, or one in front of a multi-byte character — stays as
/// written, and the note it names is simply not found.
fn urldecode(s: &str) -> String {
    let bytes = s.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            // the two bytes after '%', read as bytes: `&s[i + 1..i + 3]` cut
            // a multi-byte character in the middle when they start one, and
            // the panic ended the session
            let hex = std::str::from_utf8(&bytes[i + 1..i + 3]).unwrap_or("");
            if let Ok(v) = u8::from_str_radix(hex, 16) {
                out.push(v);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).to_string()
}

/// Tool metadata. Descriptions tell a model *when* to reach for each tool, not
/// just what it does — that is what makes an MCP server usable in practice.
pub fn tool_definitions() -> Vec<Value> {
    vec![
        json!({
            "name": "brain_search",
            "description": "Search the personal knowledge base with hybrid retrieval \
                (vector similarity fused with BM25 keyword matching). Returns up to k \
                ranked excerpts, each with file path, heading breadcrumb and score; no \
                LLM call. Use it when you need source material to quote, verify a claim, \
                or see what exists on a topic.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "what to look for, in any language"},
                    "k": {"type": "integer", "description": "number of hits, 1-20 (default 5)"},
                    "tag": {"type": "string", "description": "only results whose frontmatter tags contain this"},
                    "in": {"type": "string", "description": "only results whose path contains this"}
                },
                "required": ["query"]
            }
        }),
        json!({
            "name": "brain_stats",
            "description": "Report what the index currently contains: store path, chunk \
                count, chunks per source, embedding model and retrieval settings. Reads \
                local metadata only — no LLM or embedding calls. Call it before searching \
                to see what is indexed, or when answers seem to be missing a file.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
        json!({
            "name": "brain_harness",
            "description": "Report the memory directories of the AI coding tools installed \
                on this machine: how many files each holds, how many are indexed, when \
                they last changed, and whether its digest is stale. Detects the tools \
                itself (install home / app bundle / env var) instead of trusting config. \
                Use it when you want to know what another agent already knows, or why a \
                tool's notes are not showing up in search.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
        json!({
            "name": "brain_ingest",
            "description": "Re-scan the configured source directories and index new or \
                changed files. Incremental: unchanged files cost nothing. Use it after \
                editing notes so the assistant sees them.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
    ]
}

pub fn prompt_definitions() -> Vec<Value> {
    vec![
        json!({
            "name": "brain-briefing",
            "description": "A structured briefing on a topic from your own notes.",
            "arguments": [{"name": "topic", "description": "what to brief on", "required": true}]
        }),
        json!({
            "name": "contradiction-check",
            "description": "Find contradictions and stale claims across your notes.",
            "arguments": [{"name": "topic", "description": "topic to audit", "required": true}]
        }),
    ]
}

/// Build a server from a config path, using the real HTTP embedder.
pub fn from_config(cfg: Config) -> Result<McpServer> {
    let store = Store::open(cfg.store_path())?;
    let embed = HttpEmbedder::new(EmbedConfig {
        base_url: cfg.embed.base_url.clone(),
        api_key: cfg.embed.api_key.clone(),
        model: cfg.embed.model.clone(),
        batch: 16,
    })?;
    Ok(McpServer::new(cfg, store, Box::new(embed)))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::embed::HashEmbedder;

    fn server() -> McpServer {
        use std::sync::atomic::{AtomicU64, Ordering};
        static SEQ: AtomicU64 = AtomicU64::new(0);
        let dir = std::env::temp_dir().join(format!(
            "loci-mcp-{}-{}",
            std::process::id(),
            SEQ.fetch_add(1, Ordering::Relaxed)
        ));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let mut cfg = Config::default();
        cfg.embed.api_key = "test".into();
        cfg.sources.push(crate::config::SourceConfig {
            path: dir.to_string_lossy().to_string(),
            chunk_size: None,
            chunk_overlap: None,
        });
        let store = Store::open(dir.join("index.db")).unwrap();
        McpServer::new(cfg, store, Box::new(HashEmbedder::default()))
    }

    fn call(s: &mut McpServer, req: Value) -> Value {
        s.handle_line(&req.to_string()).expect("response expected")
    }

    #[test]
    fn initialize_announces_tools_and_prompts() {
        let mut s = server();
        let r = call(&mut s, json!({"jsonrpc": "2.0", "id": 1, "method": "initialize"}));
        assert_eq!(r["result"]["protocolVersion"], PROTOCOL_VERSION);
        assert_eq!(r["result"]["serverInfo"]["name"], "loci");
        assert!(r["result"]["capabilities"]["tools"].is_object());
    }

    #[test]
    fn notifications_get_no_response() {
        let mut s = server();
        assert!(s
            .handle_line(&json!({"jsonrpc": "2.0", "method": "notifications/initialized"}).to_string())
            .is_none());
    }

    #[test]
    fn tools_list_matches_the_python_surface() {
        let mut s = server();
        let r = call(&mut s, json!({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}));
        let names: Vec<String> = r["result"]["tools"]
            .as_array()
            .unwrap()
            .iter()
            .map(|t| t["name"].as_str().unwrap().to_string())
            .collect();
        assert!(names.contains(&"brain_search".to_string()));
        assert!(names.contains(&"brain_stats".to_string()));
        assert!(names.contains(&"brain_ingest".to_string()));
    }

    #[test]
    fn brain_stats_works_on_an_empty_index() {
        let mut s = server();
        let r = call(&mut s, json!({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "brain_stats", "arguments": {}}
        }));
        let text = r["result"]["content"][0]["text"].as_str().unwrap();
        assert!(text.contains("chunks"));
        assert!(text.contains("index is empty"));
    }

    #[test]
    fn brain_search_requires_a_query() {
        let mut s = server();
        let r = call(&mut s, json!({
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "brain_search", "arguments": {}}
        }));
        assert!(r["error"]["message"].as_str().unwrap().contains("query"));
    }

    #[test]
    fn unknown_tool_is_an_error_not_a_crash() {
        let mut s = server();
        let r = call(&mut s, json!({
            "jsonrpc": "2.0", "id": 5, "method": "tools/call",
            "params": {"name": "brain_nope", "arguments": {}}
        }));
        assert!(r["error"]["message"].as_str().unwrap().contains("unknown tool"));
    }

    #[test]
    fn unknown_method_gets_method_not_found() {
        let mut s = server();
        let r = call(&mut s, json!({"jsonrpc": "2.0", "id": 6, "method": "wat/now"}));
        assert_eq!(r["error"]["code"], -32601);
    }

    #[test]
    fn malformed_json_is_a_parse_error() {
        let mut s = server();
        let r = s.handle_line("{not json").unwrap();
        assert_eq!(r["error"]["code"], -32700);
    }

    #[test]
    fn resources_include_stats_always() {
        let mut s = server();
        let r = call(&mut s, json!({"jsonrpc": "2.0", "id": 7, "method": "resources/list"}));
        let uris: Vec<&str> = r["result"]["resources"]
            .as_array()
            .unwrap()
            .iter()
            .map(|x| x["uri"].as_str().unwrap())
            .collect();
        assert!(uris.contains(&"brain://stats"));
    }

    #[test]
    fn reading_stats_resource_returns_text() {
        let mut s = server();
        let r = call(&mut s, json!({
            "jsonrpc": "2.0", "id": 8, "method": "resources/read",
            "params": {"uri": "brain://stats"}
        }));
        assert!(r["result"]["contents"][0]["text"].as_str().unwrap().contains("chunks"));
    }

    #[test]
    fn prompts_are_listed_and_render() {
        let mut s = server();
        let r = call(&mut s, json!({"jsonrpc": "2.0", "id": 9, "method": "prompts/list"}));
        assert!(!r["result"]["prompts"].as_array().unwrap().is_empty());

        let r = call(&mut s, json!({
            "jsonrpc": "2.0", "id": 10, "method": "prompts/get",
            "params": {"name": "brain-briefing", "arguments": {"topic": "battery"}}
        }));
        let text = r["result"]["messages"][0]["content"]["text"].as_str().unwrap();
        assert!(text.contains("battery"));
    }

    #[test]
    fn ingest_then_search_finds_the_note() {
        let mut s = server();
        // seed a note in the configured source directory
        let root = std::path::PathBuf::from(&s.cfg.sources[0].path);
        std::fs::write(root.join("a.md"), "# Note\n\nthe humidity sensor was SHT45")
            .unwrap();

        let r = call(&mut s, json!({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "brain_ingest", "arguments": {}}
        }));
        let text = r["result"]["content"][0]["text"].as_str().unwrap();
        assert!(text.contains("ingest done"), "{text}");

        let r = call(&mut s, json!({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "brain_search", "arguments": {"query": "humidity sensor"}}
        }));
        let text = r["result"]["content"][0]["text"].as_str().unwrap();
        assert!(text.contains("a.md"), "{text}");
        assert!(text.contains("SHT45"), "{text}");
    }

    #[test]
    fn search_on_empty_index_reports_no_results() {
        let mut s = server();
        let r = call(&mut s, json!({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "brain_search", "arguments": {"query": "anything"}}
        }));
        assert_eq!(r["result"]["content"][0]["text"], "(no results)");
    }

    #[test]
    fn url_roundtrip_handles_spaces_and_slashes() {
        let original = "/Users/me/My Notes/decisions.md";
        assert_eq!(urldecode(&urlencode(original)), original);
        assert!(!urlencode(original).contains(' '));
    }

    #[test]
    fn decoding_leaves_a_percent_that_escapes_nothing_as_written() {
        assert_eq!(urldecode("%€"), "%€");
        assert_eq!(urldecode("%💰x"), "%💰x");
        assert_eq!(urldecode("100%"), "100%");
        assert_eq!(urldecode("%4"), "%4");
        assert_eq!(urldecode("%zz"), "%zz");
        assert_eq!(urldecode("a%2Fb%2fc"), "a/b/c");
        assert_eq!(urldecode("%e7%ac%94%e8%ae%b0.md"), "笔记.md");
    }

    #[test]
    fn a_percent_in_front_of_a_multibyte_character_does_not_end_the_session() {
        // The two bytes after '%' were taken as `&s[i + 1..i + 3]`. Where
        // they start a multi-byte character that cut is not on a char
        // boundary, and the panic went through `serve` and out of the
        // process: one `resources/read` for a note called "100%确定.md" and
        // the session was over — every tool gone until the client restarted
        // the server. A URI that names no note is "resource not found".
        let mut s = server();
        let mut input = String::new();
        for (id, uri) in ["brain://note/%€", "brain://note/a%€b", "brain://note/100%确定.md"]
            .iter()
            .enumerate()
        {
            input.push_str(&format!(
                "{}\n",
                json!({"jsonrpc": "2.0", "id": id, "method": "resources/read",
                       "params": {"uri": uri}})
            ));
        }
        input.push_str(&format!(
            "{}\n",
            json!({"jsonrpc": "2.0", "id": 9, "method": "ping"})
        ));
        let mut out = Vec::new();
        s.serve(std::io::Cursor::new(input), &mut out).unwrap();
        let text = String::from_utf8(out).unwrap();
        let lines: Vec<Value> = text
            .lines()
            .map(|l| serde_json::from_str(l).unwrap())
            .collect();
        assert_eq!(lines.len(), 4, "{text}");
        for answered in &lines[..3] {
            assert_eq!(answered["error"]["code"], -32002, "{answered}");
        }
        assert_eq!(lines[3]["id"], 9, "{text}");
        assert!(lines[3]["result"].is_object(), "{text}");
    }

    #[test]
    fn serve_loop_answers_each_line() {
        let mut s = server();
        let input = format!(
            "{}\n{}\n",
            json!({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            json!({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        );
        let mut out = Vec::new();
        s.serve(std::io::Cursor::new(input), &mut out).unwrap();
        let text = String::from_utf8(out).unwrap();
        assert_eq!(text.lines().count(), 2);
        assert!(text.contains("\"id\":1"));
        assert!(text.contains("brain_search"));
    }

    #[test]
    fn a_note_resource_holds_that_note_only() {
        let mut s = server();
        let root = std::path::PathBuf::from(&s.cfg.sources[0].path);
        std::fs::write(root.join("alpha.md"), "# Alpha\n\nalpha body token").unwrap();
        std::fs::write(root.join("beta.md"), "# Beta\n\nbeta body token").unwrap();
        call(&mut s, json!({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "brain_ingest", "arguments": {}}
        }));

        let list = call(&mut s, json!({"jsonrpc": "2.0", "id": 2, "method": "resources/list"}));
        let uri_of = |name: &str| {
            list["result"]["resources"].as_array().unwrap().iter()
                .find(|r| r["name"] == name)
                .map(|r| r["uri"].as_str().unwrap().to_string())
                .unwrap_or_else(|| panic!("{name} is listed"))
        };

        let alpha = call(&mut s, json!({
            "jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": uri_of("alpha.md")}
        }));
        let text = alpha["result"]["contents"][0]["text"].as_str().unwrap();
        assert!(text.contains("alpha body") && !text.contains("beta body"), "{text}");

        // a note that is not indexed is an error — not every note there is
        let gone = call(&mut s, json!({
            "jsonrpc": "2.0", "id": 4, "method": "resources/read",
            "params": {"uri": "brain://note/%2Fnowhere%2Fnope.md"}
        }));
        assert_eq!(gone["error"]["code"], -32002);
    }

    #[test]
    fn valid_json_that_is_not_an_object_is_answered() {
        // There is no `id` to find on an array or a number, so the line read
        // as a notification and a strict client waited forever.
        let mut s = server();
        for line in ["[1,2,3]", "42", "null", "\"hello\"", "true"] {
            let r = s.handle_line(line).expect("an invalid request is still answered");
            assert_eq!(r["error"]["code"], -32600, "{line}");
        }
    }

    #[test]
    fn a_request_with_an_id_is_always_answered() {
        // `initialized` was dropped as a notification whether or not it
        // carried an id; a host that sends it as a request waits for nothing.
        let mut s = server();
        for method in ["initialized", "notifications/initialized"] {
            let line = json!({"jsonrpc": "2.0", "id": 7, "method": method}).to_string();
            let r = s.handle_line(&line).expect("a request with an id is owed a response");
            assert_eq!(r["id"], 7, "{method}");
        }
        // as a notification it is still silent
        assert!(s
            .handle_line(r#"{"jsonrpc":"2.0","method":"notifications/initialized"}"#)
            .is_none());
    }

    #[test]
    fn a_notification_never_runs_a_tool() {
        // A `tools/call` without an id was executed and only its response was
        // dropped: a line nobody is waiting for ingested the sources. The
        // Python build ignores notifications entirely.
        let mut s = server();
        let root = std::path::PathBuf::from(&s.cfg.sources[0].path);
        std::fs::write(root.join("a.md"), "# Note\n\nquietly indexed").unwrap();
        let line = json!({
            "jsonrpc": "2.0", "method": "tools/call",
            "params": {"name": "brain_ingest", "arguments": {}}
        })
        .to_string();
        assert!(s.handle_line(&line).is_none());

        let r = call(&mut s, json!({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "brain_stats", "arguments": {}}
        }));
        let text = r["result"]["content"][0]["text"].as_str().unwrap();
        assert!(text.contains("index is empty"), "{text}");
    }

    #[test]
    fn a_line_that_is_not_utf8_is_a_parse_error_not_the_end_of_the_session() {
        // One bad byte made the read loop stop: the process exited 0 having
        // said nothing, and the ping after it was never answered.
        let mut s = server();
        let mut input: Vec<u8> = b"\xff\xfe garbage \xc3\x28\n".to_vec();
        input.extend_from_slice(
            format!("{}\n", json!({"jsonrpc": "2.0", "id": 1, "method": "ping"})).as_bytes(),
        );
        let mut out = Vec::new();
        s.serve(std::io::Cursor::new(input), &mut out).unwrap();
        let text = String::from_utf8(out).unwrap();
        let lines: Vec<&str> = text.lines().collect();
        assert_eq!(lines.len(), 2, "{text}");
        assert!(lines[0].contains("-32700"), "{text}");
        assert!(lines[1].contains("\"id\":1") && lines[1].contains("result"), "{text}");
    }

    #[test]
    fn prompts_get_requires_its_topic() {
        // prompts/list declares `topic` required, but a get without it
        // silently rendered the prompt about "this topic".
        let mut s = server();
        for arguments in [json!({}), json!({"topic": "  "})] {
            let r = call(&mut s, json!({
                "jsonrpc": "2.0", "id": 1, "method": "prompts/get",
                "params": {"name": "brain-briefing", "arguments": arguments}
            }));
            assert_eq!(r["error"]["code"], -32602, "{arguments}");
            assert!(r["error"]["message"].as_str().unwrap().contains("topic"));
        }
    }

    #[test]
    fn an_instance_that_is_not_configured_says_so() {
        // "loci is running but not configured yet…" is the Python build's
        // answer to every index-backed tool while the config is not ready: it
        // keeps the server alive and tells the caller what to do. This server
        // answered `brain_ingest` with "ingest done: 0 added / 0 updated" and
        // `brain_search` with "(no results)". A model reading that concludes
        // there is nothing to index — not that nobody has configured the
        // instance — and has no idea where to start.
        let unconfigured = |cfg: Config| {
            use std::sync::atomic::{AtomicU64, Ordering};
            static SEQ: AtomicU64 = AtomicU64::new(0);
            let dir = std::env::temp_dir().join(format!(
                "loci-mcp-unconfigured-{}-{}",
                std::process::id(),
                SEQ.fetch_add(1, Ordering::Relaxed)
            ));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(&dir).unwrap();
            let store = Store::open(dir.join("index.db")).unwrap();
            McpServer::new(cfg, store, Box::new(HashEmbedder::default()))
        };
        // nothing at all; then a key with no source
        let with_key = {
            let mut cfg = Config::default();
            cfg.embed.api_key = "k".into();
            cfg
        };
        for cfg in [Config::default(), with_key] {
            let mut s = unconfigured(cfg);
            for (name, arguments) in
                [("brain_ingest", json!({})), ("brain_search", json!({"query": "humidity"}))]
            {
                let r = call(&mut s, json!({
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": name, "arguments": arguments}
                }));
                let text = r["result"]["content"][0]["text"].as_str().unwrap_or("");
                assert!(text.contains("not configured yet"), "{name}: {r}");
                assert!(text.contains("config.example.toml"), "{name}: {r}");
                assert!(!text.contains("ingest done") && !text.contains("(no results)"),
                        "{name}: {r}");
            }
            // the tools that need no index still answer
            let r = call(&mut s, json!({
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "brain_stats", "arguments": {}}
            }));
            assert!(r["result"]["content"][0]["text"].as_str().unwrap().contains("chunks"),
                    "{r}");
        }
    }
}
