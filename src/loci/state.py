"""Exact-key structured state — the complement to semantic memory.

`brain_remember` writes free text and recall goes through hybrid retrieval,
which is right for "what do I know about X". Task-oriented callers need the
other thing: "give me task 8f3c's snapshot" — an exact fetch where semantic
search would be diluted by irrelevant-but-similar conversation. Industry
practice for task state is keyed retrieval, not vectors.

Records are plain JSON files under the instance's `state/` directory
(`state/<type>/<key>.json`): hand-editable, greppable, and deliberately **not
indexed** — putting them in the vector store is the misuse this module exists
to prevent. Real-time dialogue slots belong in the orchestrator's session;
these are for state worth persisting across sessions.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

from loci import fsutil

MAX_RECORD_BYTES = 256 * 1024   # task snapshots and entity state, not blobs
_MAX_SEGMENT = 80
_HASH_LEN = 12


def _slug(text: str) -> str:
    """Filesystem-safe key segment: keeps CJK and word characters, drops the rest."""
    kept = re.sub(r"[^\w\-.]+", "-", text.strip(), flags=re.UNICODE).strip("-.")
    return kept[:_MAX_SEGMENT] or "unnamed"


def _segment(text) -> str:
    """Collision-proof file-name segment for an exact key.

    `_slug` alone let two different keys share one file — the one thing an
    exact-key store must never do: anything past 80 characters was cut off
    (two long ids with the same prefix), and on case-insensitive volumes
    (Windows, default macOS) `Task-1` and `task-1` ARE one name. Keys fold
    to one case on every platform, and a key too long to keep whole ends in
    a digest of its full form instead of a shared prefix."""
    kept = re.sub(r"[^\w\-.]+", "-", str(text).strip(), flags=re.UNICODE) \
        .strip("-.").casefold()
    if len(kept) > _MAX_SEGMENT:
        kept = (kept[:_MAX_SEGMENT - _HASH_LEN - 1] + "-"
                + hashlib.sha1(kept.encode("utf-8")).hexdigest()[:_HASH_LEN])
    # a segment that is a Windows device name (con, aux, nul, …) cannot be
    # created there — `mkdir con` fails — so it is spelled to be creatable
    return fsutil.device_safe(kept or "unnamed")


def state_dir(cfg) -> Path:
    from loci.config import Config  # avoid a cycle in tests that pass fakes
    base = (cfg.state or {}).get("path", "./state") if not isinstance(cfg, Config) \
        else (cfg.state.get("path", "./state") if cfg.state else "./state")
    return Path(base).expanduser()


def _record_path(cfg, type_: str, key: str) -> Path:
    return state_dir(cfg) / _segment(type_) / f"{_segment(key)}.json"


def _legacy_files(cfg, type_: str, key: str) -> list[Path]:
    """Every file whose name is this key under the old, case-preserving
    naming (any spelling; the folded one included).

    The old file name kept the key's original case, so on a case-sensitive
    volume `Order-42.json` is invisible to a lookup spelled `order-42`
    unless the directory is searched by folded name — a path built from
    the key as spelled only ever matched the exact original spelling
    (Linux CI caught it). Which of several spellings is the record is
    decided by _newest, not here."""
    root = state_dir(cfg)
    want_type, want_key = _slug(str(type_)).casefold(), _slug(str(key)).casefold()
    found: list[Path] = []
    try:
        folders = [d for d in root.iterdir()
                   if d.is_dir() and d.name.casefold() == want_type]
    except OSError:
        return []
    for folder in folders:
        try:
            found += [f for f in folder.iterdir()
                      if f.suffix == ".json" and f.stem.casefold() == want_key]
        except OSError:
            continue

    return found


def _truncated(key: str) -> bool:
    """A key whose old file name was cut at 80 characters — a name several
    long keys shared, so it must never win over a record saved under its
    own (collision-proof) name."""
    return len(_slug(str(key))) >= _MAX_SEGMENT


def _newest(files: list[Path], prefer: Path) -> Path | None:
    """The most recently written of `files`, `prefer` first on a tie.

    Before keys folded case, a case-sensitive volume could hold two
    spellings of one key (task-1.json and Task-1.json). They are one key
    now and the store's contract is last write wins: the newer write is
    the record even when it is the differently-cased one and the folded
    name exists as well."""
    def rank(f: Path):
        try:
            return (f.stat().st_mtime_ns, f == prefer, f.name)
        except OSError:
            return (-1, f == prefer, f.name)

    return max(files, key=rank) if files else None


def _spellings(cfg, type_: str, key: str) -> list[Path]:
    """Every file that holds this record: its current name plus whatever
    spellings the old naming left (the folded name itself included when it
    exists, which is the common case and then the only entry)."""
    path = _record_path(cfg, type_, key)
    files = _legacy_files(cfg, type_, key)
    if _truncated(key):                 # the shared old name is not this key's record
        files = [f for f in files if f != path]
    return files + [path] if path.is_file() and path not in files else files


def _existing(cfg, type_: str, key: str) -> Path | None:
    """The file holding this record: its current name when that is all
    there is, else the newest spelling of it."""
    return _newest(_spellings(cfg, type_, key), _record_path(cfg, type_, key))


def _same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _stale_spellings(cfg, type_: str, key: str, path: Path) -> list[Path]:
    """Old-named files that are NOT the record just written to `path`.

    Decided on one directory listing. It used to be os.path.samefile, which
    stats each side separately: when another writer replaced the record
    between those two stats the inodes differed, it answered "not the same
    file", and the cleanup unlinked the record the save had just written —
    eight threads saving one key 80 times ended without an error and the
    next get answered None.

    Where the listing holds an entry spelled exactly like `path`, anything
    else under this key is another file (a case-sensitive volume can keep
    `Order-42.json` beside `order-42.json`; a truncated legacy name is
    simply a different name). Where it does not, the old spelling IS the
    record — one file on a case-insensitive volume — and nothing is removed."""
    found = _legacy_files(cfg, type_, key)
    return [f for f in found if f != path] if path in found else []


def _only_other_spelling(wanted: Path, directory: bool) -> Path | None:
    """The one entry beside `wanted` whose name differs only by case — or None.

    A case-insensitive volume holds at most one spelling of a name, so a
    single match under another name IS `wanted` (a legacy name nothing ever
    renamed). A case-SENSITIVE volume can hold several — the legacy file
    next to the one just written — and which of them is the record is then
    not this function's call. It used to take the first match: on Linux the
    legacy `Order-42.json` was renamed over the `order-42.json` a save had
    just written, and the new value was gone before anyone read it."""
    try:
        is_kind = Path.is_dir if directory else Path.is_file
        matches = [e for e in wanted.parent.iterdir()
                   if is_kind(e) and e.name.casefold() == wanted.name.casefold()]
    except OSError:
        return None                                   # unreadable: nothing to fold
    if len(matches) == 1 and matches[0].name != wanted.name:
        return matches[0]
    return None


def _fold_dir_name(wanted: Path) -> None:
    """Spell the type directory on disk the way keys are spelled now.

    On a case-insensitive volume an existing `Task/` is the same directory
    as `task/`, so nothing ever renamed it and listings kept showing the
    old spelling."""
    if (actual := _only_other_spelling(wanted, directory=True)) is not None:
        try:
            os.rename(actual, wanted)
        except OSError:
            pass                                   # cosmetic: never fail a save over it


def _fold_file_name(wanted: Path) -> None:
    """Spell the record file on disk the way keys are spelled now.

    The sibling of `_fold_dir_name`, for the file itself. On a
    case-insensitive volume a legacy `Order-42.json` IS the path
    `order-42.json`: writing the wanted spelling lands on the old file and
    keeps its old on-disk name, and the stale-cleanup below rightly refuses
    to delete it (same file) — so the record stayed under the legacy
    spelling forever, which is what the listing kept showing."""
    if (actual := _only_other_spelling(wanted, directory=False)) is not None:
        try:
            os.rename(actual, wanted)
        except OSError:
            pass                                   # cosmetic: never fail a save over it


def save(cfg, type_: str, key: str, data) -> str:
    """Write one record; last write wins. Returns the file path."""
    if not isinstance(data, (dict, list)):
        raise ValueError("state data must be a JSON object or array")
    blob = json.dumps(data, ensure_ascii=False, indent=2)
    if len(blob.encode("utf-8")) > MAX_RECORD_BYTES:
        raise ValueError(f"state record exceeds {MAX_RECORD_BYTES // 1024} KiB — "
                         "store blobs elsewhere and keep a reference here")
    path = _record_path(cfg, type_, key)
    # unique tmp per writer + replace retries on Windows (a concurrent reader
    # holds the target open and the rename fails WinError 5 without them)
    fsutil.atomic_write(path, blob)
    _fold_file_name(path)
    _fold_dir_name(path.parent)
    # a record first saved under the collision-prone name moves with it —
    # unless that name was a truncated one: two long keys shared it, and a
    # save under one cannot prove the old file held that key's data
    if len(_slug(str(key))) < _MAX_SEGMENT:
        for stale in _stale_spellings(cfg, type_, key, path):
            try:
                stale.unlink()
            except OSError:
                pass
    return str(path)


def get(cfg, type_: str, key: str):
    """One record by exact key, or None. No search, no scoring."""
    path = _existing(cfg, type_, key)
    if path is None:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None                        # corrupt record reads as absent


def list_records(cfg, type_prefix: str = "") -> list[dict]:
    """All records (optionally under a type prefix), newest first."""
    root = state_dir(cfg)
    if not root.is_dir():
        return []
    prefix = _segment(type_prefix) if type_prefix else ""
    out: list[dict] = []
    for path in root.glob("*/*.json"):
        if prefix and not path.parent.name.startswith(prefix):
            continue
        try:
            stat = path.stat()
            out.append({
                "type": path.parent.name,
                "key": path.stem,
                "mtime": stat.st_mtime,
                "bytes": stat.st_size,
            })
        except OSError:
            continue
    # newest first; ties (Windows file-clock granularity can merge a burst of
    # saves into one tick) break deterministically by type then key, so the
    # same directory always lists the same way instead of in glob order.
    out.sort(key=lambda r: (-r["mtime"], r["type"], r["key"]))
    return out


def delete(cfg, type_: str, key: str) -> bool:
    """Remove one record — every spelling of it, or the newest would come
    back as an older one. Returns whether it existed."""
    removed = False
    for victim in _spellings(cfg, type_, key):
        try:
            victim.unlink()
            removed = True
        except OSError:
            pass
    return removed
