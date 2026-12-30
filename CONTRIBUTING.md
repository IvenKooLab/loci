# Contributing

Thanks for looking under the hood — that's the point of this project. The
core is ~300 lines and meant to be read.

## Development setup

```bash
git clone <this repo>
cd loci
pip install -e ".[dev,pdf]"   # runtime deps + pytest + optional PDF support
pytest                        # fully offline — no API keys needed
```

## Ground rules

1. **No heavyweight frameworks.** If a feature needs LangChain/LlamaIndex to
   ship, it ships differently or not at all. Native code over abstractions.
2. **No new runtime dependency without a written justification** in the PR —
   currently: `openai` (SDK for any OpenAI-compatible endpoint) and `chromadb`
   (local vector store). Everything else (BM25, RRF, frontmatter, MCP, watch)
   is stdlib on purpose.
3. **Tests stay offline.** Use the hash-based `FakeEmbedder` from
   `tests/conftest.py` and monkeypatch `OpenAI` for LLM paths. A test suite
   that needs keys is a test suite that stops running.
4. **Fail-open, never hang.** Retrieval extras (rerank, hybrid) must degrade
   to plain results on any error — see `rerank_hits` for the pattern. Loaders
   skip what they can't parse and say so on stderr.
5. **Citations are sacred.** Any feature that surfaces content must carry
   `source > section` with it.

## Where things live

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the module map and
step-by-step notes on extending the pipeline.

## Publishing PyPI and MCP releases

Publish a stable GitHub Release from a main-branch commit tagged `vX.Y.Z`
matching the version in `pyproject.toml`. Leave drafts and prereleases for
testing. If attaching the wheel and sdist, upload both before publishing
the draft. Without Python assets the workflow builds from the tag.

[Publish PyPI and MCP](https://github.com/IvenKooLab/loci/actions/workflows/publish-pypi.yml)
verifies the latest release, publishes via PyPI Trusted Publishing
(`IvenKooLab/loci`, `publish-pypi.yml`, environment `pypi`), and checks
the wheel, source distribution and ownership marker on PyPI. It then updates
both versions in `server.json` and directly calls the Registry workflow.
GitHub token pushes do not themselves trigger new workflow runs.

For recovery, dispatch the workflow from main for the latest stable release.
Existing uploads are skipped. If only the Registry step failed, run
[Publish MCP Registry metadata](https://github.com/IvenKooLab/loci/actions/workflows/publish-mcp.yml)
from main. Check both versions in the
[latest registry entry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.IvenKooLab%2Floci/versions/latest).

## Commit style

Short imperative subject, no signing-off ceremony: `feat: ...`, `fix: ...`,
`docs: ...`, `test: ...`.
