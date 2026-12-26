"""What was true when: validity, replacement, override, dispute."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from loci import timeline as tl
from loci import memories as memories_mod
from conftest import make_cfg
from loci.memories import write_memory

UTC = timezone.utc


def at(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


MAR, APR_1, EVE, MAY = (at("2026-03-15T00:00:00Z"), at("2026-04-01T00:00:00Z"),
                              at("2026-03-31T23:59:59Z"), at("2026-05-15T00:00:00Z"))
KEY = ("Aurora", "aurora", "database")


def rec(path, value, effective=None, expires=None, *, override=False, supersedes="",
        scope="Aurora", subject="Aurora", predicate="database", cardinality="single"):
    return tl.Record(path=path, value=value,
                     effective=effective or tl.FAR_PAST, expires_at=expires,
                     override=override, supersedes=supersedes, scope=scope,
                     subject=subject, predicate=predicate, cardinality=cardinality)


# ------------------------------------------------------------------ in force
def test_a_plain_record_is_in_force_from_the_beginning():
    r = rec("a.md", "PostgreSQL")
    assert r.in_force(tl.FAR_PAST + timedelta(days=1))


def test_before_a_change_the_old_value_answers():
    old, new = rec("old.md", "PostgreSQL"), rec("new.md", "SQLite", APR_1)
    assert tl.resolve([old, new], KEY, MAR)["values"] == ["PostgreSQL"]


def test_one_second_before_it_starts_the_old_value_still_answers():
    old, new = rec("old.md", "PostgreSQL"), rec("new.md", "SQLite", APR_1)
    assert tl.resolve([old, new], KEY, EVE)["values"] == ["PostgreSQL"]


def test_exactly_when_it_starts_the_new_value_answers():
    old, new = rec("old.md", "PostgreSQL"), rec("new.md", "SQLite", APR_1, supersedes="old.md")
    assert tl.resolve([old, new], KEY, APR_1)["values"] == ["SQLite"]


def test_a_future_replacement_is_reported_not_yet_when_nothing_precedes_it():
    new = rec("new.md", "SQLite", APR_1)
    assert tl.resolve([new], KEY, MAR)["state"] == "not_yet"


# ------------------------------------------------------------------ replaced
def test_a_replaced_value_stays_replaced_after_its_replacement_expires():
    """A replacement that is later given an end date must not revive the value
    it replaced on purpose."""
    old = rec("old.md", "PostgreSQL")
    new = rec("new.md", "SQLite", APR_1, MAY, supersedes="old.md")
    assert tl.resolve([old, new], KEY, APR_1)["values"] == ["SQLite"]
    after = tl.resolve([old, new], KEY, MAY)
    assert after["values"] == [] and after["state"] == "gap"


def test_an_expired_override_hands_back_to_the_rule_underneath():
    base = rec("base.md", "PostgreSQL")
    temp = rec("temp.md", "MySQL", APR_1, MAY, override=True, supersedes="base.md")
    assert tl.resolve([base, temp], KEY, at("2026-04-15T00:00:00Z"))["values"] == ["MySQL"]
    assert tl.resolve([base, temp], KEY, MAY)["values"] == ["PostgreSQL"]


def test_an_override_without_a_link_still_wins_while_it_lasts():
    base, temp = rec("base.md", "PostgreSQL"), rec("temp.md", "MySQL", APR_1, MAY, override=True)
    assert tl.resolve([base, temp], KEY, at("2026-04-15T00:00:00Z"))["values"] == ["MySQL"]
    assert tl.resolve([base, temp], KEY, MAY)["values"] == ["PostgreSQL"]


def test_an_expired_record_is_excluded_but_not_deleted():
    r = rec("a.md", "MySQL", APR_1, MAY)
    out = tl.resolve([r], KEY, MAY)
    assert out["state"] == "gap"
    assert any(c["path"] == "a.md" and not c["in_force"] for c in out["chain"])


# ----------------------------------------------------------------- disputed
def test_two_values_without_a_replacement_are_a_dispute_not_a_silent_overwrite():
    a, b = rec("a.md", "PostgreSQL"), rec("b.md", "MySQL", APR_1)
    out = tl.resolve([a, b], KEY, MAY)
    assert out["state"] == "disputed" and out["values"] == []
    assert len(tl.disputes([a, b], MAY)) == 1


def test_the_same_value_twice_is_one_fact():
    a, b = rec("a.md", "PostgreSQL"), rec("b.md", "PostgreSQL", APR_1)
    assert tl.resolve([a, b], KEY, MAY)["values"] == ["PostgreSQL"]


def test_an_explicit_correction_settles_it():
    a, b = rec("a.md", "PostgreSQL"), rec("b.md", "MySQL", APR_1, supersedes="a.md")
    assert tl.resolve([a, b], KEY, MAY)["values"] == ["MySQL"]
    assert tl.disputes([a, b], MAY) == []


@pytest.mark.parametrize("target", [r"C:\notes\db.md", "C:/notes/db.md", "notes/db.md", "db.md"])
def test_replacements_keep_the_original_windows_path(target):
    old = rec(r"C:\notes\db.md", "PostgreSQL")
    new = rec(r"C:\notes\new.md", "SQLite", supersedes=target)
    assert tl.valid_paths([old, new], MAY) == ({new.path}, {old.path})


def test_written_windows_link_round_trips_on_every_platform(tmp_path):
    old = r"C:\notes\team\db.md"
    new = note(tmp_path, "new", "Correction", supersedes=old)
    assert tl.load_record(new).supersedes == old


def test_a_ring_of_replacements_settles_nothing():
    a, b = rec("a.md", "PostgreSQL", supersedes="b.md"), rec("b.md", "MySQL", supersedes="a.md")
    assert tl.resolve([a, b], KEY, MAY)["state"] == "disputed"


def test_a_set_valued_property_keeps_every_member():
    a = rec("a.md", "Redis", cardinality="many", predicate="uses", subject="Aurora")
    b = rec("b.md", " Kafka", APR_1, cardinality="many", predicate="uses", subject="Aurora")
    key = ("Aurora", "aurora", "uses")
    assert sorted(tl.resolve([a, b], key, MAY)["values"]) == [" Kafka", "Redis"]
    assert tl.resolve([a, b], key, MAR)["values"] == ["Redis"]


# -------------------------------------------------------------------- scope
def test_another_project_s_never_answers_for_this_one():
    borealis = rec("b.md", "MySQL", scope="Borealis", subject="Borealis")
    aurora = rec("a.md", "PostgreSQL")
    assert tl.resolve([aurora, borealis], KEY, MAY)["values"] == ["PostgreSQL"]
    assert tl.resolve([aurora, borealis], ("Borealis", "borealis", "database"), MAY)["values"] == ["MySQL"]


# ------------------------------------------------------------- which notes
def test_valid_paths_separate_the_answer_from_what_it_replaced():
    old, new = rec("old.md", "PostgreSQL"), rec("new.md", "SQLite", APR_1, supersedes="old.md")
    valid, invalid = tl.valid_paths([old, new], MAY)
    assert valid == {"new.md"} and invalid == {"old.md"}
    valid, invalid = tl.valid_paths([old, new], MAR)
    assert valid == {"old.md"} and invalid == {"new.md"}


def test_status_names_why_a_note_is_not_valid():
    old, new = rec("old.md", "PostgreSQL"), rec("new.md", "SQLite", APR_1)
    assert tl.status_of([old, new], "old.md", MAY) == "superseded"
    assert tl.status_of([old, new], "new.md", MAR) == "not_yet"
    temp = rec("t.md", "MySQL", APR_1, MAY, override=True)
    assert tl.status_of([temp], "t.md", MAY) == "expired"
    assert tl.status_of([temp], "t.md", APR_1) == "valid"
    assert tl.status_of([temp], "x.md", APR_1) == "untracked"


# --------------------------------------------------------------------- time
def test_a_bare_date_is_midnight_where_the_person_is():
    zone = timezone(timedelta(hours=8))
    assert tl.parse_instant("2026-04-01", tz=zone) == at("2026-03-31T16:00:00Z")


def test_a_full_timestamp_keeps_its_own_zone():
    assert tl.parse_instant("2026-04-01T08:00:00+08:00") == APR_1
    assert tl.parse_instant("2026-04-01T00:00:00Z") == APR_1


def test_an_unparseable_as_of_is_an_error_not_a_quiet_now():
    with pytest.raises(ValueError):
        tl.parse_query_instant("yesterday")
    with pytest.raises(ValueError):
        tl.parse_query_instant("")


# ------------------------------------------------------------------- notes
def note(mem_dir, name, text, **extra):
    return write_memory(str(mem_dir), text, title=name, extra=extra)


def test_a_note_without_lifecycle_fields_is_not_a_record(tmp_path):
    path = note(tmp_path, "plain", "just a note")
    assert tl.load_record(path) is None


def test_records_are_read_from_frontmatter(tmp_path):
    path = note(tmp_path, "db", "从 4 月 1 日起，Aurora 默认改用 SQLite", scope="Aurora",
                subject="Aurora", predicate="database", value="SQLite",
                effective="2026-04-01", override="true")
    r = tl.load_record(path, tz=UTC)
    assert r.key == KEY and r.effective == APR_1 and r.override
    assert tl.Record(path).in_force(APR_1)                 # a plain record


def test_the_timeline_rereads_after_an_edit_and_a_new_note(tmp_path):
    tl_ = tl.Timeline([tmp_path], tz=UTC)
    assert tl_.records() == []
    note(tmp_path, "a", "x", subject="Aurora", predicate="database", value="PostgreSQL")
    assert [r.value for r in tl_.records()] == ["PostgreSQL"]
    note(tmp_path, "b", "y", subject="Aurora", predicate="database", value="SQLite",
         effective="2026-04-01")
    assert len(tl_.records()) == 2


def test_swapping_notes_invalidates_the_cached_paths(tmp_path):
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text("---\nscope: Aurora\n---\n", encoding="utf-8")
    b.write_text("---\nscope: Borealis\n---\n", encoding="utf-8")
    timeline = tl.Timeline([tmp_path])
    assert {r.path: r.scope for r in timeline.records()}[str(a.resolve())] == "Aurora"
    parked = a.rename(tmp_path / "swap.tmp")
    b.rename(a)
    parked.rename(b)
    assert {r.path: r.scope for r in timeline.records()}[str(a.resolve())] == "Borealis"


# ------------------------------------------------------------ linking
def test_a_clear_correction_is_linked_to_what_it_replaces(tmp_path):
    old = note(tmp_path, "old", "Aurora 默认使用 PostgreSQL", scope="Aurora",
               subject="Aurora", predicate="database", value="PostgreSQL")
    new = note(tmp_path, "new", "从 4 月 1 日起，Aurora 默认改用 SQLite", scope="Aurora",
               subject="Aurora", predicate="database", value="SQLite", effective="2026-04-01")
    assert tl.link_correction(new, [old], at=MAY) == old
    linked = tl.load_record(new, tz=UTC)
    assert linked.supersedes == old
    assert "superseded_by" in open(old, encoding="utf-8").read().split("---")[1]


def test_a_statement_that_is_not_a_correction_is_not_linked(tmp_path):
    old = note(tmp_path, "old", "Aurora uses PostgreSQL", scope="Aurora", subject="Aurora",
               predicate="database", value="PostgreSQL")
    other = note(tmp_path, "other", "Aurora also documents MySQL usage", scope="Aurora",
                 subject="Aurora", predicate="database", value="MySQL")
    assert tl.link_correction(other, [old], at=MAY) == ""
    records = [tl.load_record(other, tz=UTC), tl.load_record(old, tz=UTC)]
    assert tl.resolve(records, KEY, MAY)["state"] == "disputed"


def test_a_correction_with_two_possible_targets_links_neither(tmp_path):
    a = note(tmp_path, "a", "Aurora uses PostgreSQL", subject="Aurora", predicate="database",
             value="PostgreSQL")
    b = note(tmp_path, "b", "Aurora uses MySQL", subject="Aurora", predicate="database",
             value="MySQL")
    new = note(tmp_path, "new", "switch to SQLite", subject="Aurora", predicate="database",
               value="SQLite")
    assert tl.link_correction(new, [a, b], at=MAY) == ""


def test_a_bare_file_name_links_only_when_it_is_unique(tmp_path):
    here = tmp_path / "x" / "a.md"
    here.parent.mkdir()
    there = tmp_path / "y" / "a.md"
    there.parent.mkdir()
    here.write_text("---\ntitle: a\n---\nx", encoding="utf-8")
    there.write_text("---\ntitle: a\n---\ny", encoding="utf-8")
    target = rec(str(here), "PostgreSQL")
    unique = rec(str(tmp_path / "n.md"), "SQLite", supersedes="a.md")
    assert tl._replacements([target, unique]) == {str(here): str(unique.path)}
    second = rec(str(there), "MySQL")
    assert tl._replacements([target, second, unique]) == {}      # ambiguous: no guess


# -------------------------------------------- real accept() write path
def test_accepting_a_typed_correction_links_it_without_an_embedding_endpoint(tmp_path, monkeypatch):
    """Reported independently: two notes were both accepted, yet search still
    reported a dispute. Linking was wired only in tests, and was also coupled
    to indexing success — an embedding outage left a written decision inert."""
    from loci import capture as cap
    from loci.capture import CaptureService, Proposal
    from datetime import datetime, timezone
    mem = tmp_path / "memories"
    mem.mkdir()
    cfg = make_cfg(tmp_path, [{"path": str(tmp_path / "sources")}])
    (tmp_path / "sources").mkdir()
    cfg.memories["path"] = str(mem)
    cfg.capture = {"mode": "review"}
    monkeypatch.setattr(memories_mod, "index_memory_file",
                        lambda c, p: (_ for _ in ()).throw(
                            RuntimeError("embedding endpoint down")))

    def proposer(llm, msgs):
        m = msgs[-1]
        value = "SQLite" if "SQLite" in m["text"] else "PostgreSQL"
        item = {"subject": "Aurora", "predicate": "database", "value": value,
                "kind": "decision", "evidence": {"message_id": m["id"],
                                                  "quote": m["text"]}}
        if value == "SQLite":
            item["effective"] = "2026-04-01"
        return Proposal("ok", [item])

    svc = CaptureService(cfg, proposer=proposer)
    made = []
    for mid, text in [("m1", "Aurora uses PostgreSQL"),
                      ("m2", "Aurora changes database to SQLite from April 1")]:
        rep = svc.submit([{"id": mid, "role": "user",
                           "at": "2026-03-10T10:00:00+00:00", "text": text}],
                         source="chat")
        assert rep.held
        made.append(svc.accept(rep.held[0]))

    # the note exists, even though indexing failed
    assert all(Path(p).is_file() for p in made)
    records = [tl.load_record(p, tz=timezone.utc) for p in made]
    assert records[1].supersedes                       # link was written
    result = tl.resolve(records, records[0].key, datetime(2026, 6, 1, tzinfo=timezone.utc))
    assert result["state"] == "in_force" and result["values"] == ["SQLite"]
    # the old value is still answerable for a past question
    assert tl.resolve(records, records[0].key,
                      datetime(2026, 3, 15, tzinfo=timezone.utc))["values"] == ["PostgreSQL"]


def test_a_date_is_not_an_unclear_number(tmp_path):
    from loci.capture import _uncertainty
    assert _uncertainty("SQLite", "Aurora changes database to SQLite from April 1") == ""
    assert _uncertainty("1", "count is 1")  # a bare number is still unclear
