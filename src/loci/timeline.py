"""What was true, when — resolved from the notes themselves.

A note that says "from April 1, Aurora uses SQLite" is not a fact; it is a
fact with a start time. "MySQL during April only" is a third thing: an
override that stops and hands back to the rule it interrupted. Retrieval that
ignores this quotes last quarter's policy with perfect confidence.

Records are read from frontmatter, so Markdown stays the authority:

    ---
    scope: Aurora
    subject: Aurora
    predicate: database
    value: SQLite
    effective: 2026-04-01          # when it starts to be true
    expires_at: 2026-05-01         # only when the user said when it stops
    override: true                 # a temporary stand-in, not a replacement
    supersedes: <older note>       # an explicit correction
    ---

Three states decide what answers a question asked at instant `t`:

in force      effective <= t < expires_at. A statement that has not started
              does not apply yet, so the value it will replace still does.
replaced      a later statement took over and has started. The old value
              stays replaced for good — unless the takeover was an override
              that has now expired, in which case the rule underneath, which
              was never removed, applies again.
disputed      two different values are in force and neither replaces the
              other. Both are kept, neither is offered as the answer.

Time is kept in UTC. A bare date in frontmatter is midnight in the instance's
own time zone: "from April 1" means April 1 where the person who wrote it is.
Nothing here deletes or rewrites a note.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from pathlib import Path

from .loaders import parse_frontmatter

FAR_PAST = datetime(1, 1, 1, tzinfo=timezone.utc)
LIFECYCLE_KEYS = ("scope", "subject", "predicate", "value", "effective", "expires_at",
                  "override", "supersedes", "superseded_by", "cardinality")
# "we switched", in the words people actually use to say it
CORRECTION = re.compile(
    # "changes database to SQLite" and "switches the service to Redis" say the
    # same thing as "changed to" — the object sits between the verb and `to`.
    r"\b(correction|actually|scratch that|no longer|"
    r"switch(?:es|ed|ing)?(?:\s+\w+){0,3}\s+to\b|"
    r"chang(?:e|es|ed|ing)(?:\s+\w+){0,3}\s+to\b|"
    r"mov(?:e|es|ed|ing)(?:\s+\w+){0,3}\s+to\b|"
    r"replaces?|is now|from now on)\b|"
    r"(改为|改用|换成|替换|不再|不用.{0,8}了|现在起|从现在起|起改|调整为)")


def local_zone():
    return datetime.now().astimezone().tzinfo


def parse_instant(value, tz=None) -> datetime | None:
    """A date or timestamp from frontmatter, as an aware datetime in UTC."""
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        y, m, d = (int(p) for p in text.split("-"))
        zone = tz if tz is not None else local_zone()
        return datetime.combine(date(y, m, d), time.min, zone).astimezone(timezone.utc)
    stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=tz if tz is not None else local_zone())
    return stamp.astimezone(timezone.utc)


def parse_query_instant(text: str, tz=None) -> datetime:
    """`--as-of 2026-03-15` or a full timestamp. An unparseable value is an
    error, never a quiet fall back to "now"."""
    stamp = parse_instant(text, tz)
    if stamp is None:
        raise ValueError(f"not a date or timestamp: {text!r} (use 2026-03-15)")
    return stamp


def is_correction(text: str) -> bool:
    return bool(CORRECTION.search(text or ""))


@dataclass
class Record:
    path: str
    scope: str | None = None
    subject: str = ""
    predicate: str = ""
    value: str = ""
    effective: datetime = FAR_PAST
    expires_at: datetime | None = None
    override: bool = False
    supersedes: str = ""
    cardinality: str = "single"            # single | many
    observed_at: str = ""
    title: str = ""

    @property
    def key(self) -> tuple:
        return (self.scope or "", self.subject.strip().lower(), self.predicate.strip().lower())

    def in_force(self, at: datetime) -> bool:
        return self.effective <= at and not (self.expires_at and at >= self.expires_at)

    def as_dict(self) -> dict:
        return {"path": self.path, "scope": self.scope, "subject": self.subject,
                "predicate": self.predicate, "value": self.value,
                "effective": self.effective.isoformat(),
                "expires_at": self.expires_at.isoformat() if self.expires_at else None,
                "override": self.override, "supersedes": self.supersedes or None}


# ------------------------------------------------------------------ reading
def notes_under(root: Path) -> list[Path]:
    """Markdown notes under `root`, skipping dot directories and sidecars."""
    try:
        if root.is_file():
            return [root] if root.suffix.lower() in (".md", ".markdown") else []
        if not root.is_dir():
            return []
    except OSError:
        return []
    out = []
    for path in root.rglob("*"):
        try:
            if not path.is_file() or path.suffix.lower() not in (".md", ".markdown"):
                continue
            if path.name.startswith("._") or path.name.startswith("~$"):
                continue
            if any(part.startswith(".") for part in path.relative_to(root).parts[:-1]):
                continue
        except OSError:
            continue
        out.append(path)
    return out


def _meta(path: Path) -> dict:
    try:
        with path.open("rb") as stream:
            head = stream.read(6000).decode("utf-8-sig", errors="ignore")
    except OSError:
        return {}
    if not head.startswith("---"):
        return {}
    meta, _ = parse_frontmatter(head)
    return meta if isinstance(meta, dict) else {}


def load_record(path: Path, tz=None) -> Record | None:
    """A note as a record; None when it carries no lifecycle field.

    Such a note is an ordinary document and keeps the retrieval semantics it
    always had.
    """
    path = Path(path).resolve()
    meta = _meta(path)
    if not any(k in meta for k in LIFECYCLE_KEYS):
        return None
    return Record(
        path=str(path),
        scope=str(meta["scope"]).strip() if meta.get("scope") else None,
        subject=str(meta.get("subject", "")).strip(),
        predicate=str(meta.get("predicate", "")).strip(),
        value=str(meta.get("value", "")).strip(),
        effective=parse_instant(meta.get("effective"), tz) or FAR_PAST,
        expires_at=parse_instant(meta.get("expires_at"), tz),
        override=str(meta.get("override", "")).strip().lower() in ("true", "yes", "on", "1"),
        supersedes=str(meta.get("supersedes", "")).strip(),
        cardinality="many" if str(meta.get("cardinality", "")).strip().lower() == "many"
        else "single",
        observed_at=str(meta.get("observed_at", "")).strip(),
        title=str(meta.get("title", "")).strip())


class Timeline:
    """Every record in the instance, read once per change and resolved per ask.

    Parsing is cached on the notes' names, sizes and mtimes, so an edit or a
    new note is seen at once. Validity is never cached: whether a record is in
    force depends on the instant asked about, which moves with the clock even
    when nothing on disk does.
    """

    def __init__(self, roots, tz=None):
        self.roots = [Path(r).expanduser() for r in roots if r]
        self.tz = tz
        self._key = None
        self._records: list[Record] = []

    def records(self) -> list[Record]:
        files: list[Path] = []
        stamp = []
        for root in self.roots:
            for path in notes_under(root):
                files.append(path)
                try:
                    st = path.stat()
                    stamp.append((str(path), st.st_mtime_ns, st.st_size))
                except OSError:
                    stamp.append((str(path), 0, 0))
        key = tuple(sorted(stamp))
        if key != self._key:
            self._records = [r for r in (load_record(p, self.tz) for p in files) if r]
            self._key = key
        return self._records


# ---------------------------------------------------------------- resolving
def _replacements(records: list[Record]) -> dict[str, str]:
    """replaced path -> the record that explicitly replaces it.

    `supersedes` may name a note by path, or by bare file name when that name
    is unique among the records. An ambiguous or missing target is not a
    link: guessing one would silently retire the wrong note.
    """
    # Match either separator, but keep the original path as the record key.
    paths = {r.path: r.path.replace("\\", "/") for r in records}
    by_name: dict[str, list[str]] = {}
    for original, normalized in paths.items():
        by_name.setdefault(normalized.rsplit("/", 1)[-1], []).append(original)
    out: dict[str, str] = {}
    for r in records:
        target = r.supersedes.replace("\\", "/")
        if not target:
            continue
        # exact path, then a path ending in the given one, then a bare file
        # name — and each only when it picks exactly one note. Two directories
        # can hold `policy.md`; taking the first would retire the wrong note.
        hits = [p for p, name in paths.items() if name == target] or \
               [p for p, name in paths.items() if name.endswith("/" + target)]
        if not hits:
            hits = by_name.get(target.rsplit("/", 1)[-1], [])
        hit = hits[0] if len(hits) == 1 else None
        if hit is not None and hit != r.path:
            out.setdefault(hit, r.path)
    return out


def _retired(record: Record, records: list[Record], links: dict[str, str],
             at: datetime) -> bool:
    """Taken over by a statement that has started — and not by an override
    that has already run out."""
    taker = links.get(record.path)
    if not taker:
        return False
    new = next((r for r in records if r.path == taker), None)
    if new is None or new.effective > at:
        return False                         # its turn has not come yet
    if new.override and new.expires_at and at >= new.expires_at:
        return False                         # a temporary stand-in that ended
    return True


def resolve(records: list[Record], key: tuple, at: datetime) -> dict:
    """The value(s) of one property at one instant.

    `state` is one of: in_force, many, not_yet, disputed, gap, absent.
    `chain` lists every statement for the property with its date and whether
    it is in force, so an answer can show what replaced what.
    """
    mine = [r for r in records if r.key == key]
    chain = [dict(r.as_dict(), in_force=r.in_force(at))
             for r in sorted(mine, key=lambda r: r.effective)]
    if not mine:
        return {"values": [], "state": "absent", "chain": []}
    if all(r.effective > at for r in mine):
        return {"values": [], "state": "not_yet", "chain": chain}
    links = _replacements(mine)
    force = [r for r in mine if r.in_force(at)]
    active = [r for r in force if not _retired(r, mine, links, at)]
    if not force:
        return {"values": [], "state": "gap", "chain": chain}
    if not active:
        # Everything in force was taken over. By a statement that has itself
        # ended, that is a gap: the value was replaced on purpose and the
        # replacement ran out. By statements still standing, they take over
        # from each other in a ring and settle nothing.
        takers = {links[r.path] for r in force if r.path in links}
        if any(t.expires_at and at >= t.expires_at for t in mine if t.path in takers):
            return {"values": [], "state": "gap", "chain": chain}
        return {"values": [], "state": "disputed", "chain": chain}
    if any(r.cardinality == "many" for r in active):
        return {"values": [r.value for r in active], "state": "many", "chain": chain}
    overrides = [r for r in active if r.override]
    pool = overrides or [r for r in active if not r.override]
    values = {r.value for r in pool}
    if len(values) == 1:
        return {"values": [pool[0].value], "state": "in_force", "chain": chain}
    # Two different values still standing and no statement that replaces
    # either: recency alone must not settle it, because "newer" is not the
    # same as "decided". It is reported as a dispute and checked by a person.
    return {"values": [], "state": "disputed", "chain": chain}


def valid_paths(records: list[Record], at: datetime) -> tuple[set[str], set[str]]:
    """(valid, invalid) note paths for one instant, over every record."""
    valid: set[str] = set()
    invalid: set[str] = set()
    groups: dict[tuple, list[Record]] = {}
    for r in records:
        if not r.subject or not r.predicate or r.cardinality == "many":
            (valid if r.in_force(at) else invalid).add(r.path)
        else:
            groups.setdefault(r.key, []).append(r)
    for key, group in groups.items():
        outcome = resolve(group, key, at)
        answering = outcome["values"]
        for r in group:
            ok = r.in_force(at) and (r.value in answering if answering else False)
            (valid if ok else invalid).add(r.path)
    return valid, invalid


def status_of(records: list[Record], path: str, at: datetime) -> str:
    """valid | expired | not_yet | superseded | untracked."""
    rec = next((r for r in records if r.path == path), None)
    valid, _ = valid_paths(records, at)
    return record_status(rec, at, valid)


def record_status(rec: Record | None, at: datetime, valid: set[str]) -> str:
    """Label a hit using the paths already resolved for this query."""
    if rec is None:
        return "untracked"
    if at < rec.effective:
        return "not_yet"
    if rec.expires_at and at >= rec.expires_at:
        return "expired"
    return "valid" if rec.path in valid else "superseded"


def disputes(records: list[Record], at: datetime | None = None) -> list[dict]:
    """Properties with two values in force and nothing that settles them."""
    at = at or datetime.now(timezone.utc)
    groups: dict[tuple, list[Record]] = {}
    for r in records:
        if r.subject and r.predicate:
            groups.setdefault(r.key, []).append(r)
    out = []
    for key, group in groups.items():
        outcome = resolve(group, key, at)
        if outcome["state"] == "disputed":
            live = [c for c in outcome["chain"] if c["in_force"]]
            out.append({"scope": key[0] or None, "subject": key[1], "predicate": key[2],
                        "values": sorted({c["value"] for c in live}),
                        "paths": [c["path"] for c in live]})
    return out


# ------------------------------------------------------------------ writing
def _rewrite_frontmatter(path: Path, add: dict[str, str]) -> None:
    raw = path.read_text(encoding="utf-8-sig")
    end = raw.find("\n---", 3)
    if not raw.startswith("---") or end < 0:
        return
    head = raw[4:end]
    from .memories import frontmatter_scalar
    lines = [ln for ln in head.splitlines()
             if not any(ln.startswith(f"{k}:") for k in add)]
    lines += [f"{k}: {frontmatter_scalar(v)}" for k, v in add.items()]
    tmp = path.with_suffix(f".md.{path.stem}.tmp")
    tmp.write_text("---\n" + "\n".join(lines) + raw[end:], encoding="utf-8")
    tmp.replace(path)


def link_correction(new_path: str, others: list[str], at: datetime | None = None) -> str:
    """Record that a new statement replaces an older one — when it clearly does.

    Called when a note is accepted. It links only when the new note is an
    explicit correction (`supersedes` is written both ways) and exactly one
    in-force statement of the same property, with a different value, is
    standing. Anything else — no match, several matches, a same-value note,
    wording that is not a correction — is left unlinked, which is what later
    shows up as a dispute instead of a silent overwrite.
    """
    new = load_record(Path(new_path))
    if new is None or not new.subject or not new.predicate or new.override:
        return ""
    if not is_correction(Path(new_path).read_text(encoding="utf-8")):
        return ""
    at = at or datetime.now(timezone.utc)
    same = [r for r in (load_record(Path(p)) for p in others) if r
            and r.key == new.key and r.value != new.value and not r.override
            and r.path != new_path and at >= r.effective
            and not (r.expires_at and at >= r.expires_at)]
    links = _replacements([r for r in (load_record(Path(p)) for p in others) if r] + [new])
    standing = [r for r in same if r.path not in links or new.path == links[r.path]]
    if len(standing) != 1:
        return ""
    old = standing[0]
    _rewrite_frontmatter(Path(new_path), {"supersedes": old.path})
    _rewrite_frontmatter(Path(old.path), {"superseded_by": new_path})
    return old.path
