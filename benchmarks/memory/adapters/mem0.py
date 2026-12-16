"""Mem0 adapter for the live track — a real client, no invented scores.

Mem0 extracts memories with an LLM. Without model credentials `add()` cannot
run, so this adapter raises a typed `Unavailable` with the exact missing
setting; the harness records that as `unsupported`, never as zero and never as
a correct answer.

Configuration is read from the environment only. Nothing here writes a
credential to disk or into a report:

    MEM0_LLM_BASE_URL   OpenAI-compatible endpoint
    MEM0_LLM_API_KEY    key for that endpoint
    MEM0_LLM_MODEL      model id
    MEM0_EMBED_BASE_URL optional; defaults to the LLM endpoint
    MEM0_EMBED_API_KEY  optional; defaults to MEM0_LLM_API_KEY
    MEM0_EMBED_MODEL    optional; defaults to text-embedding-3-small
    MEM0_HOME           writable directory for mem0's local state
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


class Unavailable(RuntimeError):
    """A declared capability that cannot run here, with the reason."""


def preflight() -> tuple[bool, str]:
    """(ready, why-not). No model call is made here."""
    # mem0 creates ~/.mem0 at import time; on a locked-down home that fails
    # before we ever get to the real question (are credentials configured?).
    import os as _os
    import tempfile as _tmp
    target = Path(_os.environ.get("MEM0_HOME", _tmp.gettempdir())) / "mem0-home"
    target.mkdir(parents=True, exist_ok=True)
    _os.environ["HOME"] = str(target)
    try:
        import mem0                                  # noqa: F401
    except ImportError:
        return False, "mem0ai is not installed"
    except Exception as exc:                         # noqa: BLE001
        return False, f"mem0ai import failed: {type(exc).__name__}: {exc}"
    missing = [n for n in ("MEM0_LLM_BASE_URL", "MEM0_LLM_API_KEY",
                           "MEM0_LLM_MODEL") if not _os.environ.get(n)]
    if missing:
        return False, "missing " + ", ".join(missing) + " — no extraction is possible"
    return True, ""


def _config():
    base = os.environ["MEM0_LLM_BASE_URL"]
    key = os.environ["MEM0_LLM_API_KEY"]
    model = os.environ["MEM0_LLM_MODEL"]
    return {
        "version": "v1.1",
        "llm": {"provider": "openai", "config": {
            "model": model, "api_key": key, "base_url": base, "temperature": 0.0}},
        "embedder": {"provider": "openai", "config": {
            "model": os.environ.get("MEM0_EMBED_MODEL", "text-embedding-3-small"),
            "api_key": os.environ.get("MEM0_EMBED_API_KEY", key),
            "base_url": os.environ.get("MEM0_EMBED_BASE_URL", base)}},
        "vector_store": {"provider": "qdrant", "config": {
            "collection_name": "membench", "path": str(
                Path(os.environ.get("MEM0_HOME", tempfile.gettempdir())) / "membench-qdrant"),
            "embedding_model_dims": 1536}},
        "history_db_path": str(Path(
            os.environ.get("MEM0_HOME", tempfile.gettempdir())) / "membench-history.db"),
    }


class Adapter:
    name = "mem0"

    def __init__(self, clock=None):
        ready, why = preflight()
        if not ready:
            raise Unavailable(why)
        # mem0 writes its state under $HOME on import; point it somewhere the
        # benchmark owns rather than the user's home directory
        home = Path(os.environ.get("MEM0_HOME", tempfile.gettempdir())) / "mem0-home"
        home.mkdir(parents=True, exist_ok=True)
        os.environ["HOME"] = str(home)
        from mem0 import Memory
        self.client = Memory.from_config(_config())
        self._action = ""
        self._events = 0

    def ingest(self, messages: list[dict], scope: str | None = None,
               replay: list[dict] | None = None) -> None:
        if replay is not None:
            # The replay track supplies an extraction result by definition.
            # A system that must extract with a model cannot consume it, so it
            # is not a replay participant — say so rather than fake a write.
            raise Unavailable("mem0 needs its own model to extract; it cannot replay "
                              "a supplied fact")
        if not messages:
            self._action = "none"
            return
        self.client.add(messages, user_id=scope or "default")
        self._events = len(messages)
        self._action = "write"

    def last_action(self) -> str:
        return self._action

    def answer(self, text: str, *, scope: str | None = None, as_of: str | None = None):
        kwargs = {"user_id": scope or "default", "top_k": 5}
        if as_of:
            # mem0's reference_date is about memory recency; pass it through
            # but do not call it equivalent to loci's effective/expiry logic.
            kwargs["reference_date"] = as_of
        result = self.client.search(text, **kwargs)
        rows = result if isinstance(result, list) else result.get("results", [])
        facts = [str(r.get("memory", r.get("text", ""))) for r in rows[:3]]
        return {"facts": facts, "context_facts": list(facts), "citations": []}

needs_live_extraction = True
