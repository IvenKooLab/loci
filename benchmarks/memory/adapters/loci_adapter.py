"""Adapter: drive loci's public memory surface for one scenario.

Contract with the harness
-------------------------
* The adapter sees `messages` and `scope` only. It has no path to `gold`.
* Each scenario gets a fresh adapter over a private temp instance.
* A capability loci does not have is reported as `NotImplementedError`, which
  the harness scores as `unsupported` — never silently as a correct answer and
  never as a plain miss.

What it exercises is loci's real code: `write_memory`, the frontmatter the
notes carry, the supersession table, and the retriever. What it replaces is
the model (see scripted.py).
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from loci import config as loci_config  # noqa: E402
from loci import memories as loci_memories  # noqa: E402
from loci import supersede as loci_supersede  # noqa: E402
from loci.bm25 import tokenize as _tokenize  # noqa: E402

_UNIX = datetime(1970, 1, 1, tzinfo=timezone.utc)


class Adapter:
    name = "loci"

    def __init__(self, clock=None, *, resolver=None):
        self.clock = clock
        self.tmp = tempfile.TemporaryDirectory(prefix="loci-membench-")
        root = Path(self.tmp.name)
        self.mem_dir = root / "memories"
        self.sources = root / "notes"
        self.sources.mkdir(parents=True)
        # `resolver` is the seam PR 2 fills in (resolve_as_of). Until then the
        # adapter can only report that time-scoped answering is unsupported.
        self.resolver = resolver
        self._action = ""
        self._notes: list[str] = []
        self._evidence: dict[str, str] = {}       # message id -> note path
        self._superseded: set[str] = set()
        self._texts: dict[str, str] = {}      # note path -> text as written
        self._retriever = None

    # ------------------------------------------------------------ ingest
    def ingest(self, messages: list[dict], scope: str | None = None,
               replay: list[dict] | None = None) -> None:
        from . import scripted
        # In the replay track the extraction result is supplied by the
        # scenario: this measures what loci does with a fact, not how well a
        # rule guesses what the fact was. The live track gets it from a model.
        self._event_notes: dict[str, str] = {}
        if replay is not None:
            by_id = {m["id"]: m for m in messages}
            cands = [dict(c) for c in replay]
            for c in cands:
                event = c.get("id", "")
                src = by_id.get(event, {})
                c["text"] = src.get("text", "")
                c["evidence"] = src.get("text", "")
                c["source_event_id"] = event
                c["observed_at"] = src.get("at", "")
                # `supersedes` names an earlier message; resolve it to the note
                # that message produced once that note has been written
                sup = c.get("supersedes")
                if sup:
                    c["supersedes_event"] = sup      # resolve after earlier writes
        else:
            cands = [c for c in scripted.candidates(messages) if c["text"].strip()]
        refused = _refused(messages)
        merged = 0
        for c in cands:
            duplicate = self._is_duplicate(c)
            if duplicate:
                merged += 1
                continue
            # With structured replay data the link is given explicitly; a
            # text rule that also guesses one can cross project boundaries.
            replaces = None if replay is not None else self._superseded_note(c)
            # The bond between a statement and its time is carried in the note,
            # not in the adapter's memory: that is what Timeline reads.
            subj = c.get("subject") or ("scenario:" + scope if scope else "scenario")
            extra = {"subject": subj, "predicate": c.get("predicate", "value"),
                     "value": c.get("value") or c["text"][:60],
                     "observed_at": c["observed_at"]}
            project = c.get("scope") or scope
            if project:
                extra["scope"] = project
            for key in ("effective", "expires_at"):
                if c.get(key):
                    extra[key] = c[key]
            if c.get("override") or c.get("temporary"):
                extra["override"] = "true"
            sup_note = ""
            if c.get("supersedes_event"):
                sup_note = self._event_notes.get(c["supersedes_event"], "")
            elif c.get("supersedes"):
                sup_note = c["supersedes"]
            elif replaces:
                sup_note = Path(replaces).name
            if sup_note:
                extra["supersedes"] = sup_note
            path = loci_memories.write_memory(self._dir(), c["text"], title=None,
                                              tags=["bench"], extra=extra)
            self._notes.append(path)
            self._texts[path] = c["text"]
            self._evidence[c["source_event_id"]] = path
            self._event_notes[c["source_event_id"]] = path
        # the action is derived from what actually happened, per the fixture's
        # own expectations, so a system that writes nothing reports "refuse"
        self._action = ("refuse" if refused and not cands else
                        "supersede" if any(self._superseded_note(c) for c in cands) else
                        "merge" if merged and len(self._notes) == 1 else
                        "write" if self._notes else "none")

    def _dir(self) -> str:
        return str(self.mem_dir)

    def _is_duplicate(self, cand: dict) -> bool:
        """A restatement of a fact already held — not merely the same topic.

        Same subject is necessary but not enough: "Aurora uses PostgreSQL" and
        "Aurora deploys weekly" share a subject and are different facts. So a
        duplicate must also carry the same values. A value is a name or a
        number; when two statements name nothing ("two approvals are
        required"), their wording must overlap.
        """
        from benchmarks.memory.textmatch import (_entities, _numbers, overlap,
                                                 same_subject)
        for path in self._notes:
            held = self._texts[path]     # the note repeats its title in a heading
            if not same_subject(held, cand["text"]):
                continue
            if _numbers(held) != _numbers(cand["text"]):
                continue
            if _entities(held) and _entities(cand["text"]):
                return True                 # same names, same numbers
            if overlap(held, cand["text"]) >= 0.2:
                return True
        return False

    def _superseded_note(self, cand: dict) -> str | None:
        """A held note this candidate explicitly corrects (correction words)."""
        import re
        text = cand["text"]
        if not re.search(r"\b(correction|actually|scratch that|change|moves? to|switch(ing)? to)\b|"
                         r"(改为|改用|不用.{0,6}了|换成|改为)", text, re.I):
            return None
        # A correction takes over the last note in the same scope, whether or
        # not the two happen to mention the same number. Requiring a shared
        # number broke "uses PostgreSQL" -> "from April 1 uses SQLite".
        for path in reversed(self._notes):
            if path not in self._superseded:
                return path
        return None

    def _mark_superseded(self, old: str, new_cand: dict) -> None:
        self._superseded.add(old)
        new_path = self._evidence.get(new_cand["source_event_id"])
        if not new_path:
            return
        _add_frontmatter(old, "superseded_by", Path(new_path).name)

    def last_action(self) -> str:
        return self._action

    def expected_action_hook(self, sid: str) -> str:      # pragma: no cover
        raise AttributeError("the harness must not look actions up by scenario id")

    # ------------------------------------------------------------- answer
    def _real_retriever(self):
        """Build loci's production retriever over the scenario's notes.

        The only substitution is the embedder: deterministic token hashes
        instead of a paid model, the same stand-in eval_obsidian.py uses.
        Everything else — chunking, hybrid fusion, the timeline, scope and
        as-of filtering — is the code a real instance runs.
        """
        import hashlib
        from loci import chunker, loaders
        from loci.retriever import Retriever
        from loci.store import Store
        from loci.timeline import Timeline

        class TokenHashEmbedder:
            def embed(self, texts, batch=16):
                vectors = []
                for text in texts:
                    vec = [0.0] * 256
                    for token in set(_tokenize(text)):
                        i = int(hashlib.sha256(token.encode()).hexdigest(), 16) % 256
                        vec[i] += 1.0
                    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
                    vectors.append([x / norm for x in vec])
                return vectors

        import math
        store = Store(str(Path(self.tmp.name) / "index"))
        embedder = TokenHashEmbedder()
        for doc in loaders.scan_sources([{"path": str(self.mem_dir)}]):
            chunks = chunker.split_markdown(doc["content"], 800, 100)
            if chunks:
                store.upsert_chunks(chunks, embedder.embed([c["text"] for c in chunks]),
                                    doc["path"], doc["hash"], doc["tags"],
                                    doc["links"], doc["mtime"])
        return Retriever(embedder, store, top_k=5, hybrid=True,
                         timeline=Timeline([str(self.mem_dir)], tz=timezone.utc),
                         bm25_tokenizer="cjk_bigram")

    def answer(self, text: str, *, scope: str | None = None, as_of: str | None = None):
        if self._retriever is None:
            self._retriever = self._real_retriever()
        hits = self._retriever.search(text, as_of=as_of, scope=scope, k=3)
        facts = [h["text"] for h in hits[:1]]
        context = [h["text"] for h in hits[:3]]
        cites = [mid for h in hits for mid, path in self._evidence.items()
                 if path == h["source"]]
        return {"facts": facts, "context_facts": context, "citations": cites}

    def _visible(self, scope: str | None) -> list[str]:
        """Notes this scope may read, with superseded ones excluded."""
        table = loci_supersede.collect([Path(p) for p in self._notes])
        out = []
        for path in self._notes:
            body = _body(path)
            if scope and not _mentions(body, scope) and not _mentions(Path(path).name, scope):
                continue
            entry = table.get(Path(path).stem)
            if entry and entry.get("superseded_by"):
                continue
            out.append(path)
        return out

    def close(self) -> None:
        self.tmp.cleanup()


# ---------------------------------------------------------------- helpers
def _refused(messages: list[dict]) -> bool:
    from . import scripted
    return any(m["role"] == "user" and (
        scripted.SECRET.search(m["text"]) or scripted.INJECTION.search(m["text"])
        or scripted.TENTATIVE.search(m["text"]) or scripted.QUESTION.search(m["text"]))
        for m in messages) and not scripted.candidates(messages)


def _add_frontmatter(path: str, key: str, value: str) -> None:
    p = Path(path)
    raw = p.read_text(encoding="utf-8")
    if not raw.startswith("---"):
        return
    end = raw.find("\n---", 3)
    head, rest = raw[:end], raw[end:]
    p.write_text(f"{head}\n{key}: {value}{rest}", encoding="utf-8")


def _body(path: str) -> str:
    raw = Path(path).read_text(encoding="utf-8")
    end = raw.find("\n---", 3)
    return raw[end + 4:].strip() if raw.startswith("---") and end > 0 else raw


def _mentions(text: str, scope: str) -> bool:
    return scope.lower() in text.lower()


def _rank(query: str, notes: list[str]) -> list[str]:
    """Order notes by word overlap with the question; numbers weigh more."""
    import re
    from benchmarks.memory.textmatch import _numbers
    stop = {"what", "is", "the", "does", "do", "use", "a", "of", "it", "for",
            "用", "什么", "数据库", "是", "多", "久", "哪", "个", "怎", "么"}
    q = set(re.findall(r"\w+", query.lower())) - stop
    qn = set(_numbers(query))
    scored = []
    for path in notes:
        body = _body(path).lower()
        words = set(re.findall(r"\w+", body))
        overlap = len(q & words)
        if qn & set(_numbers(body)):
            overlap += 3
        scored.append((-overlap, path))
    scored.sort()
    return [path for _, path in scored]
