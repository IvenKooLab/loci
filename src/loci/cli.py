"""CLI: ingest / search / ask / links / chat / watch / stats / doctor."""
from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from loci import __version__, config, loaders, chunker  # noqa: E402


def parse_since(text: str) -> float:
    """Accept YYYY-MM-DD or YYYY-MM; return epoch seconds (raises on garbage)."""
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            return time.mktime(time.strptime(text, fmt))
        except ValueError:
            continue
    raise ValueError(f"bad --since value '{text}' (use YYYY-MM-DD or YYYY-MM)")


def build(cfg):
    from loci.embedder import Embedder
    from loci.store import Store
    return Embedder(cfg.embed["base_url"], cfg.embed["api_key"], cfg.embed["model"]), \
        Store(cfg.store["path"])


def make_retriever(cfg, embedder, store):
    from loci.retriever import Retriever
    import os as _os
    fb_path = _os.path.join(cfg.store["path"], "feedback.jsonl")
    from loci.timeline import Timeline
    # memories first: a decision recorded there outranks a copy of it elsewhere
    roots = {str(Path(r).resolve()) for r in [cfg.memories["path"]] +
             [str(s["path"]) for s in cfg.sources if s.get("path")]}
    return Retriever(embedder, store, cfg.top_k["search"], timeline=Timeline(roots),
                     hybrid=cfg.retrieval["hybrid"], rrf_k=cfg.retrieval["rrf_k"],
                     rerank=cfg.retrieval.get("rerank", False), llm_cfg=cfg.llm,
                     feedback_path=fb_path,
                     rerank_provider=cfg.retrieval.get("rerank_provider", "llm"),
                     local_rerank_model=cfg.retrieval.get(
                         "local_rerank_model", "BAAI/bge-reranker-base"),
                     bm25_tokenizer=cfg.bm25.get("tokenizer", "default"))


def cmd_ingest(cfg, force: bool = False) -> None:
    # a curated directory created since this config was loaded is in the
    # scan, or the prune below takes its notes for gone (config.add_curated_dirs)
    config.add_curated_dirs(cfg)
    # An unplugged vault is not an empty vault. Pruning after a failed scan
    # would silently erase its searchable chunks from the local index.
    missing = loaders.missing_sources(cfg.sources)
    if missing:
        raise SystemExit("Source directory unavailable; index left unchanged:\n  "
                         + "\n  ".join(missing))
    embedder, store = build(cfg)
    docs = loaders.scan_sources(cfg.sources)
    if force or any(store.indexed_hash(d["path"]) != d["hash"] for d in docs):
        # one cheap embed call before any writes: refuse (or, with --force,
        # rebuild) when the configured embedding model no longer matches the
        # collection's vector space — half-way crashes are much worse to debug
        probe = embedder.embed(["dimension probe"])
        store.ensure_embed(cfg.embed["model"], len(probe[0]), rebuild=force)
    removed = store.prune(keep={d["path"] for d in docs})
    for path in removed:
        print(f"  - pruned (file gone): {path}")
    if not docs:
        print("No .md/.txt documents found — check the sources entries in config.toml")
        return
    added = updated = skipped = 0
    for doc in docs:
        if not force and store.indexed_hash(doc["path"]) == doc["hash"]:
            skipped += 1
            continue
        if store.indexed_hash(doc["path"]) is not None:
            updated += 1
        else:
            added += 1
        size, overlap = chunker.params_for(doc, cfg.chunk)
        chunks = chunker.split_markdown(doc["content"], size, overlap)
        if not chunks:
            # file still exists but yields nothing (e.g. frontmatter only):
            # drop its old chunks so the index can't go stale
            if store.indexed_hash(doc["path"]) is not None:
                store.delete_file(doc["path"])
                print(f"  - {Path(doc['path']).name}: now empty, removed old chunks")
            continue
        texts = [c["text"] for c in chunks]
        chashes, reuse = store.reuse_map(doc["path"], texts)
        missing = [i for i, h in enumerate(chashes) if h not in reuse]
        new_vecs = embedder.embed([texts[i] for i in missing]) if missing else []
        vectors = [None] * len(chunks)
        for i, h in enumerate(chashes):
            if h in reuse:
                vectors[i] = reuse[h]
        for i, v in zip(missing, new_vecs):
            vectors[i] = v
        store.upsert_chunks(chunks, vectors, doc["path"], doc["hash"],
                            doc["tags"], doc["links"], doc["mtime"],
                            chashes=chashes)
        reused_n = len(chunks) - len(missing)
        note = f" (reused {reused_n} embeddings)" if reused_n else ""
        print(f"  + {Path(doc['path']).name}: {len(chunks)} chunks{note}")
    mode = " (forced)" if force else ""
    print(f"Done{mode}: {added} added / {updated} updated / {skipped} unchanged — "
          f"{store.count()} chunks in store")


def cmd_search(cfg, query: str, tag: str | None = None, rerank: bool | None = None,
               path_contains: str | None = None, since: float | None = None,
               exact: str | None = None, rerank_with: str | None = None,
               as_of: str | None = None, scope: str | None = None,
               include_history: bool = False) -> None:
    # blank queries reach the embedding endpoint as "" and come back as a raw
    # provider 400 — the MCP layer rejects them, the CLI entry did not
    if not (query or "").strip():
        sys.exit("loci: empty query — pass the text to search for")
    moment = _moment(as_of)
    embedder, store = build(cfg)
    hits = make_retriever(cfg, embedder, store).search(
        query, tag=tag, rerank=rerank, path_contains=path_contains,
        since=since, exact=exact, rerank_with=rerank_with, as_of=as_of,
        scope=scope, include_history=include_history)
    if not hits:
        print("(no results)" if not scope else f"(no results in scope {scope!r})")
        return
    print(_moment_line(moment, scope))
    for i, h in enumerate(hits, 1):
        where = f" > {h['section']}" if h["section"] else ""
        sim = f"similarity {1 - h['distance']:.3f}" if h["distance"] is not None else "hybrid hit"
        print(f"[{i}] {h['source']}{where}  ({sim}){_state(h)}")
        print(f"    {h['text'][:120].replace(chr(10), ' ')}...")


def _moment(as_of: str | None):
    """`--as-of` as an instant; a value that is not a date is an error, not now."""
    from loci.timeline import parse_query_instant
    return parse_query_instant(as_of) if as_of else None


def _moment_line(moment, scope: str | None) -> str:
    parts = []
    if moment:
        parts.append(f"as of {moment.date().isoformat()} (UTC)")
    if scope:
        parts.append(f"project {scope}")
    return f"({', '.join(parts)})" if parts else ""


def _state(hit: dict) -> str:
    return "" if hit.get("validity") in (None, "valid", "untracked") else \
        f"  [{hit['validity'].replace('_', ' ')}]"


def cmd_ask(cfg, question: str, rerank: bool | None = None,
            path_contains: str | None = None, since: float | None = None,
            verify: bool = False, rerank_with: str | None = None,
            rewrite: bool | None = None, as_of: str | None = None,
            scope: str | None = None, include_history: bool = False) -> None:
    if not (question or "").strip():       # same blank-query guard as search
        sys.exit("loci: empty question — pass the text to ask about")
    from loci.retriever import Retriever, answer, verify_answer
    embedder, store = build(cfg)
    retriever = make_retriever(cfg, embedder, store)
    options = {}
    if as_of is not None or scope is not None or include_history:
        options = {"as_of": as_of, "scope": scope, "include_history": include_history}
    hits = retriever.search(question, rerank=rerank,
                            path_contains=path_contains, since=since,
                            rerank_with=rerank_with, rewrite=rewrite, **options)
    if not hits:
        print("(nothing relevant in the knowledge base)")
        return
    moment = _moment(as_of)
    note = _moment_line(moment, scope)
    if note:
        print(note)
    from loci import supersede
    supersede.annotate(hits, supersede.table_for(cfg.sources, cfg.memories.get("path", "")))
    stale = [h for h in hits if h.get("superseded_by")]
    if stale:
        print("(note: %d excerpt(s) are superseded — see `loci history`)\n"
              % len(stale))
    print("Answer:\n")
    if moment:
        reply = answer(cfg.llm, question, hits,
                       moment=moment.date().isoformat())
    else:
        reply = answer(cfg.llm, question, hits)
    print(reply)
    from loci.citations import save_last_ask
    save_last_ask(cfg.store["path"], question, hits)
    if verify:
        print("\n" + verify_answer(cfg.llm, question, reply, hits))


def cmd_history(cfg, name: str, as_of: str | None = None,
                as_json: bool = False) -> None:
    """Walk a decision's supersession chain, oldest first.

    Reads `supersedes` / `effective` from note frontmatter — no LLM, no
    database. Answers both "what should I do now?" and "why did it change?".
    With --as-of it shows what was in force at that instant instead.
    """
    from datetime import datetime, timezone
    from loci import supersede
    moment = _moment(as_of)
    if as_of and moment is None:
        sys.exit("loci: --as-of needs a date, e.g. 2026-03-15")
    table = supersede.table_for(cfg.sources, cfg.memories.get("path", ""))
    collisions = supersede.collisions(table)
    if collisions and not as_json:
        for stem, others in collisions.items():
            print(f"(ambiguous: {stem!r} names {len(others) + 1} files; "
                  f"showing {table[stem]['path']} only)")
    if not table:
        print("(no supersession history — add `supersedes: <note>` and "
              "`effective: YYYY-MM-DD` to a note's frontmatter)")
        return
    stem = name.lower()
    matches = [k for k in table if k.lower() == stem] or \
              [k for k in table if stem in k.lower()]
    if not matches:
        print(f"(no note matching '{name}' in the supersession history)")
        print("known chains: " + ", ".join(sorted(table)))
        return
    from loci.timeline import Timeline, status_of
    roots = {str(Path(r).resolve()) for r in [cfg.memories["path"]] +
             [str(src["path"]) for src in cfg.sources if src.get("path")]}
    timeline = Timeline(roots)
    records = timeline.records()
    for key in matches:
        line = supersede.chain(table, key)
        current = supersede.current_of(table, key)
        if as_json:
            print(json.dumps({
                "name": key,
                "as_of": as_of[:10] if as_of else None,
                "path": table[key]["path"],
                "chain": [dict(entry, status=status_of(
                    records, entry.get("path", ""), moment or datetime.now(timezone.utc)))
                          for entry in line],
                "current": current["stem"] if current else None,
                "ambiguous": collisions.get(key, [])}, ensure_ascii=False, indent=2))
            continue
        print(f"{table[key]['path']}")
        print(supersede.describe(line))
        if moment:
            # One line per statement in the timeline, in effect order — the
            # same resolution search uses, so history and answers agree.
            for rec in sorted(records, key=lambda r: r.effective):
                if rec.subject.lower() != key.lower() \
                        and Path(rec.path).stem.lower() != key.lower():
                    continue
                state = status_of(records, rec.path, moment)
                print(f"  {as_of[:10]}: {rec.value!r} — {state}"
                      + (f" (since {rec.effective.date()})"
                         if rec.effective.year > 1 else ""))
        elif current and current["stem"] != key:
            when = f" (effective {current['effective']})" if current["effective"] else ""
            print(f"\ncurrent decision: {current['stem']}{when}")
        print()


def cmd_governance(cfg, as_json: bool, stale_days: int | None) -> None:
    """Read-only lifecycle scan: what in this corpus can no longer be trusted."""
    from loci import citations, governance
    cited = citations.load_citations(cfg)
    findings = governance.scan(cfg, stale_days=stale_days, cited=cited)
    if as_json:
        print(json.dumps(findings, ensure_ascii=False, indent=2))
        return
    print(governance.report(findings))


def cmd_capture(cfg, args) -> int:
    """Propose memories from an exported conversation. Nothing is sent to the
    model until the person running this has seen what would be sent."""
    from loci import capture as capture_mod
    mode = capture_mod.resolve_mode(cfg, args.source)
    messages = []
    for n, line in enumerate(Path(args.file).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            raise SystemExit(f"{args.file}:{n}: each line needs a text field")
        messages.append({"id": str(row.get("id") or f"{args.file}-{n}"),
                         "role": "user" if row.get("role", "user") == "user" else "assistant",
                         "at": str(row.get("at", "")), "text": row["text"]})
    users = sum(m["role"] == "user" for m in messages)
    withheld = sum(capture_mod.is_sensitive(m["text"]) for m in messages if m["role"] == "user")
    preview = {"mode": mode, "source": args.source, "messages": len(messages),
               "from_user": users, "withheld_locally": withheld,
               "model": cfg.llm.get("model"), "endpoint": cfg.llm.get("base_url"),
               "dry_run": args.dry_run}
    if args.json:
        print(json.dumps(preview, ensure_ascii=False, indent=2))
    else:
        print(f"{len(messages)} message(s), {users} from the user; "
              f"{withheld} withheld locally (credential)")
        print(f"mode: {mode}; model: {cfg.llm.get('model')} at {cfg.llm.get('base_url')}")
    if mode == "off":
        if not args.json:
            print("capture is off for this entry point: set [capture] mode to enable it")
        return 0
    if args.dry_run:
        if not args.json:
            print("dry run: nothing was sent to the model")
        return 0
    if not args.yes:
        if not args.json:
            print("re-run with --yes to send the user's messages to that model")
        return 3
    report = capture_mod.CaptureService(cfg).submit(
        messages, scope=args.scope, source=args.source)
    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(report.summary())
    return 0 if report.status in ("ok", "no_candidates") else 1


def cmd_review(cfg, args) -> int:
    """List, accept or reject held memory candidates."""
    from loci import capture as capture_mod
    service = capture_mod.CaptureService(cfg)
    if args.review_cmd == "list":
        rows = service.store.list(args.status or "pending")
        if args.json:
            print(json.dumps([c.as_dict() for c in rows], ensure_ascii=False, indent=2))
            return 0
        if not rows:
            print(f"no {args.status or 'pending'} candidates")
            return 0
        for c in rows:
            print(f"{c.id}  [{c.status}]  {c.subject} {c.predicate} {c.value}")
            print(f"            \"{c.evidence}\"")
            if c.reason:
                print(f"            held: {c.reason}")
        return 0
    wanted = args.ids or ([] if args.all else None)
    if wanted is None:
        raise SystemExit("name candidate ids, or pass --all")
    rows = [c for c in service.store.list("all")
            if c.status in ("pending", "pending_index")
            and (args.all or c.id in wanted)]
    done = 0
    for c in rows:
        if args.review_cmd == "accept":
            service.accept(c.id)
            state = service.store.get(c.id).status
            print(f"{c.id}  {state}" + ("  → " + (service.store.get(c.id).reason or "")
                                        if state == "pending_index" else ""))
        else:
            service.reject(c.id)
            print(f"{c.id}  rejected")
        done += 1
    if not done and not args.all:
        raise SystemExit("no pending candidate has that id")
    return 0


def cmd_quality(cfg, pin: bool, window: int) -> None:
    """Retrieval health over the query log, against a pinned baseline."""
    from loci import quality
    if pin:
        snap = quality.pin(cfg, window)
        print(f"pinned baseline -> {quality.baseline_path(cfg)}")
        print(f"  {snap['queries']} queries, zero-hit {snap['zero_hit_rate']:.1%}, "
              f"bad-answer {snap['bad_rate']:.1%}")
        return
    result = quality.compare(cfg, window)
    print(quality.report(result))
    if result["alerts"]:
        raise SystemExit(1)


def cmd_feedback(cfg, verdict: str) -> None:
    """Rate the chunks used in the last ask; bad ratings down-weight chunks."""
    last = Path(cfg.store["path"]) / ".last_ask.json"
    fb = Path(cfg.store["path"]) / "feedback.jsonl"
    if not last.exists():
        print("(no recent ask to rate — run `loci ask` first)")
        return
    try:
        data = json.loads(last.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        print("(last-ask record is corrupted — ask again, then rate)")
        return
    if not data.get("chunk_ids"):
        print("(last ask had no chunks to rate — ask again with hits)")
        return
    with fb.open("a", encoding="utf-8") as f:
        for cid in data.get("chunk_ids", []):
            f.write(json.dumps({"chunk_id": cid, "query": data.get("query", ""),
                                "verdict": verdict, "ts": time.time()},
                               ensure_ascii=False) + "\n")
    print(f"recorded {verdict} feedback for {len(data.get('chunk_ids', []))} chunk(s)")


def cmd_chat(cfg) -> None:
    from loci.retriever import answer
    embedder, store = build(cfg)
    retriever = make_retriever(cfg, embedder, store)
    history: list[dict] = []
    print("chat — ask your knowledge base; /clear resets context, /exit quits")
    while True:
        try:
            q = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not q:
            continue
        if q in ("/exit", "/quit"):
            return
        if q == "/clear":
            history.clear()
            print("(context cleared)")
            continue
        hits = retriever.search(q)
        reply = None
        if not hits:
            print("brain> (nothing relevant in the knowledge base)")
        else:
            reply = answer(cfg.llm, q, hits, history=history)
            history.extend([{"role": "user", "content": q},
                            {"role": "assistant", "content": reply}])
            del history[:-8]  # keep the last four turns
            print(f"brain> {reply}\n")
        # What the person said is worth capturing whether or not the knowledge
        # base could answer: it used to be skipped on a miss, which is exactly
        # when a new fact is most likely to be the thing missing.
        _capture_from_chat(cfg, q, reply)


def _capture_from_chat(cfg, question: str, reply: str | None) -> None:
    from loci import capture as capture_mod
    try:
        mode = capture_mod.resolve_mode(cfg, "chat")
        if mode == "off":
            return
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        event = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        messages = [{"id": f"chat-{event}", "role": "user", "at": stamp, "text": question}]
        if reply:
            messages.append({"id": f"chat-{event}-reply", "role": "assistant",
                             "at": stamp, "text": reply})
        report = capture_mod.CaptureService(cfg).submit(messages, source="chat")
        text = report.summary()
        if text != "nothing to remember":
            print(f"  ({text})")
    except Exception as exc:                     # noqa: BLE001 - never break the chat
        print(f"  (not captured: {type(exc).__name__})")


def cmd_watch(cfg) -> None:
    from loci.watcher import cmd_watch as watch
    watch(cfg)


def cmd_remember(cfg, text: str, title: str | None = None,
                 tags: str | None = None) -> None:
    from loci.memories import index_memory_file, write_memory
    mem_dir = (cfg.memories or {}).get("path", "./memories")
    tag_list = [t.strip() for t in (tags or "").split(",") if t.strip()]
    path = write_memory(mem_dir, text, title=title, tags=tag_list)
    try:
        n = index_memory_file(cfg, path)
        print(f"remembered: {path} ({n} chunks, searchable now)")
    except SystemExit as e:
        # embedding model changed: the note is safe on disk. SystemExit is not
        # an Exception, so it used to leave here unchecked — nothing said the
        # note had been written, and its guidance names a flag this command
        # does not have
        print(f"stored: {path}")
        print(f"not indexed ({e}) — run `loci ingest --force` to rebuild the "
              "index; this note is indexed along with it")
    except Exception as e:
        print(f"stored: {path}")
        print(f"not indexed yet ({type(e).__name__}: {e}) — run `loci ingest` later")


def resolve_port(flag, cfg) -> int:
    """The port serve-http listens on: `--port` wins, else [http] port.

    `--port 0` asks the OS for a free port — it is the escape hatch the
    bind-conflict message recommends — and an `args.port or ...` fallback
    is falsy for 0, so the flag used to be silently replaced by the
    configured port: the very port that was already taken."""
    raw = flag if flag is not None else cfg.http.get("port", 8765)
    try:
        port = int(raw)
    except (TypeError, ValueError):
        sys.exit(f"loci: [http] port must be an integer (got {raw!r})")
    if not 0 <= port <= 65535:
        sys.exit(f"loci: port must be between 0 and 65535 (got {port})")
    return port


def cmd_forget(cfg, query: str) -> None:
    """Retire memories matching `query`: file to .trash, chunks out of the index.

    The governance report kept pointing at this command ("drop it from the
    index (loci forget) and keep the file for history") and it did not
    exist. Same effect as brain_forget over MCP."""
    if not str(query or "").strip():
        # an empty query matches every memory
        sys.exit("loci: forget needs a query — it retires the memories whose "
                 "name or content match it")
    from loci.memories import find_memories, forget_memory
    mem_dir = (cfg.memories or {}).get("path", "./memories")
    matches = find_memories(mem_dir, query)
    if not matches:
        print(f"(no memory matching '{query}')")
        return
    _, store = build(cfg)
    moved = forget_memory(mem_dir, query)
    for p in matches:                      # chunks are keyed by the note's original path
        store.delete_file(str(p.resolve()))
    print("forgot:")
    for dest in moved:
        print(f"  - {dest}")


def cmd_wiki(cfg, topic: str, k: int | None = None) -> None:
    # `loci wiki` with no topic used to send None into the retriever
    if not str(topic or "").strip():
        sys.exit("loci: wiki needs a topic — `loci wiki <topic>`\n"
                 "       (not sure where to start? `loci wiki --suggest` lists candidates)")
    if k is not None and k < 1:
        # `k or 12` read an explicit 0 as "no k" and distilled the default
        sys.exit("loci: -k is how many source excerpts to distill — 1 or more")
    from loci.wiki import generate_wiki_page
    embedder, store = build(cfg)
    try:
        r = generate_wiki_page(cfg, topic, k=k if k is not None else 12)
    except LookupError as e:
        print(str(e))
        return
    print(f"wiki page: {r['path']}")
    print(f"distilled {r['sources']} excerpts -> {r['chunks']} chunks (indexed)")
    body = Path(r["path"]).read_text(encoding="utf-8")
    print()
    print("\n".join(body.splitlines()[:12]))


def cmd_sync(cfg, direction: str) -> None:
    import subprocess as _sp
    remote = (cfg.sync or {}).get("remote", "")
    if not remote:
        print("set [sync] remote = 'git@...' in config.toml first")
        return

    failures = 0

    def git(dp, *args, ok_when_nothing_to_commit=False):
        """Returns "ok" | "nothing" (clean tree on commit) | "fail"."""
        r = _sp.run(["git", *args], cwd=str(dp), capture_output=True, text=True)
        if r.returncode == 0:
            return "ok"
        out = (r.stdout or "") + (r.stderr or "")
        if ok_when_nothing_to_commit and "nothing to commit" in out:
            return "nothing"
        tail = out.strip().splitlines()[-1][:140] if out.strip() else f"exit {r.returncode}"
        print(f"    git {args[0]} failed: {tail}")
        return "fail"

    for key, name in [("memories", "memories"), ("wiki", "wiki")]:
        dp = Path(str(getattr(cfg, key)["path"])).expanduser().resolve()
        dp.mkdir(parents=True, exist_ok=True)
        if not (dp / ".git").exists():
            git(dp, "init", "-b", "main")
            git(dp, "remote", "add", "origin", f"{remote}-{name}")
        if direction == "push":
            git(dp, "add", "-A")
            status = git(dp, "commit", "-m", "loci sync",
                         ok_when_nothing_to_commit=True)
            if status == "nothing":
                print(f"  {name}: nothing to commit")   # clean tree: fine
            elif status == "ok" and git(dp, "push", "-u", "origin", "main") == "ok":
                print(f"  {name}: pushed")
            else:
                print(f"  {name}: push failed")
                failures += 1
        else:
            if git(dp, "pull", "origin", "main") == "ok":
                print(f"  {name}: pulled")
            else:
                failures += 1
    if failures:
        print(f"sync finished with {failures} error(s)")
        sys.exit(1)


def cmd_bench(cfg, cases_file: str, k: int = 5, tokenizer: str | None = None) -> None:
    import json as _json
    p = Path(cases_file)
    if not p.exists():
        print(f"cases file not found: {cases_file}")
        return
    cases = []
    for l in p.read_text(encoding="utf-8").splitlines():
        if not l.strip():
            continue
        try:
            row = _json.loads(l)
        except _json.JSONDecodeError:
            print(f"  [warn] skipping malformed case line: {l[:60]}")
            continue
        if isinstance(row, dict) and row.get("query") and row.get("expect"):
            cases.append(row)
        else:
            print(f"  [warn] skipping case without query/expect: {str(row)[:60]}")
    embedder, store = build(cfg)
    retriever = make_retriever(cfg, embedder, store)
    if tokenizer:   # per-run override for A/B comparisons
        retriever.bm25_tokenizer = tokenizer
    for label, hybrid in [("vector-only", False), ("hybrid", True)]:
        retriever.hybrid = hybrid
        ok = 0
        for case in cases:
            hits = retriever.search(case["query"])[:k]
            good = any(case["expect"].lower() in h["source"].lower() for h in hits)
            ok += good
            top1 = hits[0]["source"].replace("\\", "/").split("/")[-1] if hits else "-"
            mark = "Y" if good else "x"   # plain ASCII: 3.11 forbids \u escapes in f-strings
            print(f"  [{mark}] {case['query'][:48]:<50} top1={top1}")
        print(f"  {label}: {ok}/{len(cases)}")


def cmd_wiki_suggest(cfg, min_chunks: int = 4, top: int = 8) -> None:
    from loci.wiki import suggest_topics
    suggestions = suggest_topics(cfg, min_chunks=min_chunks, top=top)
    if not suggestions:
        print("(no wiki-worthy topics found)")
        return
    print(f"Wiki-worthy topics (\u2265 {min_chunks} chunks):")
    for t in suggestions:
        print(f"  {t['term']:<30} {t['chunks']:>4} chunks")


def cmd_graph(cfg, action: str, entity: str | None = None,
             force: bool = False) -> None:
    from loci import graph as g
    if action == "build":
        if not cfg.llm.get("api_key"):
            print("graph build needs an LLM key (config.toml [llm])")
            return
        r = g.build_graph(cfg, force=force)
        print(f"graph: {r['files']} file(s) processed, +{r['new']} edges "
              f"→ {r['edges']} edges / {r['entities']} entities "
              f"({g.graph_path(cfg)})")
    elif action == "show":
        if not entity:
            # no entity: list hub entities
            r = g.query_graph(cfg, "")
            if not r["hubs"]:
                print("(graph is empty — run `loci graph build` first)")
                return
            print("top entities:")
            for h in r["hubs"]:
                print(f"  {h['name']:<24} {h['degree']:>3} edges")
            return
        r = g.query_graph(cfg, entity)
        if not r["out"] and not r["in"]:
            print(f"(no relations for '{entity}' — run `loci graph build`, "
                  f"or check the spelling)")
            return
        for e in r["out"]:
            src = f"  [{Path(e['source']).name}]" if e.get("source") else ""
            print(f"  {e['s']} --{e['p']}--> {e['o']}{src}")
        for e in r["in"]:
            src = f"  [{Path(e['source']).name}]" if e.get("source") else ""
            print(f"  {e['o']} <--{e['p']}-- {e['s']}{src}")


def cmd_links(cfg, name: str) -> None:
    _, store = build(cfg)
    graph = store.link_map()

    def note_stem(path: str) -> str:
        return Path(path).stem.lower()

    matches = [p for p in graph if name.lower() in note_stem(p) or name.lower() == note_stem(p)]
    if not matches:
        matches = [p for p, links in graph.items()
                   if any(name.lower() in t.lower() for t in links.split(",") if t)]
    if not matches:
        print(f"(no note matching '{name}' in the index)")
        return
    for path in matches:
        outbound = [t for t in graph.get(path, "").split(",") if t]
        stem = note_stem(path)
        # inbound = notes whose link targets equal this note's stem exactly
        # (Obsidian semantics); substring matching would make short stems
        # like "a" match almost every target
        inbound = [p for p, links in graph.items() if p != path and any(
            t.strip().lower() == stem for t in links.split(",") if t.strip())]
        print(f"{path}")
        if outbound:
            print("  links to:")
            for t in outbound:
                print(f"    -> {t}")
        if inbound:
            print("  linked from:")
            for p in sorted(inbound):
                print(f"    <- {p}")
        if not outbound and not inbound:
            print("  (no links either way)")


def cmd_export(cfg, out: str) -> None:
    """Export the whole index to JSONL for the native build (`loci import`)."""
    _, store = build(cfg)
    r = store.dump(out)
    print(f"exported {r['chunks']} chunks -> {r['path']}")
    if not r["chunks"]:
        print("  (the index is empty — nothing to migrate)")
    print("next: in the native build, `loci import " + r["path"] + "`")


def cmd_state(cfg, action: str, type_: str, key: str, data: str) -> None:
    """Exact-key structured state (task snapshots, entity records).

    Retrieved by key, never by semantic search — see `state` in the README
    for the boundary between this and `loci remember`.
    """
    from loci import state
    if action == "save":
        raw = Path(data).read_text(encoding="utf-8") if data.startswith("@") else data
        try:
            parsed = json.loads(raw)
        except ValueError as e:
            raise SystemExit(f"data is not valid JSON: {e}")
        try:
            print(state.save(cfg, type_, key, parsed))
        except (ValueError, OSError) as e:   # a scalar, an oversized record, a full disk
            raise SystemExit(f"loci: cannot save {type_}/{key or '?'}: {e}")
    elif action == "get":
        found = state.get(cfg, type_, key)
        if found is None:
            raise SystemExit(f"(no {type_}/{key})")
        print(json.dumps(found, ensure_ascii=False, indent=2))
    elif action == "list":
        rows = state.list_records(cfg, type_ or "")
        if not rows:
            print("(state store is empty)")
            return
        for r in rows:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["mtime"]))
            print(f"{when}  {r['type']}/{r['key']}  {r['bytes']}B")
    elif action == "del":
        print("deleted" if state.delete(cfg, type_, key) else f"(no {type_}/{key})")


def cmd_memory_health(cfg, as_json: bool) -> None:
    """Which memory notes earn their keep: citations, corrections, age."""
    from loci import citations
    rows = citations.health(cfg)
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    if not rows:
        print("(no memory notes yet — loci remember writes them)")
        return
    print(f"{len(rows)} memory note(s), most-cited first")
    print(f"{'cited':>5}  {'corr':>4}  {'age(d)':>6}  {'last-cited':>10}  flags  file")
    for r in rows:
        last = f"{r['last_cited_days_ago']:.1f}" if r["last_cited_days_ago"] is not None else "-"
        print(f"{r['citations']:>5}  {r['corrections']:>4}  {r['age_days']:>6.1f}  "
              f"{last:>10}  {','.join(r['flags']) or '-':<6} {r['file']}")


def cmd_stats(cfg) -> None:
    _, store = build(cfg)
    hybrid = "on" if cfg.retrieval["hybrid"] else "off"
    print(f"store      : {cfg.store['path']}  ({store.count()} chunks)")
    print(f"models     : {cfg.embed['model']} (embed) / {cfg.llm['model']} (llm)")
    print(f"retrieval  : hybrid {hybrid} (rrf_k={cfg.retrieval['rrf_k']}), "
          f"top_k={cfg.top_k['search']}")
    per_source = store.per_source()
    if not per_source:
        print("sources    : (index is empty — run `ingest` first)")
        return
    width = max(len(p) for p in per_source)
    print("sources    :")
    for path, n in per_source.items():
        print(f"  {path:<{width}}  {n:>5} chunks")


def cmd_harness(cfg, summarize: bool = False, force: bool = False,
                as_json: bool = False) -> None:
    """Per-harness memory stats; optionally refresh the summary notes first."""
    from loci import harness as harness_mod
    harnesses = harness_mod.load_harnesses(cfg)
    if summarize and harnesses:
        for r in harness_mod.summarize_all(cfg, harnesses, force=force):
            detail = r.get("error", "")
            print(f"  {r['harness']}: {r['status']}"
                  + (f" ({detail})" if detail else ""))
        print()
    _, store = build(cfg)
    rows = harness_mod.stats(cfg, store, harnesses)
    if as_json:
        import json
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        print(harness_mod.stats_table(rows))


def cmd_doctor(cfg) -> int:
    checks: list[tuple[str, bool, str]] = []
    # the path config.load() actually used — with LOCI_HOME set, a cwd-based
    # check would report "missing" while everything else clearly works
    used = getattr(cfg, "config_path", "config.toml")
    checks.append(("config file", Path(used).exists(),
                   f"{used} found" if Path(used).exists()
                   else f"{used} missing (cp config.example.toml config.toml)"))
    for name, section in (("llm key", cfg.llm), ("embed key", cfg.embed)):
        checks.append((name, bool(section.get("api_key")),
                       "configured" if section.get("api_key") else "missing"))
    for src in cfg.sources:
        from pathlib import Path as P
        ok = P(src["path"]).expanduser().exists()
        checks.append(("source dir", ok, src["path"]))

    try:
        import chromadb  # noqa: F401
        checks.append(("chromadb import", True, chromadb.__version__))
    except Exception as e:  # pragma: no cover
        checks.append(("chromadb import", False, str(e)))

    from loci import loaders
    if loaders.HAS_PDF_TABLES:
        checks.append(("pdf tables", True, "pymupdf4llm installed — tables become markdown"))
    elif loaders.HAS_PDF:
        checks.append(("pdf tables", None,
                       "pymupdf4llm not installed — plain text only, no tables "
                       "(pip install 'loci[pdf]')"))
    else:
        checks.append(("pdf support", None,
                       "no pdf loader installed — .pdf sources are skipped "
                       "(pip install 'loci[pdf]')"))
    if loaders.HAS_OCR:
        checks.append(("ocr support", True, "rapidocr installed — images & scanned PDFs indexed"))
    else:
        checks.append(("ocr support", None,
                       "rapidocr not installed — .png/.jpg and scanned PDFs are skipped "
                       "(pip install 'loci-rag[ocr]')"))
    if loaders.HAS_DOCX:
        checks.append(("docx support", True, "python-docx installed"))
    else:
        checks.append(("docx support", None,
                       "python-docx not installed — .docx sources are skipped "
                       "(pip install 'loci[docx]')"))

    if cfg.embed.get("api_key"):
        try:
            embedder, store = build(cfg)
            dim = len(embedder.embed(["ping"])[0])
            checks.append(("embed endpoint", True, f"reachable, dim={dim}"))
            checks.append(("vector store", True, f"{store.count()} chunks"))
        except Exception as e:
            checks.append(("embed endpoint", False, str(e)[:120]))
    if cfg.llm.get("api_key"):
        try:
            from openai import OpenAI
            client = OpenAI(base_url=cfg.llm["base_url"], api_key=cfg.llm["api_key"])
            r = client.chat.completions.create(
                model=cfg.llm["model"],
                messages=[{"role": "user", "content": "ping"}], max_tokens=1)
            checks.append(("llm endpoint", bool(r),
                           f"{cfg.llm['model']} reachable"))
        except Exception as e:
            checks.append(("llm endpoint", False, str(e)[:120]))

    failed = 0
    for name, ok, detail in checks:
        if ok is None:  # advisory, not a failure
            mark = "i"
        else:
            mark = "✓" if ok else "✗"
            if not ok:
                failed += 1
        print(f"  {mark} {name:<16} {detail}")
    print(f"\n{len(checks) - failed}/{len(checks)} checks passed"
          + ("" if not failed else " — fix the ✗ items above"))
    # which build is answering, so "did my upgrade land?" is one look away
    print(f"loci {__version__} · python {platform.python_version()}"
          f" · {platform.system().lower()}")
    return 1 if failed else 0


def _tolerant_output() -> None:
    """Piped/redirected stdout uses the console's legacy encoding: the ANSI
    code page on Windows (cp936…), or plain ASCII in a C-locale container
    (docker without LANG) — and loci prints CJK and emoji harness icons as a
    matter of course, so `loci harness --json > x.json` would die mid-print
    with UnicodeEncodeError. Degrade unencodable characters to backslash
    escapes instead of crashing; UTF-8 streams pass through untouched."""
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, "encoding", "") or "").lower().replace("-", "")
        if enc and enc != "utf8" and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="backslashreplace")
            except (OSError, ValueError):
                pass


def main() -> None:
    _tolerant_output()
    parser = argparse.ArgumentParser(
        description="loci — Q&A over your personal knowledge base")
    parser.add_argument("--version", action="version",
                        version=f"loci {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ingest = sub.add_parser("ingest", help="scan source directories and incrementally index them")
    p_ingest.add_argument("--force", action="store_true",
                          help="re-embed everything, ignoring content hashes")

    p_search = sub.add_parser("search", help="retrieval only (no LLM call)")
    p_search.add_argument("query")
    p_search.add_argument("--vault", metavar="DIR",
                          help="search Markdown offline, without config or a saved index")
    p_search.add_argument("--json", action="store_true", help="JSON results with --vault")
    p_search.add_argument("--tag", help="filter hits by frontmatter tag")
    p_search.add_argument("--in", dest="path_contains", metavar="PATH",
                          help="only hits whose source path contains this substring")
    p_search.add_argument("--since", metavar="DATE", type=parse_since,
                          help="only files modified on/after DATE (YYYY-MM-DD or YYYY-MM)")
    p_search.add_argument("-e", "--exact", metavar="PHRASE",
                          help="only hits containing this exact phrase")
    p_search.add_argument("--as-of", dest="as_of", metavar="DATE",
                          help="what was true at that date (2026-03-15)")
    p_search.add_argument("--scope", help="only facts recorded for this project")
    p_search.add_argument("--include-history", dest="include_history",
                          action="store_true", help="keep replaced and expired notes, each labelled")
    p_search.add_argument("-k", type=int, help="override top_k")
    p_search.add_argument("--rerank", nargs="?", const=True, default=None,
                          metavar="PROVIDER", help="rerank candidates; optional "
                          "value llm|local overrides [retrieval] rerank_provider")

    p_ask = sub.add_parser("ask", help="retrieval + LLM answer with citations")
    p_ask.add_argument("question")
    p_ask.add_argument("--in", dest="path_contains", metavar="PATH",
                       help="scope retrieval to paths containing this substring")
    p_ask.add_argument("--since", metavar="DATE", type=parse_since,
                       help="only files modified on/after DATE (YYYY-MM-DD or YYYY-MM)")
    p_ask.add_argument("--as-of", dest="as_of", metavar="DATE",
                       help="answer as of that date (2026-03-15)")
    p_ask.add_argument("--scope", help="only facts recorded for this project")
    p_ask.add_argument("-k", type=int, help="override top_k")
    p_ask.add_argument("--rerank", nargs="?", const=True, default=None,
                       metavar="PROVIDER", help="rerank candidates; optional "
                       "value llm|local overrides [retrieval] rerank_provider")
    p_ask.add_argument("--verify", action="store_true",
                       help="audit the answer claim-by-claim against the sources")
    p_ask.add_argument("--rewrite", action="store_true",
                       help="LLM-rewrite the query (keyword + translation variants)")

    p_hist = sub.add_parser(
        "history", help="what superseded a decision, and when it took effect")
    p_hist.add_argument("name", help="note name or stem to trace")
    p_hist.add_argument("--as-of", dest="as_of", metavar="DATE",
                        help="what was in force at that date (2026-03-15)")
    p_hist.add_argument("--json", action="store_true",
                        help="structured chain with status per note")

    p_links = sub.add_parser("links", help="show [[wikilink]] outbound/inbound links for a note")
    p_links.add_argument("note", help="note name (stem) to look up")

    p_remember = sub.add_parser("remember", help="store a durable memory note (write + index)")
    p_remember.add_argument("text")
    p_remember.add_argument("--title", help="short title (defaults to first line)")
    p_remember.add_argument("--tags", help="comma-separated extra tags (a 'memory' tag is always added)")

    p_forget = sub.add_parser(
        "forget", help="retire memories matching a query (file to .trash, chunks out of the index)")
    p_forget.add_argument("query", help="matches memory filenames or content")

    p_wiki = sub.add_parser("wiki", help="distill everything the index knows about a topic into a wiki page")
    p_wiki.add_argument("topic", nargs="?", help="the topic (omit with --suggest)")
    p_wiki.add_argument("--suggest", action="store_true", help="suggest wiki-worthy topics")
    p_wiki.add_argument("-k", type=int, help="source excerpts to distill (default 12)")

    sub.add_parser("chat", help="multi-turn Q&A loop with conversation memory")
    sub.add_parser("watch", help="keep the index current by polling sources")
    p_serve = sub.add_parser("serve", help="run the MCP server over stdio (alias for mcp_server.py)")
    p_serve.add_argument("--vault", metavar="DIR",
                         help="expose only read-only Markdown search over a startup snapshot")
    p_graph = sub.add_parser("graph", help="knowledge graph over memories/wiki (build | show)")
    p_graph.add_argument("action", choices=["build", "show"])
    p_graph.add_argument("entity", nargs="?", help="entity to inspect (omit to list hubs)")
    p_graph.add_argument("--force", action="store_true", help="re-extract all files")
    p_fb = sub.add_parser("feedback", help="rate the chunks used in the last ask (good|bad)")
    p_fb.add_argument("verdict", choices=["good", "bad"])

    p_serve_http = sub.add_parser(
        "serve-http", help="run the HTTP REST API (search/ask/remember/stats)")
    p_serve_http.add_argument("--host", default=None,
                              help="bind address (default: [http] host, or 127.0.0.1)")
    p_serve_http.add_argument("--port", type=int, default=None,
                              help="port (default: [http] port, or 8765)")

    p_sync = sub.add_parser("sync", help="sync memories/wiki via git (push or pull)")
    p_sync.add_argument("direction", choices=["push", "pull"])

    p_bench = sub.add_parser("bench", help="run a retrieval benchmark (hit@k) on a cases file")
    p_bench.add_argument("cases", help="JSONL file with {query, expect} per line")
    p_bench.add_argument("-k", type=int, default=5, help="hits per query (default 5)")
    p_bench.add_argument("--tokenizer", default=None,
                         help="BM25 tokenizer override for this run (default|jieba)")

    p_demo = sub.add_parser(
        "demo", help="offline tour over a bundled sample corpus (no config, no key)")
    p_demo.add_argument("--dir",
                        help="where to put the sample notes (default: ./loci-demo-notes)")
    p_demo.add_argument("--reset", action="store_true",
                        help="restore the pristine sample notes, discarding edits")
    p_demo.add_argument("--no-input", action="store_true",
                        help="run the example queries and exit (for scripts and CI)")
    p_demo.add_argument("-k", type=int, help="hits per query (default 3)")

    p_export = sub.add_parser(
        "export", help="write the index to JSONL for the native build's `loci import`")
    p_export.add_argument("out", nargs="?", default="./loci-index.jsonl",
                          help="output file (default: ./loci-index.jsonl)")

    p_state = sub.add_parser(
        "state", help="exact-key structured state (task snapshots, entity records)")
    p_state.add_argument("action", choices=["save", "get", "list", "del"])
    p_state.add_argument("type", nargs="?", default="", help="record namespace")
    p_state.add_argument("key", nargs="?", default="", help="unique id within the type")
    p_state.add_argument("data", nargs="?", default="",
                         help="JSON for save ('{...}' or @file); ignored otherwise")

    p_health = sub.add_parser(
        "memory-health",
        help="which memory notes are cited, corrected, or dead weight")
    p_health.add_argument("--json", action="store_true", help="machine-readable rows")

    p_gov = sub.add_parser(
        "governance",
        help="read-only lifecycle scan: superseded, duplicated, dangling, stale notes")
    p_gov.add_argument("--json", action="store_true", help="machine-readable output")
    p_gov.add_argument("--stale-days", type=int, default=None,
                       help="override [governance] stale_days (default 180)")
    p_cap = sub.add_parser(
        "capture", help="propose memories from an exported conversation (nothing is "
                        "sent to the model without --yes)")
    p_cap.add_argument("--file", required=True, help="JSONL: one {id, role, at, text} per line")
    p_cap.add_argument("--source", choices=["import", "mcp", "chat"], default="import")
    p_cap.add_argument("--scope", default=None, help="the project these facts belong to")
    p_cap.add_argument("--dry-run", action="store_true", help="show what would be sent")
    p_cap.add_argument("--yes", action="store_true", help="send the user's messages to the model")
    p_cap.add_argument("--json", action="store_true")
    p_cap.set_defaults(func=cmd_capture)

    p_rev = sub.add_parser("review", help="held memory candidates: list | accept | reject")
    p_rev.add_argument("review_cmd", choices=["list", "accept", "reject"])
    p_rev.add_argument("ids", nargs="*")
    p_rev.add_argument("--all", action="store_true", help="every pending candidate")
    p_rev.add_argument("--status", default="", help="for list: pending (default) | all")
    p_rev.add_argument("--json", action="store_true")
    p_rev.set_defaults(func=cmd_review)

    p_qual = sub.add_parser(
        "quality",
        help="retrieval health from the query log, compared to a pinned baseline")
    p_qual.add_argument("--pin", action="store_true",
                        help="pin the current window as the known-good baseline")
    p_qual.add_argument("--window", type=int, default=200,
                        help="queries per window (default 200)")
    sub.add_parser("stats", help="show what is in the index")
    p_harness = sub.add_parser(
        "harness", help="per-AI-tool memory stats; optionally refresh summaries")
    p_harness.add_argument("--summarize", action="store_true",
                           help="(re)generate each harness's summary note (LLM)")
    p_harness.add_argument("--force", action="store_true",
                           help="re-summarize even when memories are unchanged")
    p_harness.add_argument("--json", action="store_true",
                           help="machine-readable output")
    sub.add_parser("doctor", help="check config, endpoints, and store health")

    args = parser.parse_args()
    if getattr(args, "vault", None) is not None:
        from loci.offline import format_hits, open_vault, results
        if args.cmd == "search" and any(v is not None for v in
                                         (args.since, args.exact, args.rerank)):
            parser.error("--vault supports --tag, --in, -k and --json only")
        try:
            index = open_vault(args.vault)
            if args.cmd == "serve":
                from loci.mcp_server import serve
                serve(vault=index)
            else:
                hits = results(index, args.query, 5 if args.k is None else args.k,
                               args.tag, args.path_contains)
                print(json.dumps(hits, ensure_ascii=False) if args.json else format_hits(hits))
        except (ValueError, OSError) as error:
            parser.error(str(error))
        return
    if args.cmd == "search" and args.json:
        parser.error("--json requires --vault DIR")
    if args.cmd == "demo":
        # dispatched before config.load(): the point of `loci demo` is that it
        # runs with no config.toml, no credentials and no network
        from loci.demo import run_demo
        sys.exit(run_demo(directory=args.dir, reset=args.reset,
                          interactive=False if args.no_input else None,
                          k=args.k or 3))
    cfg = config.load()
    if getattr(args, "k", None):
        cfg.top_k["search"] = args.k
    raw_rerank = getattr(args, "rerank", None)
    rerank_flag = True if raw_rerank is not None else None  # None = follow config
    rerank_with = raw_rerank if raw_rerank in ("llm", "local") else None
    wants_verify = getattr(args, "verify", False)

    if args.cmd == "ingest":
        cfg.validate()
        cmd_ingest(cfg, force=args.force)
    elif args.cmd == "search":
        cfg.validate()
        cmd_search(cfg, args.query, tag=args.tag, rerank=rerank_flag,
                   path_contains=args.path_contains, since=args.since,
                   exact=args.exact, rerank_with=rerank_with,
                            as_of=args.as_of, scope=args.scope,
                            include_history=args.include_history)
    elif args.cmd == "ask":
        cfg.validate()
        cmd_ask(cfg, args.question, rerank=rerank_flag,
                path_contains=args.path_contains, since=args.since,
                rerank_with=rerank_with, verify=wants_verify,
                rewrite=True if getattr(args, "rewrite", False) else None,
                       as_of=args.as_of, scope=args.scope)
    elif args.cmd == "chat":
        cfg.validate()
        cmd_chat(cfg)
    elif args.cmd == "history":
        cmd_history(cfg, args.name, as_of=args.as_of,
                    as_json=getattr(args, "json", False))
    elif args.cmd == "links":
        cmd_links(cfg, args.note)
    elif args.cmd == "remember":
        cmd_remember(cfg, args.text, title=args.title, tags=args.tags)
    elif args.cmd == "forget":
        cmd_forget(cfg, args.query)
    elif args.cmd == "graph":
        cmd_graph(cfg, args.action, entity=args.entity, force=args.force)
    elif args.cmd == "governance":
        cmd_governance(cfg, args.json, args.stale_days)
    elif args.cmd == "capture":
        raise SystemExit(cmd_capture(cfg, args))
    elif args.cmd == "review":
        raise SystemExit(cmd_review(cfg, args))
    elif args.cmd == "quality":
        cmd_quality(cfg, args.pin, args.window)
    elif args.cmd == "feedback":
        cmd_feedback(cfg, args.verdict)
    elif args.cmd == "serve-http":
        cfg.validate()
        from loci.http_api import run_server
        host = args.host or cfg.http.get("host") or "127.0.0.1"
        run_server(cfg, host, resolve_port(args.port, cfg))
    elif args.cmd == "sync":
        cmd_sync(cfg, args.direction)
    elif args.cmd == "bench":
        cmd_bench(cfg, args.cases, k=args.k, tokenizer=args.tokenizer)
    elif args.cmd == "wiki":
        if getattr(args, "suggest", False):
            cmd_wiki_suggest(cfg)              # lexical over the store: no keys needed
        else:
            cfg.validate()                     # reaches embed and llm, like search/ask
            cmd_wiki(cfg, args.topic, k=args.k)
    elif args.cmd == "watch":
        cfg.validate()
        cmd_watch(cfg)
    elif args.cmd == "serve":
        from loci.mcp_server import serve
        serve()
    elif args.cmd == "export":
        cmd_export(cfg, args.out)
    elif args.cmd == "state":
        cmd_state(cfg, args.action, args.type, args.key, args.data)
    elif args.cmd == "memory-health":
        cmd_memory_health(cfg, getattr(args, "json", False))
    elif args.cmd == "stats":
        cmd_stats(cfg)
    elif args.cmd == "harness":
        cmd_harness(cfg, summarize=args.summarize, force=args.force,
                    as_json=args.json)
    elif args.cmd == "doctor":
        sys.exit(cmd_doctor(cfg))


if __name__ == "__main__":
    main()
