"""`loci demo` — a no-configuration tour of a small sample knowledge base.

The demo copies a fictional note collection next to the caller, chunks it with
the same splitter `loci ingest` uses, and answers queries with the same BM25
implementation that supplies the lexical half of hybrid search. Retrieval only:
no chat call, no embedding request, no `config.toml`, no network.

Vector and hybrid retrieval switch on once `[embed]` is configured. The demo
says so plainly instead of faking an embedding server, so what it shows is
exactly what it claims to show.
"""
from __future__ import annotations

import re
import shutil
import sys
import time
from pathlib import Path

from loci import loaders
from loci.offline import KeywordIndex

CORPUS = Path(__file__).resolve().parent / "demo_notes"
DEFAULT_DIR = "loci-demo-notes"
# Left in a corpus directory loci created from nothing. --reset clears a
# directory that carries it and touches nothing else (see ensure_corpus).
STAMP = ".loci-demo"

K = 3

SAMPLE_QUERIES = [
    ("why did the humidity sensor replace the BME280?", None),
    ("how long can the station run on one charge?", None),
    ("what went wrong with wifi?", {"tag": "meetings"}),
]

HELP = """\
  /tag NAME     only notes carrying that frontmatter tag
  /in PATH      only notes whose path contains PATH
  /files        list the sample corpus
  /quit         leave the demo"""


def _owned(dest: Path) -> bool:
    """Did loci create `dest` from nothing, at this very path?

    The stamp records where it was written, so copying the demo directory's
    contents into a notes folder of your own does not make loci the owner of
    that folder — and a moved demo directory is no longer cleared either."""
    try:
        recorded = (dest / STAMP).read_text(encoding="utf-8").partition("\npath: ")[2]
    except OSError:
        return False
    return recorded.strip() == str(dest.resolve())


def ensure_corpus(dest: Path, reset: bool = False) -> tuple[int, bool]:
    """Copy the bundled notes to `dest` unless they are already there.
    Returns (file count, copied) — an existing corpus is left alone so edits
    survive; `reset=True` restores the pristine copy."""
    # `--dir` is free text: pointing it at a file that already exists used to
    # end in a bare FileExistsError from inside copytree
    if dest.exists() and not dest.is_dir():
        raise SystemExit(f"loci: {dest} exists and is not a directory — "
                         "pass --dir a directory for the sample notes")
    # --reset promises the pristine copy, which means clearing the directory.
    # That is only safe where everything in it is demo scratch: a directory
    # loci created from nothing, stamped at first copy. Anywhere else — a
    # --dir pointed at notes of the user's own, a directory an older loci
    # filled — reset puts the bundled files back and leaves the rest alone.
    if reset and _owned(dest):
        try:
            shutil.rmtree(dest)
        except OSError as e:
            raise SystemExit(f"loci: cannot reset {dest}: {e}") from e
    if reset or not dest.exists() or not any(dest.rglob("*.md")):
        fresh = not dest.exists()
        shutil.copytree(CORPUS, dest, dirs_exist_ok=True)
        if fresh:
            (dest / STAMP).write_text(
                "This directory was created by `loci demo`: `loci demo --reset` "
                "replaces everything in it with the pristine sample notes.\n"
                f"path: {dest.resolve()}\n", encoding="utf-8")
        copied = True
    else:
        copied = False
    return sum(1 for _ in dest.rglob("*.md")), copied


class DemoIndex(KeywordIndex):
    def __init__(self, root: Path):
        super().__init__(root, loaders.scan_sources([{"path": str(root.resolve())}]))


_MD_NOISE = re.compile(r"\*\*|\*|`|^#{1,6}\s+|^[-*]\s+", re.M)


def _plain(text: str) -> str:
    """Markdown reduced to readable prose for the one-line preview: drop the
    heading line (the citation already shows it) and strip emphasis markers."""
    lines = text.splitlines()
    if lines and lines[0].lstrip().startswith("#"):
        lines = lines[1:]
    text = _MD_NOISE.sub("", "\n".join(lines) or text)
    return " ".join(text.split())


def _cite(source: str, section: str) -> str:
    """`file > deepest heading` — the H1 crumb repeats the file title, so drop
    it and keep the part that actually locates the passage."""
    parts = [p for p in section.split(" > ") if p]
    if len(parts) > 1:
        parts = parts[1:]
    return f"{source} > {' > '.join(parts)}" if parts else source


def _print_hits(hits: list[dict]) -> None:
    if not hits:
        print("    (no matches — matching is literal, so try fewer"
              " or different words)")
        return
    for i, h in enumerate(hits, 1):
        print(f"  [{i}] {_cite(h['source'], h['section'])}   (bm25 {h['rel']:.2f})")
        print(f"      {_plain(h['text'])[:150]}…")


def _ask(index: DemoIndex, query: str, tag: str | None = None,
         path_contains: str | None = None, k: int = K) -> None:
    started = time.perf_counter()
    hits = index.search(query, tag=tag, path_contains=path_contains, k=k)
    ms = (time.perf_counter() - started) * 1000
    scope = ""
    if tag:
        scope += f"   tag={tag}"
    if path_contains:
        scope += f"   in={path_contains}"
    print(f"\n  {query}{scope}   [{ms:.1f} ms]")
    _print_hits(hits)


def _repl(index: DemoIndex, k: int = K) -> None:
    print("\nAsk your own question in plain words — or use a filter:")
    print(HELP)
    while True:
        try:
            line = input("\ndemo> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not line:
            continue
        if line in ("/quit", "/exit", "/q"):
            return
        if line == "/files":
            for src in sorted({h["source"] for h in index.chunks.values()}):
                print(f"  {src}")
            continue
        if line.startswith(("/tag ", "/in ")):
            # `/tag meetings what went wrong` — filter and query on one line;
            # a bare `/tag meetings` prompts for the query instead
            cmd, _, rest = line.partition(" ")
            value, _, query = rest.strip().partition(" ")
            if not query.strip():
                query = input("query> ").strip() if sys.stdin.isatty() else ""
            if query.strip():
                kw = "tag" if cmd == "/tag" else "path_contains"
                _ask(index, query.strip(), k=k, **{kw: value.strip()})
            continue
        _ask(index, line, k=k)


def run_demo(directory: str | None = None, reset: bool = False,
             interactive: bool | None = None, k: int = K) -> int:
    dest = Path(directory).expanduser() if directory else Path.cwd() / DEFAULT_DIR
    dest = dest.resolve()
    files, copied = ensure_corpus(dest, reset=reset)

    index = DemoIndex(dest)
    print("loci demo — shared memory for your notes, in five minutes\n")
    print(f"  corpus    {dest}")
    print(f"            {files} files · {len(index.chunks)} chunks"
          f"{', just copied and safe to edit' if copied else ', reused as-is'}")
    print("  retrieval keyword only (BM25) — the same ranking hybrid search")
    print("            fuses with vector hits. No config, no key, no network.")
    print("            Add [embed] to config.toml to switch on vector + hybrid.\n")

    for i, (query, opts) in enumerate(SAMPLE_QUERIES, 1):
        label = f"-- example {i}/{len(SAMPLE_QUERIES)} "
        print(f"\n{label}{'-' * max(60 - len(label), 3)}")
        _ask(index, query, k=k, **(opts or {}))

    if interactive is None:
        interactive = sys.stdin.isatty()
    if interactive:
        _repl(index, k=k)

    print("\nNext steps")
    print("  loci ingest && loci search \"your question\"   index your own notes")
    print("  loci serve                                  mount as an MCP server")
    print("  loci doctor                                 check config and endpoints")
    print("  https://github.com/IvenKooLab/loci          issues, docs, ideas")
    return 0
