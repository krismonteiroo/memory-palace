"""The room file format.

A room is the source of truth for one project, so the format is a contract.
The load-bearing test here is `test_round_trip_is_byte_identical`: if parsing
and re-rendering an untouched room ever changes a byte, then every command that
opens a room silently rewrites it, and hand edits start disappearing. That is
the property that lets the palace be changed without breaking.

The second thing these tests hold down is that the format is **not** a
language. The same room, written in two dialects, has to behave identically —
so every assertion goes through a profile and none of them spells a section
name the engine is supposed to have forgotten.
"""
import pytest

from palacelib import rooms

SAMPLE = """---
updated: 2026-10-23
status: active
repo: C:\\Users\\demo\\repos\\orchard
---
# orchard

## Now
Pump controller quoted at 1,100 — two suppliers still to answer.

## Door
Drip irrigation for the back field.

## Shelf
- OVERVIEW: orchard/OVERVIEW.md
- Valve map: orchard/valves.md

## Decisions
- D-041
- D-052

## People
- Dana Okoye (supplier) — answers within the day.

## Traps
- The shed door is 2.10 m; anything taller goes in sideways.

## Corridors
- [[greenhouse]]
- [[weather-station]]
"""


# --- parsing ------------------------------------------------------------

def test_parses_metadata(plan):
    r = rooms.parse(SAMPLE, plan)
    assert r.slug == "orchard"
    assert r.updated == "2026-10-23"
    assert r.status == "active"
    assert r.repo.endswith("orchard")


def test_parses_every_section_of_the_floor_plan(plan):
    r = rooms.parse(SAMPLE, plan)
    assert [s.heading for s in r.sections] == list(plan.sections)
    assert "1,100" in r.section(plan.now)
    assert "Drip irrigation" in r.section("Door")


def test_decision_ids_and_corridors_are_extracted(plan):
    r = rooms.parse(SAMPLE, plan)
    assert r.decision_ids == ["D-041", "D-052"]
    assert r.corridors == ["greenhouse", "weather-station"]


def test_missing_sections_come_back_empty_not_absent(plan):
    r = rooms.parse("---\nupdated: 2026-10-26\nstatus: active\n---\n# x\n\n"
                    "## Now\nhi\n", plan)
    assert [s.heading for s in r.sections] == list(plan.sections)
    assert r.section("Traps") == ""


# --- the guarantee ------------------------------------------------------

def test_round_trip_is_byte_identical(plan):
    """Open a room, write it back unchanged -> not one byte moves."""
    assert rooms.render(rooms.parse(SAMPLE, plan)) == SAMPLE


def test_round_trip_survives_content_the_format_does_not_know(plan):
    odd = SAMPLE.replace("## Corridors\n", "## Corridors\n<!-- a hand note -->\n")
    assert rooms.render(rooms.parse(odd, plan)) == odd


def test_round_trip_survives_an_unknown_frontmatter_key(plan):
    """A profile or tool from a later version may add metadata. Dropping it on
    the next automated touch is the silent kind of data loss."""
    odd = SAMPLE.replace("status: active\n", "status: active\nstale_after: 2027-01-01\n")
    assert rooms.render(rooms.parse(odd, plan)) == odd


def test_editing_one_section_leaves_the_others_byte_identical(plan):
    r = rooms.parse(SAMPLE, plan)
    r = rooms.set_section(r, plan.now, "New state.")
    out = rooms.render(r)
    for keep in ("## Door\nDrip irrigation for the back field.",
                 "## Traps\n- The shed door is 2.10 m",
                 "- [[greenhouse]]"):
        assert keep in out
    assert "New state." in out and "1,100" not in out


def test_touch_updates_only_the_date(plan):
    r = rooms.parse(SAMPLE, plan)
    out = rooms.render(rooms.touch(r, "2026-10-26"))
    assert "updated: 2026-10-26" in out
    assert "updated: 2026-10-23" not in out
    assert out.replace("2026-10-26", "2026-10-23") == SAMPLE


# --- the format is not a language ---------------------------------------

def test_the_same_room_reads_the_same_in_another_dialect(pt):
    """Translate the headings and the statuses, keep the bytes honest: the
    engine must see the same room, not a different kind of file."""
    plan = pt.floor_plan
    translated = SAMPLE
    for en, other in zip(("Now", "Door", "Shelf", "Decisions", "People",
                          "Traps", "Corridors"), plan.sections):
        translated = translated.replace(f"## {en}\n", f"## {other}\n")
    translated = translated.replace("status: active", f"status: {pt.statuses.active}")

    r = rooms.parse(translated, plan)
    assert r.decision_ids == ["D-041", "D-052"]
    assert r.corridors == ["greenhouse", "weather-station"]
    assert rooms.render(r) == translated
    assert rooms.check(r, pt) == []


def test_a_room_parsed_without_a_plan_stays_silent_rather_than_guessing():
    """A Room built by hand with no plan knows no section roles. It answers
    empty instead of reaching for a default vocabulary."""
    bare = rooms.Room(slug="x", sections=())
    assert bare.decision_ids == [] and bare.corridors == [] and bare.now == ""


# --- creating -----------------------------------------------------------

def test_new_room_has_the_whole_floor_plan_in_order(prof):
    plan = prof.floor_plan
    r = rooms.new("orchard", updated="2026-10-26", profile=prof, repo="x")
    text = rooms.render(r)
    positions = [text.index(f"## {s}") for s in plan.sections]
    assert positions == sorted(positions)
    assert text.endswith("\n")
    assert rooms.render(rooms.parse(text, plan)) == text   # new rooms round-trip


def test_new_room_defaults_to_the_profiles_active_status(prof):
    assert rooms.new("x", updated="2026-10-26", profile=prof).status == \
        prof.statuses.active


def test_new_room_rejects_an_unknown_status(prof):
    with pytest.raises(ValueError, match="status"):
        rooms.new("x", updated="2026-10-26", profile=prof, status="invented")


def test_new_room_rejects_a_status_from_another_dialect(prof, pt):
    """The nastiest version of the bug: a word that is a valid status
    somewhere, written into a palace that does not speak it."""
    with pytest.raises(ValueError, match="status"):
        rooms.new("x", updated="2026-10-26", profile=prof,
                  status=pt.statuses.active)


# --- validation ---------------------------------------------------------

def test_check_accepts_a_good_room(prof, plan):
    assert rooms.check(rooms.parse(SAMPLE, plan), prof) == []


def test_check_flags_a_missing_heading(prof, plan):
    broken = SAMPLE.replace("## People\n", "## Folks\n")
    problems = rooms.check(rooms.parse(broken, plan), prof)
    assert any("People" in p for p in problems)


def test_check_flags_an_oversized_room(prof, plan):
    fat = rooms.parse(SAMPLE, plan)
    fat = rooms.set_section(fat, plan.now,
                            "\n".join(f"line {i}" for i in range(200)))
    assert any(str(prof.limits.room_lines) in p for p in rooms.check(fat, prof))


def test_the_ceiling_comes_from_the_profile(prof, plan):
    """Not a constant: a palace that wants shorter rooms says so, and check
    enforces that number rather than the one the engine was written with."""
    from dataclasses import replace
    strict = replace(prof, limits=replace(prof.limits, room_lines=5))
    assert any("5-line" in p for p in rooms.check(rooms.parse(SAMPLE, plan), strict))


def test_check_flags_a_decision_id_that_is_not_an_id(prof, plan):
    bad = SAMPLE.replace("- D-041", "- we decided something")
    assert any("D-NNN" in p for p in rooms.check(rooms.parse(bad, plan), prof))


def test_a_freshly_created_room_passes_its_own_validator(prof):
    """Caught a latent bug: `new()` built rooms the validator then called
    broken, because presence was not recorded when the room was created."""
    assert rooms.check(rooms.new("x", updated="2026-10-26", profile=prof),
                       prof) == []


def test_filling_an_absent_section_makes_it_appear(plan):
    bare = rooms.parse("---\nupdated: 2026-10-26\nstatus: active\n---\n# x\n\n"
                       "## Now\nhi\n", plan)
    assert "## Traps" not in rooms.render(bare)
    filled = rooms.set_section(bare, "Traps", "- mind the step")
    out = rooms.render(filled)
    assert "## Traps\n- mind the step" in out
    assert rooms.render(rooms.parse(out, plan)) == out


def test_replace_status_validates(prof, plan):
    r = rooms.parse(SAMPLE, plan)
    assert rooms.replace_status(r, prof.statuses.dormant, prof).status == \
        prof.statuses.dormant
    with pytest.raises(ValueError, match="status"):
        rooms.replace_status(r, "invented", prof)


def test_replace_status_changes_nothing_else(prof, plan):
    r = rooms.parse(SAMPLE, plan)
    out = rooms.render(rooms.replace_status(r, prof.statuses.closed, prof))
    assert out.replace(f"status: {prof.statuses.closed}", "status: active") == SAMPLE


# --- line endings -------------------------------------------------------

def test_a_crlf_room_parses_and_round_trips(plan):
    """Git's autocrlf hands a Windows clone CRLF files. Before this, the
    frontmatter block stopped matching and every room silently lost its
    `updated`, `status` and `repo` — parsed fine, just empty."""
    crlf = SAMPLE.replace("\n", "\r\n")
    r = rooms.parse(crlf, plan)
    assert r.status == "active" and r.updated == "2026-10-23"
    assert r.decision_ids == ["D-041", "D-052"]
    assert rooms.render(r) == crlf          # and its own endings come back


def test_editing_a_crlf_room_keeps_it_crlf(plan):
    r = rooms.parse(SAMPLE.replace("\n", "\r\n"), plan)
    out = rooms.render(rooms.set_section(r, plan.now, "New state."))
    assert "\r\n" in out and "\n" not in out.replace("\r\n", "")
