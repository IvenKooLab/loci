"""`loci demo` must work on a machine with no config.toml, no API key and no
network — that is the entire point of shipping it."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from loci import cli, demo


def _bundled() -> list[Path]:
    return sorted(p.relative_to(demo.CORPUS) for p in demo.CORPUS.rglob("*")
                  if p.is_file())


def test_corpus_ships_with_the_package():
    files = sorted(p.name for p in demo.CORPUS.rglob("*") if p.is_file())
    assert "decisions.md" in files
    assert "battery-budget.md" in files
    assert len(files) >= 5


def test_ensure_corpus_copies_then_reuses_and_respects_reset(tmp_path):
    dest = tmp_path / "notes"

    files, copied = demo.ensure_corpus(dest)
    assert copied and files >= 5
    edited = dest / "projects" / "aurora" / "README.md"
    edited.write_text("# my own edits\n", encoding="utf-8")

    files, copied = demo.ensure_corpus(dest)          # second run: no clobber
    assert not copied and files >= 5
    assert edited.read_text(encoding="utf-8") == "# my own edits\n"

    _, copied = demo.ensure_corpus(dest, reset=True)  # --reset restores it
    assert copied
    assert "aurora" in edited.read_text(encoding="utf-8").lower()


def test_search_returns_cited_sections(tmp_path):
    demo.ensure_corpus(tmp_path / "n")
    index = demo.DemoIndex(tmp_path / "n")

    hits = index.search("why did the humidity sensor replace the BME280")
    assert hits, "the sample corpus should answer its own example query"
    top = hits[0]
    assert top["source"] == "projects/aurora/decisions.md"
    assert "SHT45" in top["section"]
    assert top["rel"] == pytest.approx(1.0)


def test_tag_and_path_filters_narrow_the_corpus(tmp_path):
    demo.ensure_corpus(tmp_path / "n")
    index = demo.DemoIndex(tmp_path / "n")

    tagged = index.search("reconnect storms", tag="meetings")
    assert tagged and all("meetings" in h["source"] for h in tagged)

    scoped = index.search("power budget", path_contains="notes/")
    assert scoped and all(h["source"].startswith("notes/") for h in scoped)

    assert index.search("power budget", tag="no-such-tag") == []


def test_empty_query_does_not_crash(tmp_path):
    demo.ensure_corpus(tmp_path / "n")
    assert demo.DemoIndex(tmp_path / "n").search("   ") == []


def test_cli_demo_runs_without_any_configuration(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)                      # no config.toml here
    monkeypatch.setattr(sys, "argv", ["loci", "demo", "--no-input"])

    with pytest.raises(SystemExit) as exit_info:
        cli.main()

    assert exit_info.value.code == 0
    out = capsys.readouterr().out
    assert "projects/aurora/decisions.md" in out
    assert "keyword only" in out
    assert (tmp_path / demo.DEFAULT_DIR).is_dir()


def test_cli_demo_respects_dir_and_missing_config(tmp_path, monkeypatch, capsys):
    target = tmp_path / "elsewhere"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv",
                        ["loci", "demo", "--no-input", "--dir", str(target), "-k", "1"])

    with pytest.raises(SystemExit) as exit_info:
        cli.main()

    assert exit_info.value.code == 0
    assert (target / "projects" / "aurora" / "README.md").exists()
    out = capsys.readouterr().out
    assert out.count("(bm25") == 3        # three examples, one hit each with -k 1


def test_no_config_warning_leaks_into_demo_output(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["loci", "demo", "--no-input"])
    with pytest.raises(SystemExit):
        cli.main()
    assert "config.toml not found" not in capsys.readouterr().err


def test_a_dir_that_is_an_existing_file_gets_one_line_not_a_traceback(
        tmp_path, monkeypatch, capsys):
    """`--dir` is free text. Pointing it at a file that already exists ended
    in a bare FileExistsError from inside shutil.copytree — with --reset and
    without (an empty corpus scan re-copies, so the plain run copied too)."""
    target = tmp_path / "notes.md"
    target.write_text("a real note of the user's", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["loci", "demo", "--no-input", "--dir", str(target)])

    with pytest.raises(SystemExit) as stop:
        cli.main()

    assert stop.value.code not in (None, 0)          # a failure, reported as one
    assert "Traceback" not in capsys.readouterr().err
    assert "not a directory" in str(stop.value)
    assert target.read_text(encoding="utf-8") == "a real note of the user's"


def test_ensure_corpus_refuses_a_file_even_on_reset(tmp_path):
    target = tmp_path / "notes.md"
    target.write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit, match="not a directory"):
        demo.ensure_corpus(target, reset=True)
    assert target.read_text(encoding="utf-8") == "x"


def test_reset_restores_the_pristine_corpus_where_loci_created_the_directory(tmp_path):
    """`--reset` is documented as "restore the pristine sample notes,
    discarding edits" — but it only copied the bundled files over what was
    there, so a note added to the demo directory outlived every reset."""
    dest = tmp_path / "notes"
    demo.ensure_corpus(dest)                       # did not exist: loci's own
    (dest / "my-scratch.md").write_text("# my own scratch note\n", encoding="utf-8")
    (dest / "scratch-dir").mkdir()
    (dest / "scratch-dir" / "x.txt").write_text("x", encoding="utf-8")
    (dest / "projects" / "aurora" / "decisions.md").unlink()

    files, copied = demo.ensure_corpus(dest, reset=True)

    assert copied
    assert not (dest / "my-scratch.md").exists()
    assert not (dest / "scratch-dir").exists()
    after = sorted(p.relative_to(dest) for p in dest.rglob("*") if p.is_file())
    assert after == sorted(_bundled() + [Path(demo.STAMP)])    # pristine, nothing else
    assert files == sum(1 for p in demo.CORPUS.rglob("*.md"))


def test_reset_leaves_alone_a_directory_loci_did_not_create(tmp_path):
    """--dir can point anywhere. Clearing it is only right where everything
    in it is demo scratch; in a directory that was there first, reset puts
    the bundled files back and touches nothing else."""
    dest = tmp_path / "my-notes"
    dest.mkdir()
    keep = dest / "data.csv"
    keep.write_text("year,rain\n2024,900\n", encoding="utf-8")
    demo.ensure_corpus(dest)                       # no .md yet: sample merged in
    assert not (dest / demo.STAMP).exists()        # never stamped: not loci's
    (dest / "projects" / "aurora" / "decisions.md").write_text("edited\n", encoding="utf-8")
    own = dest / "projects" / "aurora" / "mine.md"
    own.write_text("# my own project note\n", encoding="utf-8")

    demo.ensure_corpus(dest, reset=True)

    assert keep.read_text(encoding="utf-8") == "year,rain\n2024,900\n"
    assert own.read_text(encoding="utf-8") == "# my own project note\n"
    assert "SHT45" in (dest / "projects" / "aurora" / "decisions.md").read_text(
        encoding="utf-8")                          # the bundled file is back


def test_a_copied_stamp_does_not_make_loci_the_owner(tmp_path):
    """Copy the demo directory's contents into a notes folder of your own and
    the stamp comes along. It names the directory it was written for."""
    demo_dir = tmp_path / "demo"
    demo.ensure_corpus(demo_dir)
    notes = tmp_path / "real-notes"
    notes.mkdir()
    shutil.copytree(demo_dir, notes, dirs_exist_ok=True)
    assert (notes / demo.STAMP).is_file()          # precondition: it travelled
    (notes / "important.md").write_text("mine", encoding="utf-8")

    demo.ensure_corpus(notes, reset=True)

    assert (notes / "important.md").read_text(encoding="utf-8") == "mine"
