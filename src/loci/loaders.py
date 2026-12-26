"""Document loading: recursively scan directories for .md/.markdown/.txt (and .pdf when
the optional pypdf package is installed), peel off Obsidian-style YAML
frontmatter (tags/aliases subset), collect [[wikilinks]], and expand chat-log
exports (ChatGPT / Claude `conversations.json`) into per-conversation docs.
.html/.htm files are read with the stdlib html.parser — no extra dependency."""
from __future__ import annotations

import contextlib as _contextlib
import hashlib
import os
import sys
import re
import threading
from html.parser import HTMLParser
from pathlib import Path

from loci.chatlog import CHATLOG_NAMES, parse_chatlog

try:
    from pypdf import PdfReader
    HAS_PDF = True
except ImportError:
    HAS_PDF = False

try:
    import pymupdf4llm
    HAS_PDF_TABLES = True
except ImportError:
    HAS_PDF_TABLES = False

try:
    import docx as _docx  # python-docx
    HAS_DOCX = True
except ImportError:
    HAS_DOCX = False

try:
    from rapidocr_onnxruntime import RapidOCR as _RapidOCR  # noqa: F401
    HAS_OCR = True
except ImportError:
    HAS_OCR = False

_ocr_engine = None  # lazy singleton (model load is ~1s)

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tiff"}

# `.markdown` is Markdown's other name — GitHub's, pandoc's, several editors'
# default. Left out, a note named that way was never indexed and nothing said
# so, while `governance` counted it as a note and the native build reads it.
SUFFIXES = {".md", ".markdown", ".txt"}
HTML_SUFFIXES = {".html", ".htm"}
ORG_SUFFIXES = {".org", ".org_archive"}
_WIKILINK = re.compile(r"(?<!!)\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]")
_ORG_LINK = re.compile(r"\[\[([^\]]+)\](?:\[([^\]]*)\])?\]")


def _read_org(text: str) -> str:
    """Convert org-mode markup to markdown-ish text.

    `*`-headings become `#`-headings, #+FILETAGS becomes YAML frontmatter tags
    (so tags_of() picks them up), #+TITLE becomes an h1, and org links
    [[url][desc]] / [[url]] become markdown links. Everything else passes
    through untouched — org bodies are already plain prose."""
    frontmatter: list[str] = []
    title = ""
    lines: list[str] = []
    # org semantics: #+TITLE is the document title and `*` sections nest under
    # it — so when a title exists, headings shift down one level to keep the
    # hierarchy faithful (TITLE→h1, `*`→h2, `**`→h3).
    has_title = bool(re.search(r"^#\+TITLE:\s*\S", text, re.MULTILINE))
    for line in text.splitlines():
        m = re.match(r"^#\+TITLE:\s*(.*)$", line)
        if m:
            title = m.group(1).strip()
            continue
        m = re.match(r"^#\+FILETAGS:\s*:?(.*?)\s*:?$", line)
        if m:
            tags = [t for t in m.group(1).split(":") if t]
            if tags:
                frontmatter.append("tags: [" + ", ".join(tags) + "]")
            continue
        if re.match(r"^#\+[A-Z_]+:", line):     # other #+KEYWORDS: drop
            continue
        m = re.match(r"^(\*+)\s+(.*)$", line)
        if m:
            level = min(len(m.group(1)) + (1 if has_title else 0), 6)
            lines.append("#" * level + " " + m.group(2).strip())
            continue
        m = re.match(r"^(\s*)\+\s+(.*)$", line)  # org's alternate "+ " bullet
        if m:
            lines.append(m.group(1) + "- " + m.group(2))
            continue
        lines.append(_ORG_LINK.sub(
            lambda lm: f"[{lm.group(2) or lm.group(1)}]({lm.group(1)})"
            if "://" in lm.group(1) or lm.group(1).startswith("mailto:")
            else (lm.group(2) or lm.group(1)),  # internal links: keep the text
            line))
    body = "\n".join(lines)
    if title:
        body = f"# {title}\n\n{body}"
    if frontmatter:
        body = "---\n" + "\n".join(frontmatter) + "\n---\n\n" + body
    return body


def extract_wikilinks(body: str) -> str:
    """Collect [[wikilink]] targets as a comma-joined string (deduplicated).
    Obsidian embeds (![[...]]) are assets, not links — excluded."""
    seen: list[str] = []
    for m in _WIKILINK.finditer(body):
        target = m.group(1).strip()
        if target and target.lower() not in (t.lower() for t in seen):
            seen.append(target)
    return ",".join(seen)


def file_hash(content: str) -> str:
    return hashlib.sha1(content.encode("utf-8")).hexdigest()


def strip_yaml_comment(value: str) -> str:
    """Drop a trailing YAML comment: a `#` that opens the value or follows
    whitespace, outside quotes. `title: C# notes` and a URL fragment are not
    comments and stay.

    The comment used to become part of the value — the very format shown in
    supersede's docstring (`supersedes: use-staging   # a note stem`) never
    matched its target."""
    quote = None
    for i, ch in enumerate(value):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or value[i - 1].isspace()):
            return value[:i].rstrip()
    return value


def unquote(value: str) -> str:
    """Remove one matching pair of surrounding quotes — never just one side.

    `str.strip("\\"'")` strips whatever quote characters sit at the ends,
    paired or not: `Say "hi"` came back as `Say "hi` (its closing quote
    eaten) and `"mismatched'` passed as a quoted value."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        # Undo the escapes emitted by frontmatter_scalar. Leave literal
        # backslashes in hand-written paths (e.g. C:\notes) alone.
        if value[0] == '"':
            return re.sub(r'\\(["\\])', r'\1', value[1:-1])
        return value[1:-1]
    return value


def parse_frontmatter(content: str) -> tuple[dict, str]:
    """Parse a minimal YAML subset from leading --- fences: scalars and lists.
    Returns ({meta}, body); malformed fences are left in the body untouched."""
    if not content.startswith("---"):
        return {}, content
    lines = content.splitlines()
    if lines[0].strip() != "---":
        return {}, content
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, content
    meta: dict = {}
    current_list: str | None = None
    for line in lines[1:end]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):   # blank or whole-line comment
            continue
        if stripped.startswith("- ") and current_list:
            meta[current_list].append(unquote(strip_yaml_comment(stripped[2:].strip())))
            continue
        if ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        key, value = key.strip(), strip_yaml_comment(value.strip())
        current_list = None
        if not value:
            meta[key] = []
            current_list = key
        elif value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            meta[key] = [unquote(strip_yaml_comment(v.strip())) for v in inner.split(",")] if inner else []
        else:
            meta[key] = unquote(value)
    return meta, "\n".join(lines[end + 1:])


def tags_of(meta: dict) -> str:
    """Normalize the frontmatter `tags` key (list or string) to a comma-joined string."""
    raw = meta.get("tags", [])
    if isinstance(raw, str):
        items = [t.strip() for t in raw.split(",")]
    else:
        items = [str(t).strip() for t in raw]
    return ",".join(t for t in items if t)


class _HTMLToText(HTMLParser):
    """Extract readable blocks from HTML into markdown-ish text.

    Headings become `#`-prefixed lines, <li> becomes `- `, paragraph-level
    tags flush the inline buffer into blank-line-separated blocks. Script/
    style content is skipped entirely."""
    BLOCKS = {"p", "div", "section", "article", "aside", "blockquote", "pre",
              "table", "tr", "header", "footer", "nav", "figure", "figcaption",
              "main", "ul", "ol", "dl", "dd", "dt", "hr"}
    HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
    SKIP = {"script", "style", "noscript", "template", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._buf: list[str] = []
        self._pending = ""      # prefix queued by the opening tag, spent on flush
        self._skip_depth = 0
        self._title: list[str] = []
        self._in_title = False

    def _flush(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        prefix, self._pending = self._pending, ""
        self._buf.clear()
        if text:
            self.parts.append(prefix + text)

    def handle_starttag(self, tag, attrs):
        if self._skip_depth:
            if tag in self.SKIP:
                self._skip_depth += 1
            return
        if tag in self.SKIP:
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self.HEADINGS:
            self._flush()
            self._pending = "#" * int(tag[1]) + " "
        elif tag == "li":
            self._flush()
            self._pending = "- "
        elif tag == "br":
            self._buf.append(" ")
        elif tag in self.BLOCKS:
            self._flush()

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._in_title = False
        elif tag in self.HEADINGS or tag in self.BLOCKS or tag == "li":
            self._flush()

    def handle_data(self, data):
        if self._skip_depth:
            return
        if self._in_title:
            self._title.append(data)
        else:
            self._buf.append(data)

    def to_text(self) -> str:
        self._flush()
        title = re.sub(r"\s+", " ", "".join(self._title)).strip()
        # <title> is often site chrome; only surface it when the body has no
        # headings of its own to anchor the chunk hierarchy.
        if title and not any(p.startswith("#") for p in self.parts):
            parts = [f"# {title}"] + self.parts
        else:
            parts = self.parts
        return "\n\n".join(parts)


def _read_html(p: Path) -> str | None:
    raw = p.read_bytes()
    encoding = "utf-8"
    m = re.search(rb'charset=["\']?([\w-]+)', raw[:2048], re.IGNORECASE)
    if m:
        encoding = m.group(1).decode("ascii", errors="ignore")
    try:
        # utf-8-sig: a BOM at the top of a saved page is not text
        text = raw.decode("utf-8-sig" if encoding.lower().replace("-", "") == "utf8"
                           else encoding)
    except (UnicodeDecodeError, LookupError):
        try:  # common for Chinese exports without a meta charset
            text = raw.decode("gb18030")
        except UnicodeDecodeError:
            print(f"[warn] html undecodable, skipping: {p.name}")
            return None
    parser = _HTMLToText()
    try:
        parser.feed(text)
    except Exception as e:
        print(f"[warn] html unreadable, skipping: {p.name} ({e})")
        return None
    return parser.to_text()


def _read_text(p: Path) -> str | None:
    """Read a document as text/markdown; returns None when it can't be handled."""
    suffix = p.suffix.lower()
    if suffix in SUFFIXES:
        try:
            return p.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            print(f"[warn] not UTF-8, skipping: {p.name}")
            return None
    if suffix in IMAGE_SUFFIXES:
        return _ocr_image(p)          # needs the [ocr] extra; silent skip otherwise
    if suffix in ORG_SUFFIXES:
        try:
            return _read_org(p.read_text(encoding="utf-8-sig"))
        except UnicodeDecodeError:
            print(f"[warn] not UTF-8, skipping: {p.name}")
            return None
    if suffix in HTML_SUFFIXES:
        return _read_html(p)
    if suffix == ".pdf":
        if HAS_PDF_TABLES:
            try:
                # markdown output: headings, lists, and tables as pipe rows;
                # pymupdf4llm OCRs near-empty pages through rapidocr, whose
                # tesseract probe is what _tolerant_child_output guards
                with _tolerant_child_output():
                    return pymupdf4llm.to_markdown(str(p))
            except Exception as e:
                print(f"[warn] pdf table extraction failed, falling back: {p.name} ({e})")
        if HAS_PDF:
            try:
                reader = PdfReader(str(p))
                return "\n\n".join((page.extract_text() or "") for page in reader.pages)
            except Exception as e:
                print(f"[warn] pdf unreadable, skipping: {p.name} ({e})")
                return None
        return None  # no pdf extra installed; `doctor` mentions it
    if suffix == ".docx":
        if not HAS_DOCX:
            return None  # silently skip; `doctor` mentions the optional extra
        try:
            document = _docx.Document(str(p))
            parts = [para.text for para in document.paragraphs if para.text.strip()]
            for table in document.tables:
                for row in table.rows:
                    cells = [c.text.strip() for c in row.cells]
                    if any(cells):
                        parts.append(" | ".join(cells))
            return "\n\n".join(parts)
        except Exception as e:
            salvaged = _docx_salvage(p)
            if salvaged:
                print(f"[warn] docx damaged ({e}) — salvaged raw text from {p.name}")
                return salvaged
            print(f"[warn] docx unreadable, skipping: {p.name} ({e})")
            return None
    return None


def _docx_salvage(p: Path) -> str | None:
    """Fallback when python-docx rejects the file. Real-world case: files
    transferred through messaging apps arrive with a broken CRC on some zip
    member (fontTable.xml …) while word/document.xml itself is intact — read
    the main part raw and pull paragraph text by regex. Table layout isn't
    reconstructed (no column separators), but no text is lost."""
    import re
    import zipfile
    from html import unescape
    try:
        with zipfile.ZipFile(p) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except Exception:
        return None
    texts = []
    for para in xml.split("</w:p>"):
        text = unescape("".join(
            re.findall(r"<w:t[^>]*>([^<]*)</w:t>", para))).strip()
        if text:
            texts.append(text)
    return "\n\n".join(texts) or None


# Suffixes a single-file ingest may accept. Mirrors scan_sources' gate so a
# file uploaded through the console behaves exactly like one already on disk.
def is_supported(path: Path) -> bool:
    suffix = path.suffix.lower()
    return (suffix in SUFFIXES or suffix in (".pdf", ".docx")
            or suffix in HTML_SUFFIXES or suffix in ORG_SUFFIXES
            or (HAS_OCR and suffix in IMAGE_SUFFIXES))


def load_one(path: Path, chunk_size: int, chunk_overlap: int) -> dict | None:
    """Load + parse a single file into the doc dict `scan_sources` produces.

    Returns None when the format needs an extra that is not installed, or the
    file yields no text — the caller turns that into a 400 rather than a
    silently empty index entry.
    """
    p = Path(path).expanduser()
    if not p.is_file() or not is_supported(p):
        return None
    text = _read_text(p)
    if text is None or not text.strip():
        return None
    meta, body = parse_frontmatter(text)
    if not body.strip():
        return None
    return {"path": str(p.resolve()), "content": body, "hash": file_hash(text),
            "tags": tags_of(meta), "links": extract_wikilinks(body),
            "mtime": p.stat().st_mtime,
            "chunk_size": chunk_size, "chunk_overlap": chunk_overlap}


def supported_suffixes() -> list[str]:
    """Extensions accepted right now, given which extras are installed."""
    out = sorted(SUFFIXES | HTML_SUFFIXES | ORG_SUFFIXES | {".pdf", ".docx"})
    if HAS_OCR:
        out += sorted(IMAGE_SUFFIXES)
    return sorted(set(out))


def missing_sources(sources: list[dict]) -> list[str]:
    """Configured sources that are neither a directory nor a file right now.

    An unplugged vault (iCloud, USB, network drive) is not an empty vault, and
    a scan that skips it looks exactly like "every note was deleted" — which
    is what prune would then do to its chunks. Callers refuse to touch the
    index while any source is unavailable."""
    missing = []
    for src in sources:
        try:
            p = Path(str(src.get("path", ""))).expanduser()
            if not (p.is_dir() or p.is_file()):
                missing.append(str(p))
        except (OSError, ValueError):
            missing.append(str(src.get("path", "")))
    return missing


def scan_sources(sources: list[dict]) -> list[dict]:
    """Return [{path, content, hash, tags, links, mtime, chunk_size?, chunk_overlap?}].
    Each [[sources]] entry may override `chunk_size` / `chunk_overlap`; absent
    keys mean "use the global [chunk] defaults". A path may name one file."""
    docs, seen = [], set()
    for src in sources:
        root = Path(src["path"]).expanduser()
        if not root.exists():
            print(f"[warn] directory not found, skipping: {root}")
            continue
        single_file = root.is_file()
        # pathlib's rglob swallows PermissionError silently, so a macOS TCC
        # block (~/Documents, ~/Desktop… without Full Disk Access) looks
        # exactly like an empty source. Probe once and say it out loud.
        if not single_file:
            try:
                os.listdir(root)
            except PermissionError:
                hint = ("on macOS: System Settings → Privacy & Security → "
                        "Full Disk Access (or Files & Folders) for the terminal"
                        if sys.platform == "darwin"
                        else "check ownership/permissions (chmod, sudo -u) or "
                             "ACLs on that directory")
                print(f"[warn] permission denied reading: {root}\n"
                      f"      {hint}\n"
                      f"      skipping this source")
                continue
        src_chunk_size = src.get("chunk_size")
        src_chunk_overlap = src.get("chunk_overlap")
        # a single-file source is that one file (os.listdir/rglob on a file
        # raise NotADirectoryError / yield nothing)
        for p in [root] if single_file else sorted(root.rglob("*")):
            if not p.is_file():
                continue
            # Hidden directories are machinery, not notes: `.trash` is where
            # forget_memory parks soft-deleted notes (indexing them back in
            # would resurrect everything ever forgotten), `.git`/`.obsidian`
            # are repo/app state. pathlib globs do match dotfiles, so this
            # must be an explicit cut.
            rel = p.relative_to(root)
            if any(part.startswith(".") for part in rel.parts[:-1]):
                continue
            # Windows noise: `~$foo.docx` is Word/Excel's owner lock file —
            # it exists exactly while the real document is open, would fail
            # to unzip on every ingest/watch cycle, and warn-spam the log.
            # macOS noise: `._foo.md` AppleDouble sidecars (resource forks
            # materialized when a bundle crosses an exFAT/network volume) are
            # binary, would decode into NUL-laced garbage chunks.
            if p.name.startswith("~$") or p.name.startswith("._") \
                    or p.name.lower() in ("desktop.ini", "thumbs.db"):
                continue
            if p.name.lower() in CHATLOG_NAMES:
                ap = str(p.resolve())
                if ap in seen:
                    continue
                seen.add(ap)
                conversations = parse_chatlog(p)
                if conversations:
                    mtime = p.stat().st_mtime
                    seen_titles: set[str] = set()
                    for conv in conversations:
                        title, n = conv["title"], 2
                        while title.lower() in seen_titles:  # same-title convs would overwrite each other
                            title = f"{conv['title']} ({n})"
                            n += 1
                        seen_titles.add(title.lower())
                        conv["title"] = title
                        docs.append({"path": f"{ap}::{conv['title']}",
                                     "content": conv["text"],
                                     "hash": file_hash(conv["text"]),
                                     "tags": "chatlog", "links": "",
                                     "mtime": mtime,
                                     "chunk_size": src_chunk_size,
                                     "chunk_overlap": src_chunk_overlap})
                else:
                    print(f"[warn] unrecognized chat export, skipping: {p.name}")
                continue
            suffix = p.suffix.lower()
            if (suffix not in SUFFIXES
                    and suffix not in (".pdf", ".docx")
                    and suffix not in HTML_SUFFIXES
                    and suffix not in ORG_SUFFIXES
                    and not (HAS_OCR and suffix in IMAGE_SUFFIXES)):
                continue
            ap = str(p.resolve())
            if ap in seen:
                continue
            seen.add(ap)

            text = _read_text(p)
            if text is None or not text.strip():
                continue
            meta, body = parse_frontmatter(text)
            docs.append({"path": ap, "content": body, "hash": file_hash(text),
                         "tags": tags_of(meta), "links": extract_wikilinks(body),
                         "mtime": p.stat().st_mtime,
                         "chunk_size": src_chunk_size,
                         "chunk_overlap": src_chunk_overlap})
    return docs


@_contextlib.contextmanager
def _tolerant_child_output():
    """Swallow the one third-party failure we cannot fix at its source:
    rapidocr probes for tesseract with subprocess(text=True); on a Chinese
    Windows host running in UTF-8 mode, `where tesseract` / `tesseract
    --list-langs` answer in cp936 and the subprocess reader thread dies with
    UnicodeDecodeError (surfacing in pytest as an unhandled-thread-exception
    warning on every OCR-tinged run). The probe's conclusion — 'no tesseract'
    — is a state we already handle; only that exact failure shape is muted,
    and only while we are inside an OCR call. Everything else stays loud."""
    default = threading.excepthook

    def quieter(args):
        if args.exc_type is UnicodeDecodeError and "readerthread" in (args.thread.name or ""):
            return
        default(args)

    threading.excepthook = quieter
    try:
        yield
    finally:
        threading.excepthook = default


def _get_ocr():
    global _ocr_engine
    if _ocr_engine is None:
        with _tolerant_child_output():
            from rapidocr_onnxruntime import RapidOCR
            _ocr_engine = RapidOCR()
    return _ocr_engine


def _ocr_image(p: Path) -> str | None:
    """OCR one image file; None (skip silently) when OCR isn't installed."""
    if not HAS_OCR:
        return None  # `doctor` mentions the optional [ocr] extra
    try:
        result, _ = _get_ocr()(str(p))
        if not result:
            return None
        return "\n".join(line[1] for line in result)
    except Exception as e:
        print(f"[warn] ocr failed, skipping: {p.name} ({e})")
        return None


def _ocr_pdf(p: Path) -> str | None:
    """OCR a scanned PDF: render pages via PyMuPDF (the [pdf] extra), OCR each."""
    if not HAS_OCR:
        return None
    renderer = None
    if HAS_PDF_TABLES:               # pymupdf is available via the pdf extra
        import pymupdf
        renderer = pymupdf
    if renderer is None:
        print(f"[warn] scanned pdf needs the [ocr] + [pdf] extras: {p.name}")
        return None
    try:
        doc = renderer.open(str(p))
        import io
        parts = []
        ocr = _get_ocr()
        for page in doc:
            pix = page.get_pixmap(dpi=150)
            img = io.BytesIO(pix.tobytes("png"))
            result, _ = ocr(img)
            if result:
                parts.append("\n".join(line[1] for line in result))
        doc.close()
        return "\n\n".join(parts) or None
    except Exception as e:
        print(f"[warn] pdf ocr failed, skipping: {p.name} ({e})")
        return None
