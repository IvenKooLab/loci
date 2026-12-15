"""One-shot Markdown search and a read-only MCP snapshot, with no provider."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from loci import chunker, loaders
from loci.bm25 import BM25
from loci.tokenizers import cjk_bigram_tokenize

CHUNK_SIZE, CHUNK_OVERLAP = 800, 100


class KeywordIndex:
    """In-memory chunk index over a directory, ranked by BM25 only."""

    def __init__(self, root: Path, docs, *, vault=False):
        self.root = Path(root).resolve()   # scan_sources resolves; match it so
                                           # citations stay relative on macOS
                                           # (/var -> /private/var symlink)
        self.chunks: dict[str, dict] = {}
        corpus = {}
        self.files = 0
        for doc in docs:
            self.files += 1
            size, overlap = chunker.params_for(
                doc, {"size": CHUNK_SIZE, "overlap": CHUNK_OVERLAP})
            for part in chunker.split_markdown(doc["content"], size, overlap):
                cid = f"{len(self.chunks):04d}"
                self.chunks[cid] = {
                    "id": cid,
                    "text": part["text"],
                    "section": part["section"],
                    "source": self._rel(doc["path"]),
                    "tags": doc["tags"],
                }
                # Carry parent headings into ranking, never into the quoted text.
                # Otherwise a bare H1 can outrank the section answering the query.
                text = part["text"]
                if vault and part["section"]:
                    breadcrumb = part["section"]
                    if text.startswith("#"):
                        breadcrumb = breadcrumb.rpartition(" > ")[0]
                    text = breadcrumb + "\n" + text
                corpus[cid] = text
        self.bm25 = BM25(corpus, tokenizer=cjk_bigram_tokenize if vault else None)

    def _rel(self, path: str) -> str:
        try:
            return Path(path).relative_to(self.root).as_posix()
        except ValueError:      # resolved through a symlink — keep the tail
            return Path(path).name

    def search(self, query: str, tag: str | None = None,
               path_contains: str | None = None, k: int = 3) -> list[dict]:
        hits = [dict(self.chunks[cid], score=score)
                for cid, score in self.bm25.score(query)]
        if tag:
            want = tag.lower()
            hits = [h for h in hits
                    if want in [t.strip().lower()
                                for t in h["tags"].split(",") if t.strip()]]
        if path_contains:
            needle = path_contains.lower().replace("\\", "/")
            hits = [h for h in hits if needle in h["source"].lower()]
        if hits:
            top = hits[0]["score"] or 1.0
            for h in hits:
                h["rel"] = h["score"] / top
        return hits[:k]


def _markdown(root: Path):
    def warn(error):
        print(f"loci: skipped unreadable path: {error}", file=sys.stderr)

    for directory, dirs, files in os.walk(root, onerror=warn):
        base = Path(directory)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                         and not (base / d).is_symlink())
        for name in sorted(files):
            path = base / name
            if name.startswith((".", "~$")) or path.suffix.lower() not in {".md", ".markdown"}:
                continue
            try:
                if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
                    continue
                text = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError) as error:
                warn(error)
                continue
            meta, body = loaders.parse_frontmatter(text)
            if body.strip():
                yield {"path": str(path), "content": body, "tags": loaders.tags_of(meta)}


def open_vault(directory: str) -> KeywordIndex:
    if not directory.strip():
        raise ValueError("specify a Markdown directory")
    root = Path(directory).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"not a directory: {root}")
    index = KeywordIndex(root, _markdown(root), vault=True)
    if not index.chunks:
        raise ValueError(f"no readable Markdown notes in {root}")
    return index


def results(index, query, k=5, tag=None, path_contains=None):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("enter search keywords")
    if type(k) is not int or not 1 <= k <= 20:
        raise ValueError("k must be an integer from 1 to 20")
    return [{key: hit[key] for key in ("source", "section", "text", "score")}
            for hit in index.search(query, tag=tag, path_contains=path_contains, k=k)]


def format_hits(hits):
    if not hits:
        return "No matching passages. Try fewer keywords or remove filters."
    passages = []
    for i, hit in enumerate(hits, 1):
        citation = hit["source"]
        if hit["section"]:
            citation += " > " + hit["section"]
        passages.append(f"[{i}] {citation}\n{hit['text']}")
    return "\n\n".join(passages)
