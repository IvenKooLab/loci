//! Chunking: split markdown along headings, keep fenced code intact, fall back
//! to a sliding window for oversized prose. Every chunk carries a heading
//! breadcrumb so a citation points at a section, not just a file.
//!
//! Ported from the Python implementation with the same semantics: a heading
//! inside a fenced block is code, not a heading; a block that fits stays whole;
//! a tiny tail window is merged into its neighbour rather than dropped.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Chunk {
    pub text: String,
    pub section: String,
}

#[derive(Debug, Clone, Copy)]
pub struct ChunkParams {
    pub size: usize,
    pub overlap: usize,
}

impl Default for ChunkParams {
    fn default() -> Self {
        Self { size: 800, overlap: 100 }
    }
}

/// A fence opening: delimiter character and run length (e.g. '`' × 4).
#[derive(Clone, Copy, PartialEq)]
struct Fence {
    ch: char,
    len: usize,
}

/// The fence state after this line, per CommonMark — the same rules as the
/// Python chunker (loci #25/#26). A fence opens on 3+ backticks (info string
/// without backticks) or 3+ tildes, indented at most three spaces; it closes
/// only on a run of the same character, at least as long, with nothing but
/// trailing spaces or tabs after it. A naive toggle on any ``` line lets an
/// inner triple-backtick example close an outer four-backtick fence, and the
/// example's literal '# heading' lines then hijack the breadcrumb.
fn fence_after(line: &str, fence: Option<Fence>) -> Option<Fence> {
    let indent = line.chars().take_while(|&c| c == ' ').count();
    let marker = if indent <= 3 {
        let rest = &line[indent..];
        match rest.chars().next() {
            Some(c) if c == '`' || c == '~' => {
                let len = rest.chars().take_while(|&x| x == c).count();
                if len >= 3 {
                    Some((Fence { ch: c, len }, &rest[len..]))
                } else {
                    None
                }
            }
            _ => None,
        }
    } else {
        None
    };
    match (fence, marker) {
        // a matching, long-enough run with an empty info string closes
        (Some(open), Some((m, info)))
            if m.ch == open.ch
                && m.len >= open.len
                && info.trim_matches(|c| c == ' ' || c == '\t').is_empty() =>
        {
            None
        }
        // inside a fence, any other fence-like line is just content
        (Some(open), _) => Some(open),
        // outside, a backtick fence must not carry backticks in its info string
        (None, Some((m, info))) if m.ch == '~' || !info.contains('`') => Some(m),
        (None, _) => None,
    }
}

/// A heading snapshot becomes the breadcrumb: "Install > Prerequisites".
fn heading(line: &str) -> Option<(usize, String)> {
    let hashes = line.chars().take_while(|c| *c == '#').count();
    if !(1..=6).contains(&hashes) {
        return None;
    }
    let rest = &line[hashes..];
    if !rest.starts_with(' ') && !rest.starts_with('\t') {
        return None;
    }
    Some((hashes, rest.trim().to_string()))
}

/// (breadcrumb, block) pairs; each block keeps its heading line.
fn blocks_with_breadcrumbs(text: &str) -> Vec<(String, String)> {
    let mut out = Vec::new();
    let mut stack: Vec<(usize, String)> = Vec::new();
    let mut lines: Vec<&str> = Vec::new();
    let mut fence: Option<Fence> = None;

    let crumb = |stack: &Vec<(usize, String)>| -> String {
        let mut levels: Vec<usize> = stack.iter().map(|(l, _)| *l).collect();
        levels.sort_unstable();
        levels
            .iter()
            .filter_map(|lvl| stack.iter().find(|(l, _)| l == lvl).map(|(_, t)| t.clone()))
            .collect::<Vec<_>>()
            .join(" > ")
    };

    let flush = |lines: &mut Vec<&str>, out: &mut Vec<(String, String)>, crumb: &str| {
        if !lines.is_empty() {
            let joined = lines.join("\n");
            if !joined.trim().is_empty() {
                out.push((crumb.to_string(), joined));
            }
            lines.clear();
        }
    };

    for line in text.lines() {
        let next = fence_after(line, fence);
        if next != fence {
            fence = next;
            lines.push(line);
            continue;
        }
        match fence.is_none().then(|| heading(line)).flatten() {
            None => lines.push(line),
            Some((level, title)) => {
                flush(&mut lines, &mut out, &crumb(&stack));
                stack.retain(|(l, _)| *l < level);
                stack.push((level, title));
                lines.push(line);
            }
        }
    }
    flush(&mut lines, &mut out, &crumb(&stack));
    out
}

/// Split a block into (segment, is_code). An unclosed fence treats the rest of
/// the block as code, which is the safe default.
fn split_around_code(block: &str) -> Vec<(String, bool)> {
    let mut segments = Vec::new();
    let mut prose: Vec<&str> = Vec::new();
    let mut code: Vec<&str> = Vec::new();
    let mut fence: Option<Fence> = None;

    for line in block.lines() {
        let next = fence_after(line, fence);
        if next != fence {
            if fence.is_some() {
                code.push(line);
                segments.push((code.join("\n"), true));
                code.clear();
                fence = None;
            } else {
                if !prose.join("\n").trim().is_empty() {
                    segments.push((prose.join("\n"), false));
                }
                prose.clear();
                fence = next;
                code.push(line);
            }
        } else if fence.is_some() {
            code.push(line);
        } else {
            prose.push(line);
        }
    }
    if fence.is_some() {
        segments.push((code.join("\n"), true));
    } else if !prose.join("\n").trim().is_empty() {
        segments.push((prose.join("\n"), false));
    }
    segments
}

fn sliding_window(text: &str, size: usize, overlap: usize) -> Vec<String> {
    let step = size.saturating_sub(overlap).max(1);
    let chars: Vec<char> = text.chars().collect();
    let mut out = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        let end = (i + size).min(chars.len());
        out.push(chars[i..end].iter().collect());
        i += step;
    }
    out
}

pub fn split_markdown(text: &str, params: ChunkParams) -> Vec<Chunk> {
    let ChunkParams { size, overlap } = params;
    // Clamped here, not only where the config is read: per-source overrides
    // call this directly, and `overlap >= size` (or a size below 1) is a
    // step of under one character — near-identical chunks indexed over and
    // over (overlap=99/size=100 over 80k chars made 79,998 of them), while a
    // size of 0 cut nothing at all and the file was never indexed.
    let size = size.max(1);
    let overlap = overlap.min(size / 2);
    let mut out: Vec<Chunk> = Vec::new();

    for (crumb, block) in blocks_with_breadcrumbs(text) {
        let block = block.trim().to_string();
        if block.is_empty() {
            continue;
        }
        if block.chars().count() <= size {
            out.push(Chunk { text: block, section: crumb });
            continue;
        }
        for (seg, is_code) in split_around_code(&block) {
            let seg = seg.trim().to_string();
            if seg.is_empty() {
                continue;
            }
            if is_code || seg.chars().count() <= size {
                out.push(Chunk { text: seg, section: crumb.clone() });
            } else {
                let mut pieces = sliding_window(&seg, size, overlap);
                if pieces.len() > 1 && pieces.last().map(|p| p.chars().count()).unwrap_or(0) < 30 {
                    if let Some(tail) = pieces.pop() {
                        if let Some(last) = pieces.last_mut() {
                            last.push_str(&tail);
                        }
                    }
                }
                out.extend(pieces.into_iter().map(|text| Chunk {
                    text,
                    section: crumb.clone(),
                }));
            }
        }
    }
    out.retain(|c| !c.text.trim().is_empty());
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn breadcrumbs_nest_by_level() {
        let md = "# Top\n\nintro\n\n## Sub\n\nbody\n";
        let chunks = split_markdown(md, ChunkParams::default());
        let sections: Vec<&str> = chunks.iter().map(|c| c.section.as_str()).collect();
        assert!(sections.contains(&"Top"));
        assert!(sections.contains(&"Top > Sub"));
    }

    #[test]
    fn heading_inside_fence_is_code() {
        let md = "# Real\n\n```\n# not a heading\n```\n";
        let chunks = split_markdown(md, ChunkParams::default());
        assert!(chunks.iter().all(|c| c.section == "Real"));
    }

    #[test]
    fn nested_example_keeps_its_literal_heading_as_code() {
        let md = "# Guide\n\n````markdown\n```python\n# literal heading\n```\npayload\n````\n\n## Next\nfinish\n";
        let chunks = split_markdown(md, ChunkParams::default());
        let sections: Vec<&str> = chunks.iter().map(|c| c.section.as_str()).collect();
        assert!(sections.contains(&"Guide"));
        assert!(sections.contains(&"Guide > Next"));
        assert!(!sections.iter().any(|s| s.contains("literal heading")));
    }

    #[test]
    fn tilde_fence_wraps_inner_backtick_example() {
        let md = "# Guide\n\n~~~markdown\n```python\n# literal heading\n```\npayload\n~~~\n\n## Next\nfinish\n";
        let chunks = split_markdown(md, ChunkParams::default());
        let sections: Vec<&str> = chunks.iter().map(|c| c.section.as_str()).collect();
        assert!(sections.contains(&"Guide"));
        assert!(sections.contains(&"Guide > Next"));
        assert!(!sections.iter().any(|s| s.contains("literal heading")));
    }

    #[test]
    fn unclosed_fence_treats_rest_as_code() {
        let md = "# Guide\n\n````markdown\n```\n# literal heading\npayload\n";
        let chunks = split_markdown(md, ChunkParams::default());
        assert!(chunks.iter().all(|c| c.section == "Guide"));
    }

    #[test]
    fn backticks_in_info_string_do_not_open_a_fence() {
        let md = "# Guide\n```invalid`info\n## Real\nbody\n";
        let chunks = split_markdown(md, ChunkParams::default());
        let sections: Vec<&str> = chunks.iter().map(|c| c.section.as_str()).collect();
        assert!(sections.contains(&"Guide"));
        assert!(sections.contains(&"Guide > Real"));
    }

    #[test]
    fn short_close_run_does_not_end_longer_fence() {
        let md = "# Guide\n\n````\n~~~\n# literal heading\n````\n\n## Next\nfinish\n";
        let chunks = split_markdown(md, ChunkParams::default());
        let sections: Vec<&str> = chunks.iter().map(|c| c.section.as_str()).collect();
        assert!(sections.contains(&"Guide"));
        assert!(sections.contains(&"Guide > Next"));
        assert!(!sections.iter().any(|s| s.contains("literal heading")));
    }

    #[test]
    fn short_blocks_survive_whole() {
        let chunks = split_markdown("# A\n\ntiny", ChunkParams::default());
        assert!(chunks.iter().any(|c| c.text.contains("tiny")));
    }

    #[test]
    fn long_prose_is_windowed_and_tiny_tail_merged() {
        let body = "x".repeat(250);
        let chunks = split_markdown(
            &body,
            ChunkParams { size: 100, overlap: 10 },
        );
        assert!(chunks.len() >= 3);
        assert!(chunks.iter().all(|c| c.text.chars().count() <= 110));
    }

    #[test]
    fn code_fence_is_never_cut_mid_block() {
        let code = format!("```\n{}\n```", "y".repeat(300));
        let md = format!("# A\n\n{code}\n");
        let chunks = split_markdown(&md, ChunkParams { size: 50, overlap: 5 });
        assert!(chunks.iter().any(|c| c.text.contains("yyy") && c.text.starts_with("```")));
    }

    #[test]
    fn empty_input_yields_nothing() {
        assert!(split_markdown("", ChunkParams::default()).is_empty());
        assert!(split_markdown("   \n\n  ", ChunkParams::default()).is_empty());
    }

    #[test]
    fn an_overlap_as_large_as_the_size_does_not_make_a_chunk_per_character() {
        // overlap=99/size=100 is a step of one character: an 80k-char corpus
        // became ~80k near-identical chunks — index size and embedding bill
        // explode. And a size below 1 cut nothing: the file was never
        // indexed, quietly. The Python chunker clamps both where it splits
        // (per-source overrides call it directly); this one did not.
        let text = "word ".repeat(16_000);
        let chunks = split_markdown(&text, ChunkParams { size: 100, overlap: 99 });
        assert!((1500..2000).contains(&chunks.len()), "{} chunks", chunks.len());
        assert!(chunks.iter().all(|c| c.text.chars().count() <= 130));

        // A size below 1 cut nothing at all — the file was never indexed. It
        // is one character now, as in the Python chunker: not a useful index,
        // but the text is in it.
        let chunks = split_markdown("a short note", ChunkParams { size: 0, overlap: 100 });
        assert!(chunks.iter().all(|c| !c.text.trim().is_empty()), "{chunks:?}");
        let covered: String = chunks.iter().map(|c| c.text.as_str()).collect();
        assert_eq!(covered.replace(' ', ""), "ashortnote", "{chunks:?}");

        let chunks = split_markdown("a short note", ChunkParams { size: 50, overlap: 800 });
        assert_eq!(chunks.len(), 1, "{chunks:?}");
    }
}
