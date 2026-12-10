//! Names of the files loci makes from user input — a memory note's, an
//! upload's, a harness digest's — made the way the Python build makes them,
//! so that one instance reads the same in either build.

/// The title's slug, the way `loci.memories.slugify` makes it: a run of
/// anything but letters, digits, `_` and `-` is one `-`, the letters of every
/// script stay (`架构决策` used to come out as nothing), 48 characters at
/// most — else "memory".
pub fn slugify(text: &str) -> String {
    let mut slug = String::new();
    let mut pending_dash = false;
    for c in text.trim().chars() {
        if c.is_alphanumeric() || c == '_' || c == '-' {
            if pending_dash {
                slug.push('-');
            }
            pending_dash = false;
            slug.push(c);
        } else {
            pending_dash = true;
        }
    }
    let slug: String = slug.trim_matches('-').to_lowercase().chars().take(48).collect();
    if slug.is_empty() { "memory".into() } else { slug }
}

/// Would Windows address a file called `name` as a device? With any
/// extension, in its superscript spellings, and with the spaces before the
/// dot that Windows drops.
pub fn is_device_stem(name: &str) -> bool {
    let stem = name.split('.').next().unwrap_or("").trim_end_matches(' ');
    let folded = stem.to_lowercase();
    let after = |prefix: &str| folded.strip_prefix(prefix).filter(|rest| !rest.is_empty());
    matches!(folded.as_str(), "con" | "prn" | "aux" | "nul" | "conin$" | "conout$")
        || ["com", "lpt"].iter().any(|prefix| {
            matches!(after(prefix), Some("1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" | "¹" | "²" | "³"))
        })
}

/// `name` — one bare path segment — made creatable on Windows, as
/// `loci.fsutil.device_safe` makes it: a `+` goes into a stem that names a
/// device. It is a character no slug contains, so no other name can be made
/// into the same file.
pub fn device_safe(name: &str) -> String {
    let (stem, tail) = match name.split_once('.') {
        Some((stem, rest)) => (stem, format!(".{rest}")),
        None => (name, String::new()),
    };
    if is_device_stem(stem) { format!("{stem}+{tail}") } else { name.to_string() }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_slug_is_the_python_build_s() {
        assert_eq!(slugify("Claude Code"), "claude-code");
        assert_eq!(slugify("a  b---c..d"), "a-b---c-d");
        assert_eq!(slugify("  ZCode  "), "zcode");
        assert_eq!(slugify("架构决策"), "架构决策");
        assert_eq!(slugify("---"), "memory");
        assert_eq!(slugify(""), "memory");
        assert_eq!(slugify(&format!("{} tail", "x".repeat(60))), "x".repeat(48));
    }

    #[test]
    fn a_device_stem_gets_a_plus_and_nothing_else_changes() {
        // the stem is matched without regard to case, and kept as written
        assert_eq!(device_safe("con"), "con+");
        assert_eq!(device_safe("con.md"), "con+.md");
        assert_eq!(device_safe("COM¹.md"), "COM¹+.md");
        assert_eq!(device_safe("claude-code.md"), "claude-code.md");
        assert_eq!(device_safe("conin.md"), "conin.md");
    }
}
