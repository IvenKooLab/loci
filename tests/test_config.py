from loci import config


def test_defaults_applied_without_file(tmp_path, capsys):
    cfg = config.load(str(tmp_path / "missing.toml"))
    assert cfg.chunk["size"] == 800
    assert cfg.retrieval["hybrid"] is True
    assert cfg.watch["interval"] == 30
    assert "warn" in capsys.readouterr().err


def test_file_overrides_defaults(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text("[chunk]\nsize = 400\n[[sources]]\npath = 'X'", encoding="utf-8")
    cfg = config.load(str(p))
    assert cfg.chunk["size"] == 400
    assert cfg.chunk["overlap"] == 100  # untouched default
    # X is first; the generated dirs (memories/, wiki/) may auto-join if they
    # exist relative to the working directory
    assert cfg.sources[0] == {"path": "X"}


def test_env_vars_override_keys(tmp_path, monkeypatch):
    p = tmp_path / "config.toml"
    p.write_text('[llm]\napi_key = "file-key"', encoding="utf-8")
    monkeypatch.setenv("BRAIN_LLM_API_KEY", "env-key")
    monkeypatch.setenv("BRAIN_EMBED_API_KEY", "env-embed")
    cfg = config.load(str(p))
    assert cfg.llm["api_key"] == "env-key"
    assert cfg.embed["api_key"] == "env-embed"


def test_validate_collects_all_problems():
    cfg = config.Config()
    try:
        cfg.validate()
        raised = False
    except SystemExit as e:
        raised = True
        text = str(e)
    assert raised
    assert "llm.api_key" in text
    assert "embed.api_key" in text
    assert "sources" in text


def test_validate_passes_when_complete():
    cfg = config.Config()
    cfg.llm["api_key"] = "k"
    cfg.embed["api_key"] = "k"
    cfg.sources = [{"path": "x"}]
    cfg.validate()  # no SystemExit


def test_curated_dirs_join_when_they_exist_not_only_at_load(tmp_path):
    p = tmp_path / "config.toml"
    (tmp_path / "notes").mkdir()
    p.write_text("[[sources]]\n"
                 f"path = '{tmp_path / 'notes'}'\n"
                 f"[memories]\npath = '{tmp_path / 'memories'}'\n"
                 f"[wiki]\npath = '{tmp_path / 'notes'}'\n", encoding="utf-8")
    cfg = config.load(str(p))
    assert [s["path"] for s in cfg.sources] == [str(tmp_path / "notes")]   # wiki = a listed path; memories: not there yet
    (tmp_path / "memories").mkdir()
    config.add_curated_dirs(cfg)
    config.add_curated_dirs(cfg)
    assert [s["path"] for s in cfg.sources] == [str(tmp_path / "notes"), str(tmp_path / "memories")]
