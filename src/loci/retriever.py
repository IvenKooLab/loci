"""Retrieval: vector search fused with BM25 via Reciprocal Rank Fusion,
LLM reranking and answer verification, and grounded answer synthesis."""
from __future__ import annotations

import re
from pathlib import Path

from openai import OpenAI

from loci.bm25_cache import BM25Cache
from loci.reranker import local_rerank

SYSTEM_PROMPT = (
    "You are a Q&A assistant over the user's personal knowledge base. "
    "Answer only from the provided excerpts; if they don't contain the answer, "
    "say so plainly — do not invent. End your reply with a list of citations "
    "in the form [source: file path > section]."
)


# Identifiers are the queries semantic ranking serves worst: `user_id`,
# `user-id` and `user id` carry the same words but mean different things, and
# an embedding sees all three as "about users". A literal match is the honest
# signal, so an identifier-shaped query gets one — additive only, it promotes
# chunks that contain the exact string and never removes a result.
_IDENTIFIER_QUERY = re.compile(
    r"[A-Za-z0-9]+(?:[-_.:/]{1,2}[A-Za-z0-9]+)+"      # user_id, api/v2, a.b.c, ns::f
    r"|[A-Za-z]*\d[A-Za-z0-9]*")                      # SHT45, v2, x64


def identifier_terms(query: str) -> list[str]:
    """Identifier-shaped literals in a query, lowercased and de-duplicated.

    Plain words, single letters and pure numbers are excluded: they match too
    much text to be a precise signal, and boosting them would just re-rank
    common words.
    """
    terms: list[str] = []
    for match in _IDENTIFIER_QUERY.finditer(query):
        token = match.group(0).lower().strip("-_.:/")
        if len(token) < 3 or token.isdigit() or token in terms:
            continue
        # a bare word with a trailing digit (`sht45`) is worth matching; a
        # single letter plus digit (`v2`) is too common to be a signal
        if len(token) <= 2:
            continue
        terms.append(token)
    return terms


class Retriever:
    _RATING = 0.5   # what one `bad` verdict adds to a chunk's penalty

    def __init__(self, embedder, store, top_k: int,
                 hybrid: bool = True, rrf_k: int = 60,
                 rerank: bool = False, llm_cfg: dict | None = None,
                 rerank_provider: str = "llm",
                 local_rerank_model: str = "BAAI/bge-reranker-base",
                 feedback_path: str | None = None,
                 bm25_tokenizer: str = "default", timeline=None):
        self.embedder, self.store, self.top_k = embedder, store, top_k
        self.hybrid, self.rrf_k = hybrid, rrf_k
        self.rerank, self.llm_cfg = rerank, llm_cfg
        self.rerank_provider = rerank_provider
        self.local_rerank_model = local_rerank_model
        self.bm25_tokenizer = bm25_tokenizer
        self._bm25_cache = BM25Cache()
        self._penalties: dict[str, float] = {}
        # lifecycle: which notes are in force, replaced, expired or out of scope.
        # None keeps the behaviour before this existed.
        self.timeline = timeline
        self._last_query = ""
        if feedback_path and Path(feedback_path).exists():
            import json as _json
            for line in Path(feedback_path).read_text(encoding="utf-8").splitlines():
                try:
                    rec = _json.loads(line)
                    if rec.get("verdict") == "bad":
                        cid = rec["chunk_id"]
                        self._penalties[cid] = self._penalties.get(cid, 0.0) + self._RATING
                except Exception:
                    pass

    def _apply_feedback(self, hits):
        """Demote chunks that were rated bad: one result page per rating.

        This only inflated `distance` and never reordered — and in hybrid
        mode (the default) rank comes from RRF scores, not distance — so a
        bad-rated chunk kept its place at the top with a worse-looking
        score. It now moves down by `top_k` positions per bad rating, after
        any reranking, so the rating is the last word. Demoted, not
        erased: it is still returned when nothing else matches."""
        if not self._penalties:
            return hits
        page = max(self.top_k, 1)
        ratings = {i: round(self._penalties[hits[i]["id"]] / self._RATING)
                   for i in range(len(hits)) if self._penalties.get(hits[i]["id"])}
        # move each rated chunk down the list, past `page` others per rating
        # (a sort by "index + shift" is not the same thing: from the top,
        # one page down collides with the item already at that index)
        order = list(range(len(hits)))
        for i in sorted(ratings):
            pos = order.index(i)
            order.remove(i)
            order.insert(min(pos + ratings[i] * page, len(order)), i)
        demoted = [hits[i] for i in order]
        for h in demoted:
            p = self._penalties.get(h["id"], 0.0)
            if p:
                h["distance"] = (h.get("distance") or 0.5) + p * 0.3
        return demoted

    def search(self, query: str, tag: str | None = None,
               rerank: bool | None = None, path_contains: str | None = None,
               since: float | None = None, exact: str | None = None,
               rerank_with: str | None = None, k: int | None = None,
               rewrite: bool | None = None, as_of=None, scope: str | None = None,
               include_history: bool = False) -> list[dict]:
        limit = max(k if k is not None else self.top_k, 0)
        at = self._instant(as_of)
        scope = scope if scope is not None else None
        timed = (self.timeline is not None and bool(self.timeline.records())) \
            or as_of is not None or scope is not None
        filtered = bool(tag or path_contains or since or exact or rerank) or timed
        # over-fetch so fusion and filtering still leave `limit` results —
        # and so a bad-rated chunk can be demoted out of them
        fetch = max(limit * 4, 1) if (self.hybrid or filtered or self._penalties) \
            else max(limit, 1)
        use_rw = False if rewrite is None else rewrite   # off unless asked
        queries = [query]
        if use_rw and self.llm_cfg:
            queries = expand_queries(self.llm_cfg, query) or [query]
        # multi-query: retrieve per variant, RRF-fuse across all result lists
        all_ranks: list[list[dict]] = []
        self._last_query = query
        for q in queries:
            vec = self.embedder.embed([q])[0]
            fh = max(fetch, 1) if len(queries) > 1 else fetch
            vh = self.store.query(vec, fh)
            all_ranks.append(self._fuse(vh, q, fh))
        fused = self._rrf_merge(all_ranks)
        if tag:
            t = tag.lower()
            # exact tag match against the comma-joined list — substring would
            # let `--tag rag` hit "storage"
            fused = [h for h in fused
                     if t in [x.strip().lower() for x in h["tags"].split(",") if x.strip()]]
        if path_contains:
            # normalize separators so `--in docs/en` works on Windows paths too
            p = path_contains.lower().replace("\\", "/")
            fused = [h for h in fused if p in h["source"].lower().replace("\\", "/")]
        if since:
            fused = [h for h in fused if h.get("mtime", 0.0) >= since]
        if exact:
            e = exact.lower()
            fused = [h for h in fused if e in h["text"].lower()]
        if timed:
            fused = self._in_force(fused, at, scope, limit, include_history)
        use_rerank = self.rerank if rerank is None else rerank
        if use_rerank:
            provider = rerank_with or self.rerank_provider
            if provider == "local":
                fused = local_rerank(query, fused, self.local_rerank_model)
            elif self.llm_cfg:
                fused = rerank_hits(self.llm_cfg, query, fused)
        # after any reranking: a reranker scores relevance only, and the
        # user's rating of this very chunk is the last word
        fused = self._apply_feedback(fused)   # bad-rated chunks sink
        return fused[:limit]

    def _instant(self, as_of):
        """The instant a query is about: a given --as-of, else "now"."""
        if as_of is None:
            from datetime import datetime, timezone
            return datetime.now(timezone.utc)
        from .timeline import parse_query_instant
        return parse_query_instant(as_of)

    def _in_force(self, fused: list[dict], at, scope: str | None, limit: int,
                  include_history: bool = False) -> list[dict]:
        """Keep only what is true at `at` for `scope`, before anything is cut.

        Filtering after top-k is the classic failure: when the replaced value
        is the closer match and k=1, that one result is dropped and the caller
        sees nothing. So this runs on the over-fetched list, and when removing
        the stale notes leaves too little, it looks further down the keyword
        ranking for notes that are still valid.
        """
        from .timeline import status_of, valid_paths
        if self.timeline is None:
            raise ValueError("an as-of or scoped search needs the instance's notes: "
                             "construct Retriever with timeline=Timeline(roots)")
        records = self.timeline.records()
        if not records:
            return fused                     # ordinary documents only
        valid, invalid = valid_paths(records, at)
        scoped = {r.path: r.scope for r in records}
        if include_history:
            # an explicit look at the past: nothing is removed, everything says
            # what it was at that instant
            for h in fused:
                h["validity"] = status_of(
                    records, self._canon(str(h.get("source", ""))), at)
            return fused
        kept = [h for h in fused if self._allowed(h, scoped, valid, invalid, scope)]
        if len(kept) < limit and self.hybrid:
            kept += self._deeper(limit * 2, scoped, valid, invalid, scope,
                                 seen={h["id"] for h in fused})
        by_path = {rec.path: rec for rec in records}
        for h in kept:
            path = self._canon(str(h.get("source", "")))
            h["validity"] = status_of(records, path, at)
            rec = by_path.get(path)
            h["valid_since"] = (rec.effective.date().isoformat()
                                if rec and rec.effective.year > 1 else None)
        return kept

    @staticmethod
    @staticmethod
    def _canon(path: str) -> str:
        """Index sources may be resolved (/private/var) while a configured
        root is written as /var, or vice versa. Compare canonical paths or
        every note looks 'untracked' and no validity rule is applied."""
        try:
            return str(Path(path).resolve())
        except OSError:
            return str(path)

    def _allowed(self, hit: dict, scoped: dict, valid: set[str], invalid: set[str],
                 scope: str | None) -> bool:
        path = self._canon(str(hit.get("source", "")))
        if path not in scoped:
            return True                      # an ordinary document
        if scope and scoped[path] and scoped[path] != scope:
            return False                     # another project's fact
        return path not in invalid

    def _deeper(self, wanted: int, scoped: dict, valid: set[str], invalid: set[str],
                scope: str | None, seen: set[str]) -> list[dict]:
        """Valid notes further down the keyword ranking than the first fetch."""
        ids, docs = self.store.all_chunks()
        ranked = self._bm25_cache.get(self.store.path, ids, docs,
                                     self.bm25_tokenizer).score(self._last_query)
        out = []
        for cid, _score in ranked:
            if len(out) >= wanted:
                break
            if cid in seen:
                continue
            seen.add(cid)
            hit = self.store.get_many([cid])[0]
            if self._allowed(hit, scoped, valid, invalid, scope):
                out.append(hit)
        return out

    @staticmethod
    def _rrf_merge(ranked_lists: list[list[dict]], rrf_k: int = 60) -> list[dict]:
        scores: dict[str, float] = {}
        by_id: dict[str, dict] = {}
        for hits in ranked_lists:
            for r, h in enumerate(hits):
                scores[h['id']] = scores.get(h['id'], 0.0) + 1.0 / (rrf_k + r + 1)
                by_id[h['id']] = h
        ordered = sorted(scores.items(), key=lambda kv: -kv[1])
        return [by_id[cid] for cid, _ in ordered]

    def _fuse(self, vhits: list[dict], query: str, fetch: int) -> list[dict]:
        if not self.hybrid:
            return vhits
        ids, docs = self.store.all_chunks()
        if not ids:
            return vhits
        # building BM25 is O(corpus) — 290 ms at 10k chunks — so hold it while
        # the store is unchanged instead of paying that on every query
        ranked = self._bm25_cache.get(self.store.path, ids, docs,
                                      self.bm25_tokenizer).score(query)[:fetch]
        scores: dict[str, float] = {}
        for r, h in enumerate(vhits):
            scores[h["id"]] = scores.get(h["id"], 0.0) + 1.0 / (self.rrf_k + r + 1)
        for r, (cid, _) in enumerate(ranked):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (self.rrf_k + r + 1)
        by_id = {h["id"]: h for h in vhits}
        # Identifier-shaped queries get an exact-literal channel (Dan Kornas'
        # point: a specific symbol should not have to win a semantic ranking).
        # The corpus texts are already in hand from the cache path, so this is
        # one substring scan, and only for queries that contain an identifier.
        # Additive: it promotes literal matches, never drops a result.
        terms = identifier_terms(query)
        if terms:
            for cid, doc in zip(ids, docs):
                lowered = doc.lower()
                hits = sum(1 for term in terms if term in lowered)
                if hits:
                    # an RRF contribution is ~1/(60+r) ≈ 0.016, so a whole
                    # point per matched term puts literal hits decisively above
                    # semantic-only ones while preserving their order among
                    # themselves
                    scores[cid] = scores.get(cid, 0.0) + float(hits)

        # cap by `fetch`, not top_k*4: an explicit k=50 used to be silently
        # cut to top_k*4 (20) on identifier-shaped queries
        ordered = sorted(scores.items(), key=lambda kv: -kv[1])[:fetch]
        missing = [cid for cid, _ in ordered if cid not in by_id]
        if missing:
            by_id.update({h["id"]: h for h in self.store.get_many(missing)})
        return [by_id[cid] for cid, _ in ordered if cid in by_id]

QUERY_REWRITE_PROMPT = (
    "Rewrite this search query for a personal knowledge base to improve retrieval. "
    "Generate 2 alternative versions: 1) a keyword-only version (drop stop words), "
    "2) a translation in the other language (Chinese→English or English→Chinese). "
    'Reply with ONLY a JSON array of strings, e.g. ["keyword version", "翻译版本"].'
)


def expand_queries(llm_cfg: dict, query: str) -> list[str]:
    """LLM-generated query variants for multi-query retrieval. Fail-open."""
    try:
        client = OpenAI(base_url=llm_cfg["base_url"], api_key=llm_cfg["api_key"])
        resp = client.chat.completions.create(
            model=llm_cfg["model"],
            messages=[
                {"role": "system", "content": QUERY_REWRITE_PROMPT},
                {"role": "user", "content": query},
            ],
            temperature=0.0,
        )
        # a fenced or prose-wrapped reply used to fail json.loads and fall
        # through to [query]: the rewrite silently did nothing
        from loci.llm_json import parse_json
        variants = parse_json(resp.choices[0].message.content, expect=list)
        if variants is None:
            return [query]
        valid = [v.strip() for v in variants   # junk single-char "variants"
                 if isinstance(v, str) and v.strip()]
        return [query] + valid if valid else [query]
    except Exception:
        return [query]


RERANK_PROMPT = (
    "You rank search candidates for a personal knowledge base. "
    "Given a query and numbered candidates, rate each candidate's relevance "
    "to the query from 0 (irrelevant) to 3 (directly answers it). "
    'Reply with ONLY a JSON array like [[0, 3], [1, 0], ...] — one pair per candidate.'
)


def rerank_hits(llm_cfg: dict, query: str, hits: list[dict]) -> list[dict]:
    """LLM-pointwise reranking. Fail-open: any error keeps the original order."""
    if len(hits) < 2:
        return hits
    try:
        client = OpenAI(base_url=llm_cfg["base_url"], api_key=llm_cfg["api_key"])
        listing = "\n\n".join(
            f"[{i}] {h['text'][:300]}" for i, h in enumerate(hits))
        resp = client.chat.completions.create(
            model=llm_cfg["model"],
            messages=[
                {"role": "system", "content": RERANK_PROMPT},
                {"role": "user", "content": f"Query: {query}\n\nCandidates:\n{listing}"},
            ],
            temperature=0.0,
        )
        # a fenced reply failed json.loads and the fail-open except kept the
        # fused order — the rerank call was made, paid for, and not used
        from loci.llm_json import parse_json
        pairs = parse_json(resp.choices[0].message.content, expect=list)
        if not isinstance(pairs, list):
            return hits
        scores = {}
        for pair in pairs:
            try:
                idx, score = pair
                scores[int(idx)] = float(score)
            except (TypeError, ValueError):
                continue                 # one malformed pair does not cost the rest
        if not scores:
            return hits
        return [h for _, _, h in sorted(
            ((scores.get(i, 0.0), -i, h) for i, h in enumerate(hits)),
            key=lambda t: (-t[0], t[1]))]
    except Exception:
        return hits


VERIFY_PROMPT = (
    "You audit RAG answers for faithfulness. You get a question, an answer, "
    "and numbered source excerpts, each labelled with the file it came from.\n\n"
    "Split the answer into its individual factual claims. For each claim, find "
    "every excerpt that supports it, then decide:\n"
    '  "supported"   — the excerpts state it outright\n'
    '  "partial"     — they support part of it, or support it only through a '
    "step they do not state\n"
    '  "unsupported" — nothing in the excerpts backs it\n\n'
    "CROSS-FILE CHECK — required whenever a claim rests on excerpts from more "
    "than one file. Two accurate citations can still be joined into a wrong "
    "conclusion, so verify the join itself: are the excerpts about the same "
    "entity, version, time period and scope? Does the combination license the "
    "claim, or does it need an assumption the sources never state? Report "
    '\"cross_file\":\n'
    '  "n/a"      — the claim rests on a single excerpt\n'
    '  "ok"       — the multi-source join is licensed by what the excerpts say\n'
    '  "unstated" — each citation is accurate, but the inference joining them '
    'is not stated in the sources; name the missing step in \"reason\"\n\n'
    "Reply with ONLY a JSON array like "
    '[{"claim": "...", "status": "supported", "excerpts": [1, 3], '
    '"cross_file": "ok", "reason": ""}] — "excerpts" lists every excerpt the '
    "claim relies on; \"reason\" is a short note, used when status is not "
    "\"supported\" or cross_file is \"unstated\". "
    "Do not use outside knowledge to judge claims."
)

_STATUS_MARK = {"supported": "✓", "partial": "~", "unsupported": "✗"}


def _excerpt_refs(claim: dict, n_hits: int) -> list[int]:
    """Excerpt numbers a claim cites, from `excerpts` (list) or `excerpt` (int)."""
    raw = claim.get("excerpts")
    if raw is None:
        raw = claim.get("excerpt")
    if isinstance(raw, (int, float)):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [int(i) for i in raw
            if isinstance(i, (int, float)) and 0 < int(i) <= n_hits]


def format_verification(claims: list, hits: list[dict]) -> str:
    """Render the verification report. Pure — no LLM, so it is testable.

    A multi-file answer is called out in the header, and a claim whose support
    needs a cross-file inference the sources do not license is marked with the
    missing step, rather than getting a clean ✓.
    """
    files = {h["source"] for h in hits}
    header = ("Claim-by-claim check against the sources "
              "(✓ supported, ~ partial, ✗ unsupported):")
    if len(files) > 1:
        header = (f"Claim-by-claim check across {len(files)} files "
                  f"({len(hits)} excerpts; ✓ supported, ~ partial, "
                  "✗ unsupported, ⚠ unlicensed cross-file join):")
    lines = []
    for c in claims:
        claim = str(c.get("claim", "")).strip()
        status = str(c.get("status", "unsupported")).lower()
        mark = _STATUS_MARK.get(status, "?")
        refs = _excerpt_refs(c, len(hits))
        # singular for one source of support, plural when the claim needs a
        # join — the shape of the citation is itself information
        if len(refs) == 1:
            where = f" [excerpt {refs[0]}]"
        elif refs:
            where = f" [excerpts {', '.join(str(r) for r in refs)}]"
        else:
            where = ""
        line = f"  {mark} {claim}{where}"
        cross = str(c.get("cross_file", "")).lower()
        reason = str(c.get("reason", "")).strip()
        if cross == "unstated":
            # the exact failure mode the review thread named: both citations
            # check out, the conclusion does not follow from them
            line += "  ⚠ cross-file inference not in the sources"
            if reason:
                line += f": {reason}"
        elif cross == "ok" and len(refs) > 1:
            line += "  (cross-file join checked)"
        lines.append(line)
    return header + "\n" + "\n".join(lines)


def verify_answer(llm_cfg: dict, question: str, answer_text: str,
                  hits: list[dict]) -> str:
    """Self-proving RAG: check every claim in the answer against the sources.
    Fail-open — if the check itself fails, say so and return the note."""
    if not answer_text.strip():
        return "(nothing to verify)"
    try:
        client = OpenAI(base_url=llm_cfg["base_url"], api_key=llm_cfg["api_key"])
        excerpts = "\n\n".join(
            f"[excerpt {i + 1} | {h['source']}"
            + (f" > {h['section']}" if h.get("section") else "")
            + f"]\n{h['text']}"
            for i, h in enumerate(hits))
        resp = client.chat.completions.create(
            model=llm_cfg["model"],
            messages=[
                {"role": "system", "content": VERIFY_PROMPT},
                {"role": "user",
                 "content": f"Question: {question}\n\nAnswer:\n{answer_text}"
                            f"\n\nExcerpts:\n{excerpts}"},
            ],
            temperature=0.0,
        )
        # a fenced reply reported "(verification unavailable: JSONDecodeError)"
        # and an object reply died on .get() — the audit the user asked for
        # did not happen either way
        from loci.llm_json import parse_json
        claims = [c for c in parse_json(resp.choices[0].message.content, expect=list) or []
                  if isinstance(c, dict)]       # "junk" entries do not abort the audit
        if not claims:
            return "(verification returned no claims — answer not audited)"
        return format_verification(claims, hits)
    except Exception as e:
        return f"(verification unavailable: {type(e).__name__}: {e})"


def answer(llm_cfg: dict, question: str, hits: list[dict],
           history: list[dict] | None = None, moment: str | None = None) -> str:
    def _warn(hit: dict) -> str:
        # a superseded note is history, not current practice: say so in the
        # context, or the model will quote last quarter's decision as policy
        if hit.get("validity") in ("superseded", "expired", "not_yet"):
            why = {"superseded": "SUPERSEDED — historical, replaced since",
                   "expired": "EXPIRED — no longer in force",
                   "not_yet": "NOT YET IN FORCE — takes effect later"}[hit["validity"]]
            return f"\n[{why}]"
        if not hit.get("superseded_by"):
            return ""
        when = f" (effective {hit['effective']})" if hit.get("effective") else ""
        return (f"\n[SUPERSEDED by {hit['superseded_by']}{when} — historical, "
                "not current practice]")

    def _since(hit: dict) -> str:
        return f" | in force since {hit['valid_since']}" if hit.get("valid_since") else ""

    context = "\n\n---\n\n".join(
        f"[chunk {i + 1} | source: {h['source']}"
        + (f" | section: {h['section']}" if h.get("section") else "")
        + _since(h) + f"]{_warn(h)}\n{h['text']}"
        for i, h in enumerate(hits))
    client = OpenAI(base_url=llm_cfg["base_url"], api_key=llm_cfg["api_key"])
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(history or [])
    when = (f"\n\nAnswer as of {moment}. Excerpts that were not in force at that "
            "instant have been left out. Where an excerpt says when it took effect, "
            "say so." if moment else "")
    messages.append({"role": "user",
                     "content": f"Excerpts:\n\n{context}\n\n---\n\nQuestion: {question}{when}"})
    resp = client.chat.completions.create(
        model=llm_cfg["model"], messages=messages, temperature=0.3)
    return resp.choices[0].message.content or ""
