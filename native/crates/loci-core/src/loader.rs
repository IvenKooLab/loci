//! Document loading and frontmatter, mirroring the Python behaviour that
//! matters for retrieval: YAML-ish `tags`/`aliases` are peeled off the body so
//! they do not pollute the text, and `[[wikilinks]]` are collected for the
//! link graph.

use std::path::{Path, PathBuf};

use anyhow::{Context, Result};
use sha1::{Digest, Sha1};
use walkdir::WalkDir;

#[derive(Debug, Clone)]
pub struct Document {
    pub path: PathBuf,
    pub body: String,
    pub tags: String,
    pub links: Vec<String>,
    pub hash: String,
    pub mtime: f64,
}

/// SHA-1 of the raw text, 40 hex chars — identical to the Python build.
///
/// It must be identical: `ingest` skips a file whose stored hash matches, so a
/// different algorithm would re-embed every file after a migration from
/// ChromaDB, and the two builds could never share a content-addressed index.
pub fn file_hash(text: &str) -> String {
    let mut h = Sha1::new();
    h.update(text.as_bytes());
    format!("{:x}", h.finalize())
}

/// Per-chunk fingerprint used to reuse vectors across re-indexes.
pub fn chunk_hash(text: &str) -> String {
    let mut h = Sha1::new();
    h.update(text.as_bytes());
    format!("{:x}", h.finalize())[..16].to_string()
}

/// Split leading `---` frontmatter from the body. Only the flat subset the
/// project documents is honoured (scalars and `[a, b]` lists).
pub fn parse_frontmatter(text: &str) -> (String, String) {
    let mut lines = text.lines();
    match lines.next() {
        Some(first) if first.trim() == "---" => {}
        _ => return (String::new(), text.to_string()),
    }
    let mut meta_lines = Vec::new();
    let mut body_start = None;
    let mut consumed = 1usize; // the opening fence
    for line in text.lines().skip(1) {
        consumed += 1;
        if line.trim() == "---" {
            body_start = Some(consumed);
            break;
        }
        meta_lines.push(line);
    }
    let Some(start) = body_start else {
        return (String::new(), text.to_string());
    };
    let body: String = text
        .lines()
        .skip(start)
        .collect::<Vec<_>>()
        .join("\n");
    (meta_lines.join("\n"), body)
}

/// Drop a trailing YAML comment: a `#` that opens the value or follows
/// whitespace, outside quotes. `title: C# notes` and a URL fragment are not
/// comments and stay — the rule the Python build's reader goes by.
///
/// The comment used to become part of the value: `tags: [a, b]  # why` read
/// back as two tags, `[a` and `b]  # why`.
pub fn strip_yaml_comment(value: &str) -> String {
    let mut quote: Option<char> = None;
    for (i, ch) in value.char_indices() {
        if let Some(open) = quote {
            if ch == open {
                quote = None;
            }
        } else if ch == '"' || ch == '\'' {
            quote = Some(ch);
        } else if ch == '#' && (i == 0 || value[..i].ends_with(char::is_whitespace)) {
            return value[..i].trim_end().to_string();
        }
    }
    value.to_string()
}

/// The frontmatter's `tags`, comma-joined. Inline — `tags: [a, b]`, `tags: a,
/// b` — or as a block list, the way Obsidian, Hugo and Jekyll write them:
///
/// ```text
/// tags:
///   - adr
///   - sensor
/// ```
///
/// Only the inline forms were read, so a note tagged the other way had none
/// in this build, and a search filtered by tag did not find it. Line for
/// line the Python build's reading now: blank lines and comments do not end
/// a list, another key does, and a key written twice is read twice.
pub fn tags_of(frontmatter: &str) -> String {
    let mut tags: Vec<String> = Vec::new();
    // a `tags:` line with nothing after its colon: the `- ` lines that
    // follow are its items
    let mut in_tag_list = false;
    for line in frontmatter.lines() {
        let stripped = line.trim();
        if stripped.is_empty() || stripped.starts_with('#') {
            continue;
        }
        if let Some(item) = stripped.strip_prefix("- ") {
            if in_tag_list {
                tags.push(unquote(&strip_yaml_comment(item.trim())).to_string());
            }
            continue;
        }
        // a line with no colon ends nothing
        let Some((key, value)) = line.split_once(':') else { continue };
        in_tag_list = false;
        if key.trim() != "tags" {
            continue;
        }
        let stripped = strip_yaml_comment(value.trim());
        let value = stripped.as_str();
        if value.is_empty() {
            in_tag_list = true;
            tags.clear();
            continue;
        }
        let inner = value
            .strip_prefix('[')
            .and_then(|v| v.strip_suffix(']'))
            .unwrap_or(value);
        tags = inner.split(',').map(|t| unquote(t.trim()).to_string()).collect();
    }
    tags.into_iter().filter(|t| !t.is_empty()).collect::<Vec<_>>().join(",")
}

/// Remove one matching pair of surrounding quotes — never just one side.
/// `Say "hi"` is written single-quoted, and stripping every quote character
/// at the ends gave `Say "hi`: its closing quote eaten. `"mismatched'` is
/// not a quoted value and stays as it is.
pub fn unquote(value: &str) -> &str {
    let bytes = value.as_bytes();
    if bytes.len() >= 2 && bytes[0] == bytes[bytes.len() - 1] && matches!(bytes[0], b'"' | b'\'') {
        &value[1..value.len() - 1]
    } else {
        value
    }
}

/// Characters that make a plain scalar mean something else in YAML: a
/// comment, a list, an anchor, a key, a quote.
const NOT_PLAIN: &[char] = &['"', '\'', '[', ']', '{', '}', '#', '&', '*', '!', '|', '>',
                             '%', '@', '`', ':', ','];
/// …and the ones a scalar may not start with either.
const NOT_PLAIN_FIRST: &[char] = &['"', '\'', '[', ']', '{', '}', '#', '&', '*', '!', '|', '>',
                                   '%', '@', '`', ':', ',', '?', '~', '-'];
/// Bare, these read back as booleans and null.
const YAML_WORDS: &[&str] = &["true", "false", "null", "yes", "no", "on", "off"];

/// A tag or a title as frontmatter needs it written: plain when plainly
/// safe, single-quoted when it holds double quotes, double-quoted otherwise.
/// Always one line.
///
/// Both are caller input (JSON from the console) and used to be spliced in
/// bare: a tag with a comma broke the whole tag list, a title with ` #` was
/// cut off at the hash — a YAML comment, where the frontmatter is read as
/// YAML — and a newline in a title ended the frontmatter early, so
/// `title: "x\n---\ninjected: true"` wrote a key nobody sent.
pub fn frontmatter_scalar(value: &str) -> String {
    let value = value.split_whitespace().collect::<Vec<_>>().join(" ");
    if value.is_empty() {
        return "\"\"".into();
    }
    let plainly_safe = !value.starts_with(NOT_PLAIN_FIRST)
        && !value.contains(NOT_PLAIN)
        && !YAML_WORDS.contains(&value.to_ascii_lowercase().as_str());
    if plainly_safe {
        return value;
    }
    if !value.contains('"') {
        return serde_json::to_string(&value).unwrap_or_else(|_| "\"\"".into());
    }
    if !value.contains('\'') {
        return format!("'{value}'");
    }
    serde_json::to_string(&value).unwrap_or_else(|_| "\"\"".into())
}

/// A tag as loci carries it: one line, no commas (they separate the tags
/// once the list is joined for the index), at most 60 characters.
pub fn tag_text(tag: &str) -> String {
    let one_line = tag.split_whitespace().collect::<Vec<_>>().join(" ").replace(',', " ");
    one_line.split_whitespace().collect::<Vec<_>>().join(" ")
        .chars().take(60).collect::<String>().trim().to_string()
}

/// A note's `[[targets]]`: `[[target]]`, `[[target|alias]]`,
/// `[[target#heading]]`. The Python build's one regex,
/// `(?<!!)\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]`, read as it matches:
///
/// - an Obsidian embed, `![[image.png]]`, is an asset, not a link — it was
///   one here, so the graph had image nodes;
/// - one name in two cases is one link;
/// - a `]` ends the target; a `|` or `#` ends it and starts an alias or a
///   heading;
/// - and the text is the note's *body*: read from the whole file, a `[[name]]`
///   in the frontmatter (`related: [[x]]`) made an edge of its own.
pub fn extract_wikilinks(body: &str) -> Vec<String> {
    let bytes = body.as_bytes();
    let mut out: Vec<String> = Vec::new();
    let mut from = 0;
    while let Some(at) = body[from..].find("[[") {
        let start = from + at;
        // a match that fails is tried again from the next byte, as the
        // regex engine does
        from = start + 1;
        if start > 0 && bytes[start - 1] == b'!' {
            continue;
        }
        let rest = &body[start + 2..];
        let target_end = rest.find([']', '|', '#']).unwrap_or(rest.len());
        if target_end == 0 {
            continue;
        }
        let mut tail = &rest[target_end..];
        if let Some(after) = tail.strip_prefix(['#', '|']) {
            tail = &after[after.find(']').unwrap_or(after.len())..];
        }
        if !tail.starts_with("]]") {
            continue;
        }
        // past the closing brackets: the next match cannot overlap this one
        from = (body.len() - tail.len()) + 2;
        let target = rest[..target_end].trim();
        if !target.is_empty() && !out.iter().any(|t| t.to_lowercase() == target.to_lowercase()) {
            out.push(target.to_string());
        }
    }
    out
}

/// A BOM at the top of a saved file — Windows Notepad's "UTF-8 with BOM" —
/// is no character of the text. Left in place it was: the frontmatter block
/// did not open with `---` (its tags went unread, and the YAML was indexed
/// as the note's first lines), and the content hash differed from the one
/// the Python build takes, which reads `utf-8-sig`. So no file it could
/// skip as unchanged.
pub fn strip_bom(text: &str) -> &str {
    text.strip_prefix('\u{feff}').unwrap_or(text)
}

fn read_text(path: &Path) -> Result<String> {
    let text = std::fs::read_to_string(path).with_context(|| format!("read {path:?}"))?;
    Ok(strip_bom(&text).to_string())
}

/// `.org` and `.org_archive` are read through [`org::to_markdown`], as the
/// Python build reads them.
fn is_org(path: &Path) -> bool {
    matches!(
        path.extension().and_then(|e| e.to_str()).map(|e| e.to_lowercase()),
        Some(ref e) if e == "org" || e == "org_archive"
    )
}

pub fn is_supported(path: &Path) -> bool {
    is_org(path)
        || matches!(
            path.extension().and_then(|e| e.to_str()).map(|e| e.to_lowercase()),
            Some(ref e) if e == "md" || e == "markdown" || e == "txt" || e == "html" || e == "htm"
        )
}

pub fn load_one(path: &Path) -> Result<Option<Document>> {
    if !path.is_file() || !is_supported(path) {
        return Ok(None);
    }
    let raw = match read_text(path) {
        Ok(t) => t,
        Err(_) => return Ok(None), // not utf-8: skip rather than fail the scan
    };
    // An org note is the markdown-ish text the Python build makes of it: its
    // headings, so it is chunked by section; its FILETAGS, so it can be
    // found by tag. Read raw, it was one chunk with neither.
    let converted;
    let text: &str = if is_org(path) {
        converted = crate::org::to_markdown(&raw);
        &converted
    } else {
        &raw
    };
    let (fm, body) = parse_frontmatter(text);
    if body.trim().is_empty() {
        return Ok(None);
    }
    let mtime = std::fs::metadata(path)
        .and_then(|m| m.modified())
        .ok()
        .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0);
    Ok(Some(Document {
        path: path.canonicalize().unwrap_or_else(|_| path.to_path_buf()),
        tags: tags_of(&fm),
        links: extract_wikilinks(&body),
        body,
        hash: file_hash(text),
        mtime,
    }))
}

/// Every supported document under one root, sorted for deterministic indexing.
pub fn scan_root(root: &Path) -> Vec<Document> {
    let mut out = Vec::new();
    for entry in WalkDir::new(root).follow_links(false).into_iter().flatten() {
        if !entry.file_type().is_file() {
            continue;
        }
        // Hidden directories are machinery, not notes: `.trash` is where a
        // deleted note is parked (indexing it back in would resurrect
        // everything ever deleted), `.git` and `.obsidian` are state. A
        // hidden file at the top is a note like any other.
        let under_hidden_dir = entry.depth() > 1
            && entry.path().strip_prefix(root).ok().and_then(|rel| rel.parent())
                .map(|rel| rel.components().any(is_hidden))
                .unwrap_or(true);
        if under_hidden_dir {
            continue;
        }
        // OS noise: `~$foo.md` is Office's owner lock file; `._foo.md` an
        // AppleDouble sidecar, binary
        let name = entry.file_name().to_string_lossy();
        if name.starts_with("~$") || name.starts_with("._") {
            continue;
        }
        if let Ok(Some(doc)) = load_one(entry.path()) {
            out.push(doc);
        }
    }
    out.sort_by(|a, b| a.path.cmp(&b.path));
    out
}

fn is_hidden(component: std::path::Component) -> bool {
    matches!(component, std::path::Component::Normal(name) if name.to_string_lossy().starts_with('.'))
}

/// The spelling the scanner indexes a note under: symlinks resolved, the
/// on-disk case, `/` between directories. A path that cannot be resolved is
/// given back with `/` for separators and nothing else done to it.
pub fn canonical_spelling(path: &str) -> String {
    std::fs::canonicalize(path)
        .map(|resolved| {
            let text = resolved.to_string_lossy();
            // Windows answers `\\?\C:\…`, a verbatim path; the prefix is no
            // part of the name
            let text = text.strip_prefix(r"\\?\").unwrap_or(&text);
            text.replace('\\', "/")
        })
        .unwrap_or_else(|_| path.replace('\\', "/"))
}

/// Is a chunk's source `root` itself, or something below it? Either side may
/// be spelled as configured: both are read in the spelling `canonical_spelling`
/// gives before they are compared.
///
/// Two ways this went wrong as a plain string prefix. A root `…/mini` claimed
/// every chunk of the sibling `…/minimax-h3-turing`: the boundary is a
/// directory's. And the scanner indexes a note under its canonical path,
/// which is not the path as configured when that one runs through a symlink
/// (`/tmp` on macOS is `/private/tmp`) or spells the directory with another
/// case on a volume that folds it — so a source that was indexed and
/// searchable showed "0 chunks", and its `chunk_size` never reached its notes.
pub fn source_under(source: &str, root: &str) -> bool {
    // as spelled first — that is how it is right most of the time, and it
    // costs no syscall; the spellings are resolved only when that says no
    under_canonical(source, root)
        || under_canonical(&canonical_spelling(source), &canonical_spelling(root))
}

/// `source` and `root` in one spelling; the boundary is a directory's.
fn under_canonical(source: &str, root: &str) -> bool {
    let root = root.trim_end_matches('/');
    #[cfg(windows)]
    let (source, root) = (source.to_lowercase(), root.to_lowercase());
    source == root || source.starts_with(&format!("{root}/"))
}

/// How many of `per_source` — chunk counts by source path — came from `root`
/// itself or from something below it.
pub fn chunks_under(per_source: &[(String, usize)], root: &str) -> usize {
    chunks_under_any(per_source, [root])
}

/// The same over several roots: a chunk is the harness's once, whichever of
/// its roots it is under — and though it be under two of them.
///
/// Only the roots are resolved. A source in the index is stored in its
/// canonical spelling — the scanner, the console and the import all write it
/// so — and resolving every one of them again is a syscall per indexed file
/// on each request that shows the Sources tab.
pub fn chunks_under_any<'a>(
    per_source: &[(String, usize)],
    roots: impl IntoIterator<Item = &'a str>,
) -> usize {
    let roots: Vec<String> = roots.into_iter().map(canonical_spelling).collect();
    per_source
        .iter()
        .filter(|(source, _)| roots.iter().any(|root| under_canonical(source, root)))
        .map(|(_, n)| *n)
        .sum()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frontmatter_is_peeled_from_the_body() {
        let raw = "---\ntags: [a, b]\ntitle: T\n---\n\n# Heading\n\nbody";
        let (fm, body) = parse_frontmatter(raw);
        assert_eq!(tags_of(&fm), "a,b");
        assert!(!body.contains("tags:"));
        assert!(body.contains("# Heading"));
    }

    #[test]
    fn missing_frontmatter_leaves_text_untouched() {
        let raw = "# Heading\n\nbody";
        let (fm, body) = parse_frontmatter(raw);
        assert!(fm.is_empty());
        assert_eq!(body, raw);
    }

    #[test]
    fn unclosed_frontmatter_is_not_swallowed() {
        let raw = "---\ntags: [a]\n\nbody";
        let (fm, body) = parse_frontmatter(raw);
        assert!(fm.is_empty());
        assert_eq!(body, raw);
    }

    #[test]
    fn tags_accept_scalar_and_quoted_forms() {
        assert_eq!(tags_of("tags: aurora, hardware"), "aurora,hardware");
        assert_eq!(tags_of(r#"tags: ["x", 'y']"#), "x,y");
        assert_eq!(tags_of("title: nope"), "");
    }

    #[test]
    fn tags_accept_the_block_list_form() {
        // ```
        // tags:
        //   - adr
        //   - sensor
        // ```
        // is how Obsidian, Hugo and Jekyll write them. Only the inline forms
        // were read, so a note tagged this way had none in this build — and
        // a search filtered by tag did not find it. The Python build's
        // reading, case for case.
        assert_eq!(tags_of("title: ADR\ntags:\n  - adr\n  - sensor\n"), "adr,sensor");
        // blank lines and whole-line comments do not end the list; another
        // key does — a line with no colon at all does not
        assert_eq!(tags_of("tags:\n  - a\n\n  # why\n  - b\nother: x\n  - c\n"), "a,b");
        assert_eq!(tags_of("tags:\n  - a\njust text without a colon\n  - b\n"), "a,b");
        // an item is a scalar: quoted, and cut at a trailing comment
        assert_eq!(tags_of("tags:\n  - \"draft #2\"  # note\n  - x\n"), "draft #2,x");
        assert_eq!(tags_of("tags:\n  - 'q'\n  - \"it's\"\n"), "q,it's");
        // the dash needs its space; a tab-indent is as good as any
        assert_eq!(tags_of("tags:\n- flat\n- more\n"), "flat,more");
        assert_eq!(tags_of("tags:\n\t- tabbed\n"), "tabbed");
        assert_eq!(tags_of("tags:\n  -a dash without a space\n  - b\n"), "b");
        // nothing after the colon but a comment; and written twice, the last
        // one wins, as a key written twice does
        assert_eq!(tags_of("tags:   # nothing after the colon\n  - a\n"), "a");
        assert_eq!(tags_of("tags: [inline]\ntags:\n  - later\n"), "later");
        assert_eq!(tags_of("other:\n  - x\ntags:\n  - t\n"), "t");
        assert_eq!(tags_of("tags:\n\nalias: z\n"), "");
    }

    #[test]
    fn a_scalar_is_plain_only_when_plaintly_safe() {
        // the same cases loci.memories.frontmatter_scalar is held to
        assert_eq!(frontmatter_scalar("Deploy policy"), "Deploy policy");
        assert_eq!(frontmatter_scalar("部署策略 v2"), "部署策略 v2");
        assert_eq!(frontmatter_scalar(r#"Say "hi""#), r#"'Say "hi"'"#);
        assert_eq!(frontmatter_scalar("it's fine"), "\"it's fine\"");
        assert_eq!(frontmatter_scalar("Notes on #hashtags"), "\"Notes on #hashtags\"");
        assert_eq!(frontmatter_scalar("true"), "\"true\"");          // would read as a boolean
        assert_eq!(frontmatter_scalar("line one\nline two"), "line one line two");   // one line, always
        assert_eq!(frontmatter_scalar("[draft] plan"), "\"[draft] plan\"");
        assert_eq!(frontmatter_scalar("- item"), "\"- item\"");
        assert_eq!(frontmatter_scalar("both ' and \""), "\"both ' and \\\"\"");
        assert_eq!(frontmatter_scalar("   "), "\"\"");
    }

    #[test]
    fn tags_drop_one_matching_pair_of_quotes_never_just_one_side() {
        // Each tag was trimmed of whatever quote characters sat at its
        // ends, paired or not. A single-quoted tag holding double quotes —
        // how `say "hi"` is written — came back as `say "hi`, its closing
        // quote eaten; `"mismatched'` passed as a quoted value.
        assert_eq!(tags_of(r#"tags: ['say "hi"']"#), r#"say "hi""#);
        assert_eq!(tags_of(r#"tags: ["it's", 'x']"#), "it's,x");
        assert_eq!(tags_of(r#"tags: "mismatched'"#), r#""mismatched'"#);
        assert_eq!(tags_of(r#"tags: ["a", 'b']"#), "a,b");
        // …and what frontmatter_scalar writes reads back as exactly that
        for value in ["Deploy policy", r#"Say "hi""#, "it's fine", "Notes on #hashtags", "true"] {
            let tags = tags_of(&format!("tags: [{}]", frontmatter_scalar(value)));
            assert_eq!(tags, value);
        }
    }

    #[test]
    fn a_tag_is_one_line_with_no_commas_and_at_most_60_characters() {
        assert_eq!(tag_text("a, b"), "a b");
        assert_eq!(tag_text("line\nbreak"), "line break");
        assert_eq!(tag_text("say \"hi\""), "say \"hi\"");
        assert_eq!(tag_text("   "), "");
        assert_eq!(tag_text(&"x".repeat(100)), "x".repeat(60));
    }

    #[cfg(unix)]
    #[test]
    fn chunks_are_counted_by_canonical_path_and_directory_boundary() {
        let dir = std::env::temp_dir().join(format!("loci-under-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let mini = dir.join("mini");
        let sibling = dir.join("minimax-h3-turing");
        for root in [&mini, &sibling] {
            std::fs::create_dir_all(root).unwrap();
            std::fs::write(root.join("a.md"), "body").unwrap();
        }
        std::os::unix::fs::symlink(&mini, dir.join("again")).unwrap();
        let said = |p: &Path| p.to_string_lossy().to_string();
        let per: Vec<(String, usize)> = vec![
            (canonical_spelling(&said(&mini.join("a.md"))), 2),
            (canonical_spelling(&said(&sibling.join("a.md"))), 3),
        ];

        assert_eq!(chunks_under(&per, &said(&mini)), 2, "the sibling's chunks were claimed");
        assert_eq!(chunks_under(&per, &said(&sibling)), 3);
        assert_eq!(chunks_under(&per, &said(&dir)), 5);
        assert_eq!(chunks_under(&per, &said(&mini.join("a.md"))), 2, "a single-file root");
        assert_eq!(chunks_under(&per, &said(&dir.join("again"))), 2, "through a symlink");
        assert_eq!(chunks_under(&per, &said(&dir.join("min"))), 0);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn the_boundary_is_a_directory() {
        assert!(source_under("/notes/a.md", "/notes"));
        assert!(source_under("/notes", "/notes"));
        assert!(source_under("/notes", "/notes/"));
        assert!(source_under("/notes.md", "/"));          // the root directory holds everything
        assert!(!source_under("/notes2/a.md", "/notes"));
        assert!(!source_under("/notes.md", "/notes"));
        assert!(!source_under("notes.md", "/"));          // a relative path is under no absolute root
    }

    #[test]
    fn a_byte_order_mark_is_not_part_of_the_note() {
        // A file saved with a BOM — Windows Notepad's "UTF-8 with BOM" —
        // opens with a mark that is no character of the text. Left in
        // front, the frontmatter block did not open with `---`: the tags
        // went unread and the YAML was indexed as the note's first lines.
        // The Python build reads its notes and its config as `utf-8-sig`.
        let dir = std::env::temp_dir().join(format!("loci-bom-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("a.md"), b"\xEF\xBB\xBF---\ntags: [bom]\n---\n\nbody text here").unwrap();
        let doc = load_one(&dir.join("a.md")).unwrap().unwrap();
        assert_eq!(doc.tags, "bom", "{:?}", doc.body);
        assert!(!doc.body.contains("tags:"), "{:?}", doc.body);
        assert!(doc.body.contains("body text"), "{:?}", doc.body);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_config_saved_with_a_byte_order_mark_is_read() {
        let dir = std::env::temp_dir().join(format!("loci-bom-cfg-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("config.toml");
        std::fs::write(&path, b"\xEF\xBB\xBF[[sources]]\npath = \"/notes\"\n").unwrap();
        let cfg = crate::config::Config::load_from(&path, None).unwrap();
        assert_eq!(cfg.sources[0].path, "/notes");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_trailing_comment_is_not_part_of_a_frontmatter_value() {
        // `tags: [a, b]  # why` — YAML reads the list and stops at the
        // comment. This reader took the comment for part of the value: the
        // brackets then did not close it, and the tags came back as `[a`
        // and `b]  # why`.
        let (fm, _) = parse_frontmatter("---\ntags: [a, b]  # why these\n---\nbody");
        assert_eq!(tags_of(&fm), "a,b", "{fm:?}");
        let (fm, _) = parse_frontmatter("---\ntags: a, b # why\n---\nbody");
        assert_eq!(tags_of(&fm), "a,b", "{fm:?}");

        // a `#` that is part of the value stays: `C#`, a URL fragment, a quoted one
        assert_eq!(strip_yaml_comment("C# notes"), "C# notes");
        assert_eq!(strip_yaml_comment("https://x.io/#anchor"), "https://x.io/#anchor");
        assert_eq!(strip_yaml_comment("\"Draft #2\""), "\"Draft #2\"");
        assert_eq!(strip_yaml_comment("'say #1'  # real comment"), "'say #1'");
        // one that opens the value
        assert_eq!(strip_yaml_comment("# whole value"), "");
    }

    #[test]
    fn hidden_directories_and_os_noise_are_not_documents() {
        // `.trash` is where a deleted note is parked: indexing it back in
        // would resurrect everything ever deleted. `.git` and `.obsidian`
        // are state. `._foo.md` is an AppleDouble sidecar — binary, cut into
        // NUL-laced chunks — and `~$foo.md` Office's owner lock file.
        let dir = std::env::temp_dir().join(format!("loci-hidden-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        for sub in ["", ".trash", ".obsidian", "sub/.git"] {
            std::fs::create_dir_all(dir.join(sub)).unwrap();
        }
        std::fs::write(dir.join("a.md"), "visible").unwrap();
        std::fs::write(dir.join(".trash/gone.md"), "a deleted note").unwrap();
        std::fs::write(dir.join(".obsidian/workspace.md"), "app state").unwrap();
        std::fs::write(dir.join("sub/.git/COMMIT.md"), "repo state").unwrap();
        std::fs::write(dir.join("._a.md"), [0u8, 1, 2, 0x05, 0x16, 7]).unwrap();
        std::fs::write(dir.join("~$a.md"), "owner lock").unwrap();
        // a hidden file at the top is a note like any other (Python's rule cuts directories only)
        std::fs::write(dir.join(".draft.md"), "a hidden note").unwrap();

        let docs = scan_root(&dir);
        let paths: Vec<String> = docs.iter().map(|d| d.path.to_string_lossy().to_string()).collect();
        assert!(paths.iter().any(|p| p.ends_with("/a.md")), "{paths:?}");
        assert!(paths.iter().any(|p| p.ends_with("/.draft.md")), "{paths:?}");
        for not_a_note in ["/.trash/", "/.obsidian/", "/.git/", "/._a.md", "/~$a.md"] {
            assert!(!paths.iter().any(|p| p.contains(not_a_note)), "{not_a_note}: {paths:?}");
        }
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn wikilinks_are_extracted() {
        let links = extract_wikilinks("see [[battery-budget]] and [[decisions|ADR]] x[[a#sec]]");
        assert_eq!(links, ["battery-budget", "decisions", "a"]);
    }

    #[test]
    fn wikilinks_are_the_python_build_s() {
        // Its one regex, `(?<!!)\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]`, read
        // case for case. An Obsidian embed — `![[photo.png]]` — is an asset,
        // not a link, and was one here: the graph had image nodes. One name
        // in two cases is one link, and was two. A bracket inside the
        // target ends it rather than being part of it.
        let all = |body: &str| extract_wikilinks(body);
        assert_eq!(all("see [[battery]] and ![[photo.png]] and [[a|alias]]"), ["battery", "a"]);
        assert_eq!(all("[[ADR]] then [[adr]] then [[Adr]]"), ["ADR"]);
        assert_eq!(all("[[Ä]] then [[ä]]"), ["Ä"]);
        assert_eq!(all("[[#heading only]] [[|alias]] [[]] [[ ]]"), Vec::<String>::new());
        assert_eq!(all("[[a]b]] [[c]]"), ["c"]);
        assert_eq!(all("[[a[[b]] [[c]]"), ["a[[b", "c"]);
        assert_eq!(all("[[ folder/note#Heading ]] [[x|y|z]]"), ["folder/note", "x"]);
        assert_eq!(all("![[a]] [[b]] ![[]] [[c]]"), ["b", "c"]);
        assert_eq!(all("text[[one]]more[[two]]text"), ["one", "two"]);
        assert_eq!(all("[[a\\]]b]] [[c]]"), ["a\\", "c"]);
        assert_eq!(all("[[a]]][[b]]"), ["a", "b"]);
    }

    #[test]
    fn links_are_read_from_the_body_not_the_frontmatter() {
        // They were read from the whole file: a `[[name]]` in the metadata —
        // `related: [[x]]` — made an edge in the graph, where the Python
        // build reads a note's links from its body.
        let dir = std::env::temp_dir().join(format!("loci-links-body-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let md = dir.join("a.md");
        std::fs::write(&md, "---\nrelated: [[from metadata]]\n---\n\nSee [[from the body]].\n").unwrap();
        assert_eq!(load_one(&md).unwrap().unwrap().links, ["from the body"]);
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn an_org_note_is_read_as_the_python_build_reads_it() {
        // It was read raw: one chunk with no section, `#+TITLE` and
        // `#+FILETAGS` indexed as text, an archived note not at all — where
        // the Python build turns the markup into headings and tags first.
        let dir = std::env::temp_dir().join(format!("loci-org-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let org = dir.join("a.org");
        std::fs::write(&org, "#+TITLE: T\n#+FILETAGS: :adr:\n#+AUTHOR: me\n* H\nbody [[inner]]\n** H2\nmore\n").unwrap();
        let doc = load_one(&org).unwrap().unwrap();
        assert_eq!(doc.tags, "adr");
        assert_eq!(doc.body, "\n# T\n\n## H\nbody inner\n### H2\nmore");
        let archived = dir.join("b.org_archive");
        std::fs::write(&archived, "* H\narchived words\n").unwrap();
        assert_eq!(load_one(&archived).unwrap().unwrap().body, "# H\narchived words");
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn load_one_reads_txt_and_skips_unsupported() {
        let dir = std::env::temp_dir().join(format!("loci-load-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let md = dir.join("a.md");
        std::fs::write(&md, "---\ntags: [t]\n---\n\nhello").unwrap();
        let doc = load_one(&md).unwrap().unwrap();
        assert_eq!(doc.tags, "t");
        assert!(doc.body.contains("hello"));

        let bin = dir.join("b.bin");
        std::fs::write(&bin, b"\x00\x01").unwrap();
        assert!(load_one(&bin).unwrap().is_none());
    }

    #[test]
    fn scan_root_is_sorted_and_recursive() {
        let dir = std::env::temp_dir().join(format!("loci-scan-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("sub")).unwrap();
        std::fs::write(dir.join("z.md"), "z").unwrap();
        std::fs::write(dir.join("sub/a.md"), "a").unwrap();
        let docs = scan_root(&dir);
        assert_eq!(docs.len(), 2);
        assert!(docs[0].path.ends_with("sub/a.md") || docs[0].path.ends_with("z.md"));
    }
}
