"""OKF conformance: the palace as a stranger's reader sees it.

The spec is small, so the tests are mostly about restraint. Migration has to be
idempotent, has to leave every word a human wrote exactly where it was, and has
to refuse to invent the one field it would be easiest to invent — a description
for a room that never wrote one.

The other half is the index. It is generated, which means the only way it can
lie is by going stale, so `palace check --okf` compares it against the rooms on
disk and says so.
"""
import pytest

from palacelib import anchor, audit, cli, decisions, okf, profile as pm, rooms, state

from test_cli import build_home, run, snapshot


@pytest.fixture
def home(tmp_path, prof):
    return build_home(tmp_path, prof)


@pytest.fixture
def lay(home, prof):
    return anchor.Layout(home, prof)


def room_of(lay, slug):
    return rooms.parse(lay.room(slug).read_text(encoding="utf-8"),
                       lay.profile.floor_plan)


def legacy(lay, slug="legacy"):
    """A room as the format wrote them before OKF: `updated:`, no `type:`.

    `rooms.new` is born conformant now, so the only way to test the migration
    is to write the old shape on purpose — which is also exactly what sits in
    an existing palace.
    """
    plan = lay.profile.floor_plan
    body = "".join(f"## {s}\n\n" for s in plan.sections)
    text = (f"---\nupdated: 2026-10-23\n"
            f"status: {lay.profile.statuses.active}\n---\n"
            f"# {slug}\n\n" + body).rstrip("\n") + "\n"
    lay.room(slug).write_text(text, encoding="utf-8")
    return rooms.parse(text, plan)


# --- migrating a room ---------------------------------------------------

def test_migrate_adds_the_one_field_okf_requires(lay):
    before = legacy(lay)
    assert before.type == ""
    after = okf.migrate_room(before, lay.profile.floor_plan)
    assert after.type == rooms.ROOM_TYPE


def test_a_room_born_today_is_already_conformant(lay):
    """`palace new` writes OKF from the start, so migration is a one-off for
    palaces that predate it, not a step in the daily loop."""
    room = room_of(lay, "orchard")
    assert room.type == rooms.ROOM_TYPE and room.date_key == "timestamp"
    assert not okf.needs_migration(room, lay.profile.floor_plan)


def test_migrate_renames_the_date_to_okfs_spelling(prof, plan):
    old = rooms.parse("---\nupdated: 2026-10-23\nstatus: active\n---\n# x\n\n"
                      "## Now\nhi\n", plan)
    assert old.date_key == "updated"
    new = okf.migrate_room(old, plan)
    assert new.date_key == "timestamp" and new.updated == "2026-10-23"
    assert "updated:" not in rooms.render(new)   # one name for one fact


def test_migrate_keeps_the_date_where_it_was_in_the_header(prof, plan):
    """Renaming must not reorder: the header of a room someone arranged is
    not ours to tidy."""
    old = rooms.parse("---\nstatus: active\nupdated: 2026-10-23\nrepo: x\n---\n"
                      "# x\n\n## Now\nhi\n", plan)
    keys = [k for k, _ in okf.migrate_room(old, plan).meta]
    assert keys[:3] == ["status", "timestamp", "repo"]


def test_migrate_leaves_the_body_byte_identical(lay):
    before = lay.room("orchard").read_text(encoding="utf-8")
    after = rooms.render(okf.migrate_room(room_of(lay, "orchard"),
                                          lay.profile.floor_plan))
    assert after.split("---", 2)[2] == before.split("---", 2)[2]


def test_migrate_is_idempotent(lay):
    plan = lay.profile.floor_plan
    once = okf.migrate_room(room_of(lay, "orchard"), plan)
    twice = okf.migrate_room(once, plan)
    assert rooms.render(twice) == rooms.render(once)
    assert not okf.needs_migration(once, plan)


def test_migrate_never_overwrites_a_title_someone_chose(prof, plan):
    old = rooms.parse("---\ntitle: The Orchard\nupdated: 2026-10-23\n---\n"
                      "# orchard\n\n## Now\nhi\n", plan)
    assert okf.migrate_room(old, plan).title == "The Orchard"


def test_the_description_comes_from_the_door_not_from_nowhere(lay):
    plan = lay.profile.floor_plan
    room = rooms.set_section(room_of(lay, "orchard"), plan.door,
                             "Drip irrigation for the back field.")
    assert okf.migrate_room(room, plan).description == \
        "Drip irrigation for the back field."


def test_a_room_with_an_empty_door_gets_no_description(lay):
    """The rule the whole palace is built on: an empty field is honest, a
    guessed one is a lie that outlives the session."""
    plan = lay.profile.floor_plan
    room = rooms.set_section(room_of(lay, "orchard"), plan.door, "")
    assert okf.migrate_room(room, plan).description == ""
    assert "description:" not in rooms.render(okf.migrate_room(room, plan))


def test_a_pipe_in_the_door_cannot_break_the_index_table(lay):
    plan = lay.profile.floor_plan
    room = rooms.set_section(room_of(lay, "orchard"), plan.door, "A | B irrigation")
    assert "|" not in okf.migrate_room(room, plan).description


# --- the decision log ---------------------------------------------------

def test_the_decision_log_gets_a_type(prof):
    text = f"# {prof.decisions.title}\n\n{prof.decisions.table.header}\n"
    out = okf.migrate_decisions(text, prof)
    assert out.startswith("---\n")
    assert f"type: {okf.DECISION_LOG_TYPE}" in out


def test_the_frontmatter_is_inert_to_the_decision_parser(prof):
    t = prof.decisions.table
    text = (f"# {prof.decisions.title}\n\n{t.header}\n{t.rule}\n"
            "| D-001 | 2026-10-19 | orchard | a | b | c |\n")
    migrated = okf.migrate_decisions(text, prof)
    assert [d.id for d in decisions.parse(migrated, prof)] == ["D-001"]


def test_migrating_the_log_twice_changes_nothing(prof):
    text = f"# {prof.decisions.title}\n\n{prof.decisions.table.header}\n"
    once = okf.migrate_decisions(text, prof)
    assert okf.migrate_decisions(once, prof) == once


def test_a_crlf_log_keeps_its_endings_through_migration(prof):
    text = (f"# {prof.decisions.title}\n\n{prof.decisions.table.header}\n"
            ).replace("\n", "\r\n")
    out = okf.migrate_decisions(text, prof)
    assert "\r\n" in out and "\n" not in out.replace("\r\n", "")


# --- the index ----------------------------------------------------------

def test_the_index_carries_no_frontmatter(lay):
    """Reserved by the spec. A reader that meets frontmatter here will read
    the index as a concept document, which it is not."""
    assert not audit.expected_index(lay).startswith("---")


def test_the_index_declares_the_bundle_version(lay):
    assert f"`okf_version`: {okf.OKF_VERSION}" in audit.expected_index(lay)


def test_the_index_links_every_room_bundle_relative(lay):
    out = audit.expected_index(lay)
    for slug in ("orchard",):
        assert f"](/rooms/{slug}.md)" in out


def test_the_index_shows_a_description_only_when_the_room_has_one(lay):
    plan = lay.profile.floor_plan
    migrated = okf.migrate_room(
        rooms.set_section(room_of(lay, "orchard"), plan.door, "A dripline."),
        plan)
    lay.room("orchard").write_text(rooms.render(migrated), encoding="utf-8")
    assert "A dripline." in audit.expected_index(lay)


def test_an_empty_palace_still_produces_a_readable_index(tmp_path, prof):
    (tmp_path / "palace" / "rooms").mkdir(parents=True)
    lay = anchor.Layout(tmp_path, prof)
    out = audit.expected_index(lay)
    assert "## Rooms" in out and "no rooms yet" in out


# --- conformance --------------------------------------------------------

def test_an_unmigrated_palace_is_reported_as_non_conformant(lay):
    legacy(lay)
    found = audit.okf_problems(lay)
    assert any("no 'type:'" in p for p in found)
    assert any("'updated:'" in p for p in found)
    assert any("index.md" in p for p in found)


def test_after_migrate_and_index_the_palace_is_conformant(home, lay):
    assert run(home, "migrate") == 0
    assert audit.okf_problems(lay) == []


def test_check_okf_is_opt_in(home, capsys):
    """`palace check` answers "is my palace sound"; the OKF pass answers "can
    a stranger read it". Different questions, and the second one must not
    start failing someone's daily check the day the spec moves."""
    assert run(home, "check") == 0
    capsys.readouterr()
    assert run(home, "check", "--okf") != 0


def test_a_stale_index_is_a_reported_problem(home, lay):
    run(home, "migrate")
    assert audit.okf_problems(lay) == []
    run(home, "new", "greenhouse")
    assert any("stale" in p for p in audit.okf_problems(lay))


def test_palace_index_fixes_a_stale_index(home, lay):
    run(home, "migrate")
    run(home, "new", "greenhouse")
    assert run(home, "index") == 0
    assert [p for p in audit.okf_problems(lay) if "index" in p] == []


# --- the usual guarantees still hold ------------------------------------

def test_migrate_writes_nothing_under_dry_run(home):
    before = snapshot(home)
    assert run(home, "migrate", "--dry-run") == 0
    assert snapshot(home) == before


def test_index_writes_nothing_under_dry_run(home):
    before = snapshot(home)
    assert run(home, "index", "--dry-run") == 0
    assert snapshot(home) == before


def test_migrate_is_all_or_nothing(home, monkeypatch):
    import palacelib.cli as c
    real = c._write

    def fail_on_decisions(path, text):
        if path.name == "decisions.md":
            raise OSError("disk full")
        return real(path, text)

    monkeypatch.setattr(c, "_write", fail_on_decisions)
    before = snapshot(home)
    assert run(home, "migrate") != 0
    assert snapshot(home) == before


def test_a_migrated_palace_still_passes_the_ordinary_check(home):
    run(home, "migrate")
    assert run(home, "check") == 0


def test_migrating_a_second_time_says_so_and_writes_nothing(home, capsys):
    run(home, "migrate")
    capsys.readouterr()
    before = snapshot(home)
    assert run(home, "migrate") == 0
    assert "already conformant" in capsys.readouterr().out
    assert snapshot(home) == before


def test_the_room_still_round_trips_after_migration(home, lay):
    run(home, "migrate")
    raw = lay.room("orchard").read_text(encoding="utf-8")
    assert rooms.render(rooms.parse(raw, lay.profile.floor_plan)) == raw


def test_a_room_carrying_both_date_spellings_is_flagged(prof, plan):
    both = rooms.parse("---\ntimestamp: 2026-10-23\nupdated: 2026-01-01\n"
                       "status: active\n---\n# x\n\n## Now\nhi\n", plan)
    assert any("two names for one fact" in p for p in rooms.check(both, prof))
