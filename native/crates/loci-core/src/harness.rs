//! Harness memory hub: find the memory directories of AI coding tools.
//!
//! A harness shows up when its *probe* hits (an install home, an app bundle, an
//! env var); its memory roots are then scanned for real markdown. Nothing is
//! invented on disk, and a tool that is not installed is simply absent from the
//! list rather than showing up empty.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};

use serde::Serialize;

use crate::config::HarnessEntry;
use crate::loader::{file_hash, load_one};

#[derive(Debug, Clone, Serialize)]
pub struct Harness {
    pub name: String,
    pub display: String,
    #[serde(rename = "type")]
    pub kind: String,
    pub icon: String,
    pub roots: Vec<String>,
    /// True when this came from config rather than the built-in registry.
    pub configured: bool,
}

/// Scan preset per harness kind. `generic` is recursive, `codex` is defined as
/// top level only, `zcode` looks in its projects layout first. The patterns
/// match by NAME only, as the Python build's do: markdown-ness is decided by
/// a folded suffix check afterwards, so `NOTE.MD` — a good note on a
/// case-insensitive volume — is not skipped by a pattern that spells `.md`.
fn type_globs(kind: &str) -> &'static [&'static str] {
    match kind {
        "zcode" => &["projects/*/memory/*"],
        "codex" => &["*"],
        _ => &["**/*"],
    }
}

/// What counts as a note under a harness root — the Python build's rule
/// (`harness._markdown_under`): a `.md` suffix however it is cased, and
/// neither a macOS `._` AppleDouble sidecar nor an Office `~$` lock file.
fn is_note(path: &Path) -> bool {
    let name = path.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
    if name.starts_with("._") || name.starts_with("~$") {
        return false;
    }
    path.is_file()
        && path.extension().and_then(|e| e.to_str()).map(|e| e.eq_ignore_ascii_case("md"))
            == Some(true)
}

/// Kinds that fall back to a recursive scan when their own pattern matches
/// nothing. `zcode` is the reason: memories usually live under
/// `projects/*/memory/`, but an installation that never created that layout
/// still has notes somewhere under its root, and dropping them silently is
/// worse than being generous. `codex` is deliberately absent — its flatness is
/// the contract.
fn has_recursive_fallback(kind: &str) -> bool {
    kind == "zcode"
}

fn is_glob(text: &str) -> bool {
    text.chars().any(|c| matches!(c, '*' | '?' | '['))
}

/// Expand `~` and a leading `$VAR`; `None` when the variable is unset.
fn expand(spec: &str) -> Option<String> {
    let spec = spec.trim();
    if let Some(rest) = spec.strip_prefix('$') {
        let (var, tail) = match rest.split_once('/') {
            Some((v, t)) => (v, t),
            None => (rest, ""),
        };
        let value = std::env::var(var).ok()?;
        if value.trim().is_empty() {
            return None;
        }
        let mut s = value;
        if !tail.is_empty() {
            s.push('/');
            s.push_str(tail);
        }
        return Some(expand_tilde(&s));
    }
    Some(expand_tilde(spec))
}

fn expand_tilde(spec: &str) -> String {
    if let Some(rest) = spec.strip_prefix("~/") {
        if let Ok(home) = std::env::var("HOME") {
            return format!("{home}/{rest}");
        }
    }
    spec.to_string()
}

/// The non-wildcard part of a root, for "is this chunk under that harness?".
/// For `~/.claude/**/*.md` that is `~/.claude`.
pub fn root_prefix(root: &str) -> String {
    if !is_glob(root) {
        return root.to_string();
    }
    let cut = root
        .char_indices()
        .find(|(_, c)| matches!(c, '*' | '?' | '['))
        .map(|(i, _)| i)
        .unwrap_or(root.len());
    let head = &root[..cut];
    match head.rfind('/') {
        Some(i) if i > 0 => head[..i].to_string(),
        _ => head.to_string(),
    }
}

struct Spec {
    name: &'static str,
    display: &'static str,
    kind: &'static str,
    emoji: &'static str,
    icons: &'static [&'static str],
    probe: &'static [&'static str],
    memory: &'static [&'static str],
}

/// Built-in registry: what we know about each tool before this machine is
/// inspected. A `[[harness]]` entry overrides or adds to it by name.
const KNOWN: &[Spec] = &[
    Spec {
        name: "zcode",
        display: "ZCode",
        kind: "zcode",
        emoji: "⚡",
        icons: &["zcode-logo.png", "zcode.png"],
        probe: &["~/.zcode"],
        memory: &["~/.zcode/cli/memories"],
    },
    Spec {
        name: "codex",
        display: "Codex",
        kind: "codex",
        emoji: "🐙",
        icons: &["codex-openai.png", "codex.png"],
        probe: &["~/.codex"],
        memory: &["~/.codex/memories"],
    },
    Spec {
        name: "dsh",
        display: "DeepSeek Harness",
        kind: "generic",
        emoji: "🐳",
        icons: &["deepseek.svg", "deepseek.png", "dsh.png"],
        probe: &[
            "$DSH_HOME",
            "/Applications/DeepSeek Harness.app",
            "~/Applications/DeepSeek Harness.app",
        ],
        memory: &["$DSH_HOME"],
    },
    Spec {
        name: "claude",
        display: "Claude Code",
        kind: "codex",
        emoji: "🧠",
        icons: &["claude-code.svg", "claude.png"],
        probe: &["~/.claude"],
        memory: &["~/.claude/memories", "~/.claude/CLAUDE.md"],
    },
];

fn icon_for(spec: &Spec, icons_dir: &Path) -> String {
    for candidate in spec.icons {
        if icons_dir.join(candidate).is_file()
            || crate::assets::is_builtin_icon(candidate)
        {
            return (*candidate).to_string();
        }
    }
    spec.emoji.to_string()
}

/// Registry probe plus per-machine detection, then `[[harness]]` overrides.
/// Resolve the icon directory the way every front-end should: relative paths
/// are relative to the instance (the directory holding the store), because that
/// is where `loci` puts `icons/` and where a user expects to find them.
pub fn icons_dir(config: &crate::config::Config) -> std::path::PathBuf {
    let configured = config.http.icons.trim();
    if configured.is_empty() {
        return std::path::Path::new(&config.store.path)
            .parent()
            .unwrap_or(Path::new("."))
            .join("icons");
    }
    let p = std::path::PathBuf::from(configured);
    if p.is_absolute() {
        p
    } else {
        std::path::Path::new(&config.store.path)
            .parent()
            .unwrap_or(Path::new("."))
            .join(p)
    }
}

pub fn load(config: &crate::config::Config) -> Vec<Harness> {
    load_with_icons(config, &icons_dir(config))
}

/// Same, with an explicit icons directory. The console resolves `[http] icons`
/// against its corpus root, so `./icons` means "beside the notes", not "beside
/// whatever directory the process was started from".
pub fn load_with_icons(config: &crate::config::Config, icons_dir: &Path) -> Vec<Harness> {
    let icons_dir = if icons_dir.as_os_str().is_empty() {
        PathBuf::from("./icons")
    } else {
        icons_dir.to_path_buf()
    };
    let mut out: Vec<Harness> = Vec::new();

    for spec in KNOWN {
        let installed = spec
            .probe
            .iter()
            .filter_map(|p| expand(p))
            .any(|p| Path::new(&p).exists());
        if !installed {
            continue;                     // not on this machine: absent, not empty
        }
        let roots: Vec<String> = spec
            .memory
            .iter()
            .filter_map(|p| expand(p))
            .collect();
        out.push(Harness {
            name: spec.name.to_string(),
            display: spec.display.to_string(),
            kind: spec.kind.to_string(),
            icon: icon_for(spec, &icons_dir),
            roots,
            configured: false,
        });
    }

    for entry in &config.harness {
        merge_entry(&mut out, entry);
    }
    out
}

/// The `[[harness]]` entries of a config as harnesses: what was configured,
/// whether or not the tool is on this machine.
pub fn configured(config: &crate::config::Config) -> Vec<Harness> {
    let mut out = Vec::new();
    for entry in &config.harness {
        merge_entry(&mut out, entry);
    }
    out
}

fn merge_entry(out: &mut Vec<Harness>, entry: &HarnessEntry) {
    let name = entry.name.trim();
    if name.is_empty() {
        return;
    }
    let kind = {
        let k = entry.r#type.trim().to_lowercase();
        if k.is_empty() { "generic".to_string() } else { k }
    };
    let roots: Vec<String> = entry.paths.iter().filter_map(|p| expand(p)).collect();
    match out.iter_mut().find(|h| h.name == name) {
        Some(existing) => {
            if !entry.display.trim().is_empty() {
                existing.display = entry.display.trim().to_string();
            }
            existing.kind = kind;
            if !roots.is_empty() {
                existing.roots = roots;
            }
            existing.configured = true;
        }
        None => out.push(Harness {
            name: name.to_string(),
            display: if entry.display.trim().is_empty() {
                name.to_string()
            } else {
                entry.display.trim().to_string()
            },
            kind,
            icon: "🗂️".to_string(),
            roots,
            configured: true,
        }),
    }
}

/// Markdown files under one root, per its kind.
///
/// The fallback decision is per root, not per harness: Claude declares
/// `~/.claude/memories` plus a single `CLAUDE.md`, and a harness-wide check
/// would drag deep subdirectories into a preset that means top-level only.
fn scan_root(root: &Path, kind: &str) -> BTreeSet<PathBuf> {
    let mut found = BTreeSet::new();
    if !root.exists() {
        return found;
    }
    if root.is_file() {
        if is_note(root) {
            found.insert(root.to_path_buf());
        }
        return found;
    }
    let notes_under = |pattern: &str| -> BTreeSet<PathBuf> {
        glob_files(root, pattern).into_iter().filter(|p| is_note(p)).collect()
    };
    for pattern in type_globs(kind) {
        let hits = notes_under(pattern);
        if !hits.is_empty() {
            return hits;
        }
    }
    if has_recursive_fallback(kind) {
        return notes_under("**/*");
    }
    found
}

/// A small glob: `*`, `?`, `[…]`, `**` and literal path segments. Enough for
/// the presets and for `paths = ["~/vault/**/[0-9]*.md"]`, without pulling in
/// a dependency.
pub fn glob_files(base: &Path, pattern: &str) -> BTreeSet<PathBuf> {
    let mut out = BTreeSet::new();
    let parts: Vec<&str> = pattern.split('/').collect();
    walk(base, &parts, &mut out);
    out
}

/// Does `name` match one segment of a glob: `*`, `?`, a `[…]` class (a list,
/// a range `a-b`, `!` first to negate) — or a letter? A `[` that opens no
/// class is a letter, as it is to Python's glob.
fn segment_matches(pattern: &[char], name: &[char]) -> bool {
    let (head, rest) = match pattern.split_first() {
        Some(split) => split,
        None => return name.is_empty(),
    };
    let first = name.first().copied();
    let then = |tail: &[char]| {
        name.split_first().is_some_and(|(_, after)| segment_matches(tail, after))
    };
    match head {
        '*' => segment_matches(rest, name) || then(pattern),
        '?' => !name.is_empty() && then(rest),
        '[' => match class(rest) {
            // `a[!].md` asks for a character that is not one of none
            Some(Class { negated: true, items, .. }) if items.is_empty() => false,
            Some(opened) => first.is_some_and(|c| {
                opened.holds(c) && segment_matches(&rest[opened.used..], &name[1..])
            }),
            None => first == Some('[') && then(rest),
        },
        &letter => first == Some(letter) && then(rest),
    }
}

/// The class a `[` opens.
struct Class {
    negated: bool,
    /// `(low, high)` — one character wide for a letter
    items: Vec<(char, char)>,
    /// how much of the pattern it takes, closing `]` included
    used: usize,
}

impl Class {
    fn holds(&self, c: char) -> bool {
        let inside = self.items.iter().any(|&(lo, hi)| lo <= c && c <= hi);
        inside != self.negated
    }
}

/// Read the class that follows a `[`. `None` when it never closes.
fn class(pattern: &[char]) -> Option<Class> {
    // the first character after `[` is content, so `[]]` is the class of `]`
    let close = pattern.iter().enumerate().skip(1).find(|(_, c)| **c == ']').map(|(i, _)| i)?;
    let mut content = &pattern[..close];
    let mut negated = false;
    if content.first() == Some(&'!') {
        negated = true;
        content = &content[1..];
    }
    let mut items = Vec::new();
    let mut i = 0;
    while i < content.len() {
        // `a-b` is a range; a `-` that ends the content is a letter
        if i + 2 < content.len() && content[i + 1] == '-' {
            items.push((content[i], content[i + 2]));
            i += 3;
        } else {
            items.push((content[i], content[i]));
            i += 1;
        }
    }
    Some(Class { negated, items, used: close + 1 })
}

/// A wildcard never names what starts with a dot — Python's globs do not
/// either. `.trash` is where a tool parks what it deleted, `.obsidian` and
/// `.git` are state, `._note.md` is a sidecar: a harness that walked into
/// them counted all of it as memory.
fn is_dot_str(name: &str) -> bool {
    name.starts_with('.')
}

fn is_dot_name(path: &Path) -> bool {
    path.file_name().map(|n| is_dot_str(&n.to_string_lossy())).unwrap_or(false)
}

fn walk(dir: &Path, parts: &[&str], out: &mut BTreeSet<PathBuf>) {
    let Some((head, rest)) = parts.split_first() else { return };
    if *head == "**" {
        // zero directories, then one level deeper (recursively)
        walk(dir, rest, out);
        if rest.is_empty() {
            // `**` and nothing more is everything there is, at every depth
            if let Ok(entries) = std::fs::read_dir(dir) {
                for entry in entries.flatten() {
                    let path = entry.path();
                    if path.is_file() && !is_dot_name(&path) {
                        out.insert(path);
                    }
                }
            }
        }
        if let Ok(entries) = std::fs::read_dir(dir) {
            for entry in entries.flatten() {
                let path = entry.path();
                if path.is_dir() && !is_dot_name(&path) {
                    walk(&path, parts, out);
                }
            }
        }
        return;
    }
    if is_glob(head) {
        let pattern: Vec<char> = head.chars().collect();
        if let Ok(entries) = std::fs::read_dir(dir) {
            for entry in entries.flatten() {
                let name = entry.file_name().to_string_lossy().to_string();
                if is_dot_str(&name) || !segment_matches(&pattern, &name.chars().collect::<Vec<_>>()) {
                    continue;
                }
                let path = entry.path();
                if rest.is_empty() {
                    if path.is_file() {
                        out.insert(path);
                    }
                } else if path.is_dir() {
                    walk(&path, rest, out);
                }
            }
        }
        return;
    }
    let next = dir.join(head);
    if rest.is_empty() {
        if next.is_file() {
            out.insert(next);
        }
    } else {
        walk(&next, rest, out);
    }
}

/// A glob root, split into the directory the walk starts from and the
/// pattern it walks there: `~/vault/**/*.md` → (`~/vault`, `**/*.md`).
///
/// The pattern is everything from the first wildcard on, and the directory
/// is what stands before it up to the last slash. With no slash there —
/// `*.md`, `笔记*.md` — there is no directory: the walk starts where the
/// command runs and the pattern is the whole root. It used to start in "."
/// all the same and cut the length of that off the pattern, so `*.md`
/// looked for a file named `.md`, and a multi-byte character first put the
/// cut inside it. A pattern straight in the root directory, `/*.md`, starts
/// in `/`: the directory before it is that slash, not nothing.
fn split_glob(root: &str) -> (PathBuf, &str) {
    let cut = root
        .char_indices()
        .find(|(_, c)| matches!(c, '*' | '?' | '['))
        .map(|(i, _)| i)
        .unwrap_or(root.len());
    let head = &root[..cut];
    match head.rfind('/') {
        Some(0) => (PathBuf::from("/"), &root[1..]),
        Some(i) => (PathBuf::from(&head[..i]), &root[i + 1..]),
        None => (PathBuf::from("."), root),
    }
}

/// Every markdown file this harness owns.
pub fn memory_files(h: &Harness) -> Vec<PathBuf> {
    let mut files: BTreeSet<PathBuf> = BTreeSet::new();
    for root in &h.roots {
        if is_glob(root) {
            // split "base" from the pattern so glob_files can walk it
            let (base, pattern) = split_glob(root);
            files.extend(glob_files(&base, pattern).into_iter().filter(|p| is_note(p)));
            continue;
        }
        files.extend(scan_root(Path::new(root), &h.kind));
    }
    files.into_iter().collect()
}

/// Content fingerprint over (file name, content hash), order-stable.
pub fn fingerprint(files: &[PathBuf]) -> String {
    // sort first: callers pass whatever order they collected in, and an
    // order-dependent digest would look "stale" after a directory read order
    // changed for reasons the user cannot see
    let mut sorted: Vec<&PathBuf> = files.iter().collect();
    sorted.sort();
    let mut lines = Vec::new();
    for p in sorted {
        let digest = std::fs::read(p)
            .map(|bytes| {
                use sha1::{Digest, Sha1};
                let mut h = Sha1::new();
                h.update(&bytes);
                format!("{:x}", h.finalize())
            })
            .unwrap_or_else(|_| "unreadable".to_string());
        lines.push(format!(
            "{}:{digest}",
            p.file_name().map(|s| s.to_string_lossy()).unwrap_or_default()
        ));
    }
    file_hash(&lines.join("\n"))[..16].to_string()
}

#[derive(Debug, Clone, Serialize)]
pub struct HarnessStats {
    pub name: String,
    pub display: String,
    #[serde(rename = "type")]
    pub kind: String,
    pub icon: String,
    pub files: usize,
    pub chars: u64,
    pub chunks: usize,
    pub last_updated: String,
    pub summary: Summary,
    /// Directories that vanished: the tool is configured but not installed here.
    pub missing_roots: usize,
}

#[derive(Debug, Clone, Serialize)]
pub struct Summary {
    pub path: String,
    pub status: String,
}

/// Per-harness stats: file count, size, last update, indexed chunks, and
/// whether its digest note is stale. Zero LLM cost — this is what the console
/// renders and what `brain_harness` returns.
pub fn stats(
    config: &crate::config::Config,
    store: &crate::store::Store,
    harnesses: &[Harness],
) -> Vec<HarnessStats> {
    let per_source: Vec<(String, usize)> = store.per_source().unwrap_or_default().into_iter().collect();
    let mut out = Vec::new();
    for h in harnesses {
        let files = memory_files(h);
        // the roots' own chunks, and only those — each once: see
        // loader::source_under
        let chunks = crate::loader::chunks_under_any(
            &per_source,
            h.roots.iter().map(|r| root_prefix(r)).collect::<Vec<_>>().iter().map(String::as_str),
        );
        let mut chars = 0u64;
        let mut last: Option<f64> = None;
        for f in &files {
            if let Ok(meta) = std::fs::metadata(f) {
                chars += meta.len();
                if let Ok(modified) = meta.modified() {
                    let secs = modified
                        .duration_since(std::time::UNIX_EPOCH)
                        .map(|d| d.as_secs_f64())
                        .unwrap_or(0.0);
                    last = Some(last.map_or(secs, |l: f64| l.max(secs)));
                }
            }
        }
        let missing = h.roots.iter().filter(|r| !Path::new(r).exists()).count();
        let summary_path = summary_file(config, &h.name);
        let stored = stored_fingerprint(&summary_path);
        let current = fingerprint(&files);
        let status = match stored {
            Some(s) if s == current => "fresh",
            Some(_) => "stale",
            None => "missing",
        };
        out.push(HarnessStats {
            name: h.name.clone(),
            display: h.display.clone(),
            kind: h.kind.clone(),
            icon: h.icon.clone(),
            files: files.len(),
            chars,
            chunks,
            last_updated: last.map(format_time).unwrap_or_default(),
            summary: Summary {
                path: summary_path.display().to_string(),
                status: status.to_string(),
            },
            missing_roots: missing,
        });
    }
    out
}

/// The file the Python build writes a harness's digest to:
/// `[memories] path`/harness/<the name's slug>.md. This build does not write
/// digests; it reports the one it finds there.
fn summary_file(config: &crate::config::Config, name: &str) -> PathBuf {
    config
        .memories_path()
        .join("harness")
        .join(format!("{}.md", digest_slug(name)))
}

/// A digest's file name: the harness's name as `loci.memories.slugify` makes
/// it — the letters of every script stay, so 智谱清言 is `智谱清言` — made
/// creatable on Windows as `loci.fsutil.device_safe` makes it.
fn digest_slug(name: &str) -> String {
    crate::names::device_safe(&crate::names::slugify(name))
}

fn stored_fingerprint(path: &Path) -> Option<String> {
    let text = std::fs::read_to_string(path).ok()?;
    text.lines()
        .find_map(|l| l.strip_prefix("fingerprint:").map(|v| v.trim().to_string()))
}

fn format_time(secs: f64) -> String {
    crate::time::stamp(secs as i64)
}

/// A harness's memory files loaded as documents, ready to index.
pub fn documents(h: &Harness) -> Vec<crate::loader::Document> {
    memory_files(h)
        .iter()
        .filter_map(|p| load_one(p).ok().flatten())
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmpdir(tag: &str) -> PathBuf {
        use std::sync::atomic::{AtomicU64, Ordering};
        static SEQ: AtomicU64 = AtomicU64::new(0);
        let dir = std::env::temp_dir().join(format!(
            "loci-harness-{tag}-{}-{}",
            std::process::id(),
            SEQ.fetch_add(1, Ordering::Relaxed)
        ));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn write(path: &Path, body: &str) {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).unwrap();
        }
        std::fs::write(path, body).unwrap();
    }

    fn harness(name: &str, kind: &str, roots: Vec<&str>) -> Harness {
        Harness {
            name: name.into(),
            display: name.into(),
            kind: kind.into(),
            icon: "x".into(),
            roots: roots.into_iter().map(str::to_string).collect(),
            configured: true,
        }
    }

    #[test]
    fn codex_preset_is_flat() {
        let dir = tmpdir("codex");
        write(&dir.join("MEMORY.md"), "i");
        write(&dir.join("note.md"), "n");
        write(&dir.join("sub/deep.md"), "d");
        let h = harness("codex", "codex", vec![dir.to_str().unwrap()]);
        let names: Vec<String> = memory_files(&h)
            .iter()
            .map(|p| p.file_name().unwrap().to_string_lossy().to_string())
            .collect();
        assert_eq!(names, vec!["MEMORY.md", "note.md"]);
    }

    #[test]
    fn zcode_falls_back_to_recursive_when_projects_layout_is_absent() {
        let dir = tmpdir("zcode");
        write(&dir.join("a/b/c.md"), "deep");
        let h = harness("z", "zcode", vec![dir.to_str().unwrap()]);
        assert_eq!(memory_files(&h).len(), 1);
    }

    #[test]
    fn generic_is_recursive() {
        let dir = tmpdir("generic");
        write(&dir.join("x/y/z.md"), "deep");
        let h = harness("g", "generic", vec![dir.to_str().unwrap()]);
        assert_eq!(memory_files(&h).len(), 1);
    }

    #[test]
    fn the_scan_keeps_what_the_python_build_counts_as_a_note() {
        // The Python build's rule for a harness root (harness._markdown_under):
        // a `.md` suffix however it is cased, no macOS `._` AppleDouble
        // sidecar, no Office `~$` lock file — and its globs never name
        // anything that starts with a dot. This scan had none of that: a
        // harness counted the notes its tool had deleted (they are parked in
        // `.trash`), a vault's `.obsidian` configuration, and a sidecar for
        // every note on a USB stick; and it missed `NOTE.MD`. A pattern that
        // is `**` and nothing more matched nothing at all.
        let dir = tmpdir("rules");
        for rel in ["a.md", "NOTE.MD", "._a.md", "~$a.md", ".trash/gone.md",
                    ".obsidian/conf.md", "sub/.hidden/y.md", "sub/keep.md",
                    "sub/._keep.md", "sub/notes.txt", "sub/deep/z.md"] {
            write(&dir.join(rel), "x");
        }
        let names = |roots: Vec<&str>| -> Vec<String> {
            memory_files(&harness("h", "generic", roots))
                .iter()
                .map(|p| p.strip_prefix(&dir).unwrap().to_string_lossy().to_string())
                .collect()
        };
        let kept = vec!["NOTE.MD".to_string(), "a.md".into(),
                        "sub/deep/z.md".into(), "sub/keep.md".into()];

        // a directory root
        assert_eq!(names(vec![dir.to_str().unwrap()]), kept);
        // a root given as a glob that asks for every name
        let by_name = format!("{}/**/*", dir.display());
        assert_eq!(names(vec![&by_name]), kept);
        let everything = format!("{}/**", dir.display());
        assert_eq!(names(vec![&everything]), kept);
        // a pattern that spells the suffix out is case-sensitive, as a
        // shell's is
        let spelled = format!("{}/**/*.md", dir.display());
        assert_eq!(names(vec![&spelled]),
                   vec!["a.md".to_string(), "sub/deep/z.md".into(), "sub/keep.md".into()]);
    }

    #[test]
    fn a_root_may_use_the_other_wildcards_a_glob_has() {
        // `is_glob` sends a root with `?` or `[` down the glob path, and the
        // walk then read both as letters of a name: `~/notes/?.md` and
        // `~/notes/[ab]*.md` matched nothing, without a word. The glob the
        // Python build uses for these roots has both, and `[!…]`.
        let dir = tmpdir("wildcards");
        for rel in ["a.md", "ab.md", "ac.md", "ad.md", "b.md", "x-a-b.md", "[odd].md",
                    "a[.md", "sub/s.md"] {
            write(&dir.join(rel), "x");
        }
        let found = |tail: &str| -> Vec<String> {
            let pattern = format!("{}/{}", dir.display(), tail);
            memory_files(&harness("h", "generic", vec![pattern.as_str()]))
                .iter()
                .map(|p| p.strip_prefix(&dir).unwrap().to_string_lossy().to_string())
                .collect()
        };
        // every expectation below is what Python's glob returns for the same
        // directory and pattern
        assert_eq!(found("?.md"), ["a.md", "b.md"]);
        assert_eq!(found("[ab].md"), ["a.md", "b.md"]);
        assert_eq!(found("[!a]*.md"), ["[odd].md", "b.md", "x-a-b.md"]);
        assert_eq!(found("a[bd].md"), ["ab.md", "ad.md"]);
        assert_eq!(found("a[b-d].md"), ["ab.md", "ac.md", "ad.md"]);
        assert_eq!(found("a[!b].md"), ["a[.md", "ac.md", "ad.md"]);
        assert_eq!(found("s?b/*.md"), ["sub/s.md"]);
        // a `[` that opens no class is a letter of the name
        assert_eq!(found("a[.md"), ["a[.md"]);
    }

    #[test]
    fn the_class_edge_cases_are_python_s() {
        let matches = |pattern: &str, name: &str| {
            segment_matches(&pattern.chars().collect::<Vec<_>>(), &name.chars().collect::<Vec<_>>())
        };
        // `[]…]`: the first character after `[` is content, so this holds `]`
        assert!(matches("a[]b].md", "a].md") && matches("a[]b].md", "ab.md"));
        // `[!]` asks for a character that is not one of none
        assert!(!matches("a[!].md", "ab.md") && !matches("a[!].md", "a].md"));
        assert!(matches("a[--b].md", "ab.md")); // the range `-` to `b` holds `a`
        assert!(matches("a[^b].md", "ab.md") && matches("a[^b].md", "a^.md")); // `^` is a letter
        assert!(!matches("a[^b].md", "ac.md"));
        assert!(matches("*", "") && matches("**", "") && !matches("?", ""));
        assert!(matches("a*b*c.md", "a-x-b-y-c.md"));
        assert!(!matches("a*b*c.md", "acbxx.md"));
    }

    #[test]
    fn fallback_is_per_root_not_per_harness() {
        // Claude: an empty memories dir plus a single CLAUDE.md at the root
        let dir = tmpdir("claude");
        let memories = dir.join("memories");
        std::fs::create_dir_all(&memories).unwrap();
        write(&memories.join("sub/deep.md"), "should not leak");
        write(&dir.join("CLAUDE.md"), "# top");
        let h = harness(
            "claude",
            "codex",
            vec![memories.to_str().unwrap(), dir.join("CLAUDE.md").to_str().unwrap()],
        );
        let names: Vec<String> = memory_files(&h)
            .iter()
            .map(|p| p.file_name().unwrap().to_string_lossy().to_string())
            .collect();
        assert!(names.contains(&"CLAUDE.md".to_string()));
        assert!(!names.contains(&"deep.md".to_string()), "{names:?}");
    }

    #[test]
    fn glob_root_needs_no_code_change() {
        let dir = tmpdir("glob");
        write(&dir.join("projects/one.md"), "x");
        write(&dir.join("top.md"), "x");
        write(&dir.join("skip.txt"), "x");
        let pattern = format!("{}/**/*.md", dir.display());
        let h = harness("real", "generic", vec![&pattern]);
        let names: Vec<String> = memory_files(&h)
            .iter()
            .map(|p| p.file_name().unwrap().to_string_lossy().to_string())
            .collect();
        assert_eq!(names, vec!["one.md", "top.md"]);
    }

    #[test]
    fn root_prefix_strips_the_wildcard() {
        assert_eq!(root_prefix("/v/**/*.md"), "/v");
        assert_eq!(root_prefix("/plain"), "/plain");
    }

    #[test]
    fn a_glob_root_is_split_where_the_walk_starts() {
        let split = |root: &str| {
            let (base, pattern) = split_glob(root);
            (base.to_string_lossy().to_string(), pattern.to_string())
        };
        assert_eq!(split("~/vault/**/*.md"), ("~/vault".into(), "**/*.md".into()));
        assert_eq!(split("~/vault/*.md"), ("~/vault".into(), "*.md".into()));
        assert_eq!(split("notes/**/*.md"), ("notes".into(), "**/*.md".into()));
        assert_eq!(split("~/notes/**"), ("~/notes".into(), "**".into()));
        // a directory with a multi-byte name
        assert_eq!(split("~/笔记/*.md"), ("~/笔记".into(), "*.md".into()));
        // no directory in front of the pattern: start where we stand
        assert_eq!(split("*.md"), (".".into(), "*.md".into()));
        assert_eq!(split("**/*.md"), (".".into(), "**/*.md".into()));
        assert_eq!(split("笔记*.md"), (".".into(), "笔记*.md".into()));
        // a pattern straight in the root directory starts there: "/" is a
        // directory, not nothing
        assert_eq!(split("/notes/*.md"), ("/notes".into(), "*.md".into()));
        assert_eq!(split("/*.md"), ("/".into(), "*.md".into()));
    }

    #[test]
    fn a_harness_counts_the_chunks_under_its_roots_and_no_others() {
        // A plain prefix let the root `…/mini` claim every chunk of the
        // sibling `…/minimax-h3-turing` — the bug the Python build fixed in
        // its own harness stats ("chunk attribution had no directory
        // boundary"); this one was not looked at. And a root reached through
        // a symlink did not match the canonical path its own notes are
        // indexed under, so it counted none of them.
        let dir = tmpdir("attribution");
        let mini = dir.join("mini");
        let sibling = dir.join("minimax-h3-turing");
        let note_of = |root: &Path| {
            let note = root.join("a.md");
            write(&note, "# A\n\nbody");
            note
        };
        let theirs = note_of(&mini);
        note_of(&sibling);
        std::os::unix::fs::symlink(&mini, dir.join("again")).unwrap();

        let mut cfg = crate::config::Config::default();
        cfg.store.path = dir.join("index.db").to_string_lossy().to_string();
        let store = crate::store::Store::open(cfg.store_path()).unwrap();
        let index = |note: &Path, chunks: usize| {
            let text: Vec<(String, String)> =
                (0..chunks).map(|_| (String::from("text"), String::new())).collect();
            let vectors = vec![vec![0.25, 0.5]; chunks];
            store.upsert_source(&crate::store::SourceWrite {
                source: &note.canonicalize().unwrap().to_string_lossy(),
                file_hash: "h", mtime: 0.0, tags: "",
                chashes: &vec![String::new(); chunks],
                chunks: &text, vectors: &vectors, links: &[],
            }).unwrap();
        };
        index(&theirs, 2);
        index(&sibling.join("a.md"), 3);

        let rows = |roots: Vec<&str>| {
            let h = harness("tool", "generic", roots);
            stats(&cfg, &store, std::slice::from_ref(&h)).remove(0)
        };
        // as configured; the temp dir itself lies behind a symlink on macOS
        let as_configured = rows(vec![mini.to_str().unwrap()]);
        assert_eq!((as_configured.files, as_configured.chunks), (1, 2),
                   "the notes are indexed under their canonical path");
        // the boundary is a directory's: `…/mini` is not `…/minimax-h3-turing`
        let canonical = mini.canonicalize().unwrap();
        let by_canonical = rows(vec![canonical.to_str().unwrap()]);
        assert_eq!((by_canonical.files, by_canonical.chunks), (1, 2),
                   "the sibling's chunks were claimed");
        // …and through a symlink of its own
        let by_link = rows(vec![dir.join("again").to_str().unwrap()]);
        assert_eq!((by_link.files, by_link.chunks), (1, 2), "through a symlink");
        // two roots that meet: the chunks are the harness's once, not once per
        // root (the note itself is listed under each root's spelling, which is
        // how the Python build lists it too)
        let both = rows(vec![mini.to_str().unwrap(), dir.join("again").to_str().unwrap()]);
        assert_eq!(both.chunks, 2, "the chunks were counted once per root");
    }

    #[test]
    fn last_update_is_a_calendar_date() {
        // Months are not 30 days long. The console's mtime column used to
        // divide the same way and was fixed; this one was left: a file
        // changed on 2026-12-09 was reported as changed on 2026-10-07 — by
        // `loci harness`, by brain_harness and on the console's harness
        // cards alike.
        assert_eq!(format_time(1_796_810_400.0), "2026-12-09 10:00");
        assert_eq!(format_time(1_767_225_599.0), "2025-12-31 23:59"); // a second before 2026
        assert_eq!(format_time(1_709_164_800.0), "2024-02-29 00:00");
        assert_eq!(format_time(1_709_251_200.0), "2024-03-01 00:00");
        assert_eq!(format_time(4_107_542_400.0), "2100-03-01 00:00"); // 2100 is no leap year
        assert_eq!(format_time(0.0), "1970-01-01 00:00");
        assert_eq!(format_time(-60.0), "1969-12-31 23:59");

        // …and it is what the row a user reads carries
        let dir = tmpdir("mtime");
        let f = dir.join("a.md");
        write(&f, "body");
        let open = std::fs::File::options().write(true).open(&f).unwrap();
        open
            .set_modified(std::time::UNIX_EPOCH + std::time::Duration::from_secs(1_796_810_400))
            .unwrap();
        drop(open);
        let mut cfg = crate::config::Config::default();
        cfg.store.path = dir.join("index.db").to_string_lossy().to_string();
        let store = crate::store::Store::open(cfg.store_path()).unwrap();
        let h = harness("tool", "generic", vec![dir.to_str().unwrap()]);
        let rows = stats(&cfg, &store, std::slice::from_ref(&h));
        assert_eq!(rows[0].last_updated, "2026-12-09 10:00");
    }

    #[test]
    fn fingerprint_changes_with_content() {
        let dir = tmpdir("fp");
        let f = dir.join("a.md");
        write(&f, "one");
        let first = fingerprint(std::slice::from_ref(&f));
        write(&f, "two");
        assert_ne!(first, fingerprint(&[f]));
    }

    #[test]
    fn fingerprint_is_order_stable() {
        let dir = tmpdir("fp2");
        let a = dir.join("a.md");
        let b = dir.join("b.md");
        write(&a, "a");
        write(&b, "b");
        assert_eq!(fingerprint(&[a.clone(), b.clone()]), fingerprint(&[b, a]));
    }

    #[test]
    fn config_entry_overrides_the_registry() {
        let mut config = crate::config::Config::default();
        config.harness.push(HarnessEntry {
            name: "zcode".into(),
            r#type: "generic".into(),
            paths: vec!["/custom/place".into()],
            display: "My ZCode".into(),
        });
        let list = load(&config);
        let z = list.iter().find(|h| h.name == "zcode").unwrap();
        assert_eq!(z.display, "My ZCode");
        assert_eq!(z.kind, "generic");
        assert_eq!(z.roots, vec!["/custom/place"]);
        assert!(z.configured);
    }

    #[test]
    fn a_new_harness_can_be_added_by_config_alone() {
        let mut config = crate::config::Config::default();
        config.harness.push(HarnessEntry {
            name: "my-tool".into(),
            r#type: "generic".into(),
            paths: vec!["/nowhere".into()],
            display: String::new(),
        });
        let list = load(&config);
        let added = list.iter().find(|h| h.name == "my-tool").unwrap();
        assert_eq!(added.display, "my-tool");
        assert_eq!(added.icon, "🗂️");
    }

    #[test]
    fn a_digest_the_python_build_wrote_is_found() {
        // The table looked in `<the store's directory>/memories/harness/`, so
        // a digest in a `[memories] path` of the user's own was never seen.
        let dir = tmpdir("digest");
        let notes = dir.join("notes");
        write(&notes.join("a.md"), "one");
        write(&notes.join("b.md"), "two");
        let memories = dir.join("elsewhere").join("notes-of-mine");
        let mut cfg = crate::config::Config::default();
        cfg.store.path = dir.join("index.db").to_string_lossy().to_string();
        cfg.memories.path = memories.to_string_lossy().to_string();
        let store = crate::store::Store::open(cfg.store_path()).unwrap();

        let h = harness("Claude Code", "codex", vec![notes.to_str().unwrap()]);
        let files = memory_files(&h);
        let digest = memories.join("harness").join("claude-code.md");
        write(&digest, &format!("---\nfingerprint: {}\n---\n# Claude Code\n", fingerprint(&files)));

        let row = stats(&cfg, &store, std::slice::from_ref(&h)).remove(0);
        assert_eq!(row.summary.path, digest.to_string_lossy());
        assert_eq!(row.summary.status, "fresh");

        // a note changed since: stale, not missing
        write(&notes.join("b.md"), "two, edited");
        let row = stats(&cfg, &store, std::slice::from_ref(&h)).remove(0);
        assert_eq!(row.summary.status, "stale");
    }

    #[test]
    fn a_harness_named_in_any_script_finds_its_digest() {
        // Its slug kept ASCII letters and digits only: a harness named 智谱清言
        // was looked for as `.md`, and its digest read as missing.
        let dir = tmpdir("digest-cjk");
        let notes = dir.join("notes");
        write(&notes.join("a.md"), "一");
        let mut cfg = crate::config::Config::default();
        cfg.store.path = dir.join("index.db").to_string_lossy().to_string();
        cfg.memories.path = dir.join("memories").to_string_lossy().to_string();
        let store = crate::store::Store::open(cfg.store_path()).unwrap();
        let h = harness("智谱清言", "generic", vec![notes.to_str().unwrap()]);
        let files = memory_files(&h);
        write(&dir.join("memories").join("harness").join("智谱清言.md"),
              &format!("fingerprint: {}\n", fingerprint(&files)));
        let row = stats(&cfg, &store, std::slice::from_ref(&h)).remove(0);
        assert_eq!(row.summary.status, "fresh");
    }

    #[test]
    fn a_digest_is_named_by_the_python_builds_slug() {
        // `loci.memories.slugify`: a run of anything but word characters and
        // dashes is one dash, lowercased, 48 characters at the most; then
        // `fsutil.device_safe`, a `+` in a stem Windows addresses as a device
        assert_eq!(digest_slug("Claude Code"), "claude-code");
        assert_eq!(digest_slug("DeepSeek Harness"), "deepseek-harness");
        assert_eq!(digest_slug("  ZCode  "), "zcode");
        assert_eq!(digest_slug("a  b---c..d"), "a-b---c-d");
        assert_eq!(digest_slug("架构决策"), "架构决策");
        assert_eq!(digest_slug("---"), "memory");
        assert_eq!(digest_slug(""), "memory");
        assert_eq!(digest_slug("Con"), "con+");
        assert_eq!(digest_slug("COM¹"), "com¹+");
        assert_eq!(digest_slug("conin$"), "conin");
        assert_eq!(digest_slug("½ Ⅻ ²"), "½-ⅻ-²");
        assert_eq!(digest_slug(&format!("{} tail", "x".repeat(60))), "x".repeat(48));
    }
}

#[cfg(test)]
mod icon_tests {
    use super::*;

    fn cfg_with_store(dir: &Path) -> crate::config::Config {
        let mut cfg = crate::config::Config::default();
        cfg.store.path = dir.join("index.db").to_string_lossy().to_string();
        cfg
    }

    #[test]
    fn icons_dir_defaults_to_the_instance() {
        let dir = std::env::temp_dir().join("loci-icons-default");
        let cfg = cfg_with_store(&dir);
        assert_eq!(icons_dir(&cfg), dir.join("icons"));
    }

    #[test]
    fn icons_dir_honours_a_relative_override() {
        let dir = std::env::temp_dir().join("loci-icons-rel");
        let mut cfg = cfg_with_store(&dir);
        cfg.http.icons = "brand".into();
        assert_eq!(icons_dir(&cfg), dir.join("brand"));
    }

    #[test]
    fn icons_dir_honours_an_absolute_override() {
        let mut cfg = crate::config::Config::default();
        cfg.http.icons = "/tmp/brand-assets".into();
        assert_eq!(icons_dir(&cfg), Path::new("/tmp/brand-assets"));
    }

    #[test]
    fn a_logo_on_disk_beats_the_emoji() {
        let dir = std::env::temp_dir().join("loci-icons-logo");
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("icons")).unwrap();
        std::fs::write(dir.join("icons/codex-openai.png"), b"\x89PNG").unwrap();
        let cfg = cfg_with_store(&dir);
        let list = load(&cfg);
        // only meaningful when codex is actually installed on this machine
        if let Some(codex) = list.iter().find(|h| h.name == "codex") {
            assert_eq!(codex.icon, "codex-openai.png");
        }
    }
}
