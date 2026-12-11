//! Org-mode notes, read as the markdown-ish text the Python build makes of
//! them (`loaders._read_org`), line for line: one note is chunked, tagged and
//! linked the same way in either build.
//!
//! `*`-headings become `#`-headings, `#+FILETAGS` becomes frontmatter tags,
//! `#+TITLE` becomes an h1, and a link to the web, `[[url][desc]]`, becomes a
//! markdown link. Everything else passes through — org bodies are already
//! prose.

/// A line as Python's `str.splitlines()` cuts one: at more than a newline —
/// a carriage return, a vertical tab, a form feed, the information
/// separators, NEL and the Unicode line separators. `\r\n` is one break.
fn lines(text: &str) -> Vec<&str> {
    let is_break = |c: char| {
        matches!(c, '\n' | '\r' | '\u{b}' | '\u{c}' | '\u{1c}' | '\u{1d}' | '\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}')
    };
    let mut out = Vec::new();
    let mut start = 0;
    let mut after_cr = false;
    for (i, c) in text.char_indices() {
        if after_cr && c == '\n' {
            // the second half of a CRLF: the break was taken at the CR
            start = i + 1;
        } else if is_break(c) {
            out.push(&text[start..i]);
            start = i + c.len_utf8();
        }
        after_cr = c == '\r';
    }
    if start < text.len() {
        out.push(&text[start..]);
    }
    out
}

/// What Python's `\s` matches in a `str` pattern: Unicode whitespace, and
/// the four information separators with it.
fn is_space(c: char) -> bool {
    c.is_whitespace() || matches!(c, '\u{1c}'..='\u{1f}')
}

/// Whether the note has a title — the Python build's `^#\+TITLE:\s*\S` over
/// the whole text. Its `\s` crosses line breaks, so a blank `#+TITLE:`
/// followed by any text at all counts, and the headings sit a level lower.
fn has_title(text: &str) -> bool {
    let bytes = text.as_bytes();
    text.match_indices("#+TITLE:")
        .filter(|(i, _)| *i == 0 || bytes[i - 1] == b'\n')
        .any(|(i, _)| !text[i + "#+TITLE:".len()..].trim_start_matches(is_space).is_empty())
}

/// The text after `#+TITLE:`, trimmed; `None` for any other line.
fn title_of(line: &str) -> Option<&str> {
    line.strip_prefix("#+TITLE:")
        .map(|rest| rest.trim_start_matches(is_space).trim_matches(is_space))
}

/// The tags of a `#+FILETAGS:` line — `:adr:` or `adr:system` — as the
/// Python build's `^#\+FILETAGS:\s*:?(.*?)\s*:?$` reads them.
fn filetags_of(line: &str) -> Option<Vec<&str>> {
    let rest = line.strip_prefix("#+FILETAGS:")?.trim_start_matches(is_space);
    let rest = rest.strip_prefix(':').unwrap_or(rest);
    // `\s*:?$`: trailing whitespace, then at most one colon — so a colon at
    // the end takes the whitespace before it with it
    let taken = rest.trim_end_matches(is_space);
    let taken = taken.strip_suffix(':').map_or(taken, |t| t.trim_end_matches(is_space));
    Some(taken.split(':').filter(|t| !t.is_empty()).collect())
}

/// Any other `#+KEYWORD:` — uppercase and underscore only, as the Python
/// build's regex has it — is dropped, `#+BEGIN_SRC` and `#+AUTHOR` included.
fn is_other_keyword(line: &str) -> bool {
    let Some(rest) = line.strip_prefix("#+") else { return false };
    let keyword: String = rest.chars().take_while(|c| c.is_ascii_uppercase() || *c == '_').collect();
    !keyword.is_empty() && rest.starts_with(&format!("{keyword}:"))
}

/// `* Heading`, `** Deeper`: the stars and the heading's text.
fn heading(line: &str) -> Option<(usize, &str)> {
    let stars = line.chars().take_while(|c| *c == '*').count();
    if stars == 0 {
        return None;
    }
    let rest = &line[stars..];
    let cut = rest.chars().take_while(|c| is_space(*c)).map(char::len_utf8).sum::<usize>();
    (cut > 0).then(|| (stars, &rest[cut..]))
}

/// Org's other bullet: `+ item`, under whatever indentation.
fn plus_item(line: &str) -> Option<(&str, &str)> {
    let indent = line.chars().take_while(|c| is_space(*c)).map(char::len_utf8).sum::<usize>();
    let rest = line[indent..].strip_prefix('+')?;
    let cut = rest.chars().take_while(|c| is_space(*c)).map(char::len_utf8).sum::<usize>();
    (cut > 0).then(|| (&line[..indent], &rest[cut..]))
}

/// Org links as the Python build's `\[\[([^\]]+)\](?:\[([^\]]*)\]\])?`
/// rewrites them: to the web a markdown link, `[desc](url)`; from note to
/// note the text alone — an org note's own links are not wikilinks.
fn links(line: &str) -> String {
    let mut out = String::new();
    // what is not written yet starts here; the search for `[[` goes on here
    let (mut from, mut at) = (0, 0);
    while let Some(found) = line[at..].find("[[") {
        let open = at + found;
        // no match here: tried again from the next byte, as the regex engine does
        at = open + 1;
        if let Some((replacement, end)) = link_at(line, open) {
            out.push_str(&line[from..open]);
            out.push_str(&replacement);
            from = end;
            at = end;
        }
    }
    out.push_str(&line[from..]);
    out
}

/// The link that opens at `open`, with where it ends — the regex's: a
/// target of one or more characters up to the first `]`, then an optional
/// `[desc]`, then `]]`.
fn link_at(line: &str, open: usize) -> Option<(String, usize)> {
    let close = line[open + 2..].find(']').filter(|c| *c > 0)?;
    let target = &line[open + 2..open + 2 + close];
    let after = open + 2 + close + 1;
    let (desc, end) = match line[after..].strip_prefix('[') {
        // `[[target][desc]]`
        Some(rest) => {
            let i = rest.find(']')?;
            (Some(&rest[..i]), after + 1 + i + 1)
        }
        // `[[target]]`
        None => (None, after),
    };
    line[end..].starts_with(']').then(|| {
        let shown = desc.filter(|d| !d.is_empty()).unwrap_or(target);
        let text = if target.contains("://") || target.starts_with("mailto:") {
            format!("[{shown}]({target})")
        } else {
            shown.to_string()
        };
        (text, end + 1)
    })
}

/// An org note as the markdown-ish text the Python build reads it as.
pub fn to_markdown(text: &str) -> String {
    let lines = lines(text);
    // org semantics: #+TITLE is the document title and `*` sections nest
    // under it — so where there is one, headings sit a level lower
    let has_title = has_title(text);
    let mut frontmatter: Vec<String> = Vec::new();
    let mut title = String::new();
    let mut out: Vec<String> = Vec::new();
    for line in lines {
        if let Some(t) = title_of(line) {
            title = t.to_string();
        } else if let Some(tags) = filetags_of(line) {
            if !tags.is_empty() {
                frontmatter.push(format!("tags: [{}]", tags.join(", ")));
            }
        } else if is_other_keyword(line) {
            // dropped
        } else if let Some((stars, text)) = heading(line) {
            let level = (stars + usize::from(has_title)).min(6);
            out.push(format!("{} {}", "#".repeat(level), text.trim_matches(is_space)));
        } else if let Some((indent, item)) = plus_item(line) {
            out.push(format!("{indent}- {item}"));
        } else {
            out.push(links(line));
        }
    }
    let mut body = out.join("\n");
    if !title.is_empty() {
        body = format!("# {title}\n\n{body}");
    }
    if !frontmatter.is_empty() {
        body = format!("---\n{}\n---\n\n{}", frontmatter.join("\n"), body);
    }
    body
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_org_note_reads_as_its_markdown() {
        let org = concat!(
            "#+TITLE: Org note\n#+FILETAGS: :adr:\n#+AUTHOR: me\n* Heading one\n",
            "body [[https://example.com][site]] and [[inner]]\n** Sub\n+ item\n"
        );
        assert_eq!(
            to_markdown(org),
            "---\ntags: [adr]\n---\n\n# Org note\n\n## Heading one\n\
             body [site](https://example.com) and inner\n### Sub\n- item"
        );
    }

    #[test]
    fn a_blank_title_still_lowers_the_headings() {
        // The regex's `\s` crosses line breaks: `#+TITLE:` with nothing on
        // it, then any text at all, reads as a title being there — so the
        // headings sit a level lower, with no h1 written
        assert_eq!(to_markdown("#+TITLE:   \n* H\n"), "## H");
    }

    #[test]
    fn without_a_title_headings_keep_their_level() {
        assert_eq!(to_markdown("* One\n** Two\n******* Seven\n*nospace\n"), "# One\n## Two\n###### Seven\n*nospace");
    }

    #[test]
    fn lines_break_where_python_s_does() {
        assert_eq!(lines("a\r\nb"), ["a", "b"]);
        assert_eq!(lines("a\rb\r\rc"), ["a", "b", "", "c"]);
        assert_eq!(lines("a\u{2028}b\u{1c}"), ["a", "b"]);       // a trailing break ends no line
        assert!(lines("").is_empty());
    }
}
