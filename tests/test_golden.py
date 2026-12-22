"""The regression that runs against a real palace, not a fixture.

A fixture is written by the person writing the test, so it contains the cases
they thought of. A palace that has been lived in for months contains the ones
they did not: a room with a section the format does not know, a decision whose
text holds a pipe, a hand edit made at speed in an editor that writes CRLF.

So this module opens an actual palace and asserts the engine can read and
rewrite every file in it without moving a byte. It is the test that stands
between a refactor and someone's memory.

**Opt-in by path.** It runs only when ``PALACE_GOLDEN`` names a palace. It will
not go looking for one: discovering a stranger's palace through their config
and then failing their test run because *their* atrium is over its ceiling
would be an unpleasant surprise, and their palace is not this suite's business.

**It never prints content.** Every assertion message carries a filename and an
offset and nothing else. A test that dumps a private room into a CI log is a
worse failure than the one it was reporting.

This is characterisation, not test-first: it pins behaviour that already
exists, so that changing it has to be deliberate.
"""
import os
import pathlib

import pytest

from palacelib import anchor, audit, decisions, rooms, state

GOLDEN = os.environ.get("PALACE_GOLDEN", "").strip()

pytestmark = pytest.mark.skipif(
    not GOLDEN,
    reason="set PALACE_GOLDEN=<path to a real palace> to run the regression")


@pytest.fixture(scope="module")
def lay():
    home = pathlib.Path(GOLDEN).expanduser()
    if not anchor.is_palace(home):
        pytest.skip(f"PALACE_GOLDEN={home} has no palace/ directory")
    return anchor.Layout(home)


def first_difference(a: str, b: str) -> int:
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return i
    return min(len(a), len(b))


# --- nothing moves ------------------------------------------------------

def test_every_room_round_trips_byte_for_byte(lay):
    """The one that matters. Every command that opens a room re-renders it;
    if this drifts, hand edits erode a little on each automated touch."""
    files = sorted(lay.rooms_dir.glob("*.md"))
    assert files, "the golden palace has no rooms"
    for f in files:
        raw = f.read_text(encoding="utf-8")
        out = rooms.render(rooms.parse(raw, lay.profile.floor_plan))
        assert out == raw, (f"{f.name} changed on a read/write cycle, first at "
                            f"byte {first_difference(raw, out)}")


def test_the_atrium_round_trips_byte_for_byte(lay):
    raw = lay.state.read_text(encoding="utf-8")
    out = state.render(state.parse(raw, lay.profile))
    assert out == raw, (f"{lay.state.name} changed, first at byte "
                        f"{first_difference(raw, out)}")


def test_every_decision_survives_a_read(lay):
    raw = lay.decisions.read_text(encoding="utf-8")
    rows = decisions.parse(raw, lay.profile)
    assert rows, "the golden palace has no decisions"
    # every row the file holds is a row the parser found: counted, not compared,
    # so a failure says "3 rows lost" and not which three
    on_disk = len([l for l in raw.splitlines()
                   if l.strip().startswith("| D-")])
    assert len(rows) == on_disk, f"{on_disk - len(rows)} decision row(s) unread"


# --- it still reads as a palace -----------------------------------------

def test_the_golden_palace_passes_its_own_check(lay):
    problems = audit.problems(lay)
    assert problems == [], f"{len(problems)} problem(s); run `palace check`"


def test_the_profile_the_palace_declares_actually_fits_it(lay):
    """The failure mode profiles introduced: content in one dialect, a profile
    naming another. It shows up here as every room missing every section."""
    plan = lay.profile.floor_plan
    for f in sorted(lay.rooms_dir.glob("*.md")):
        room = rooms.parse(f.read_text(encoding="utf-8"), plan)
        missing = [s for s in plan.sections if s not in room.present]
        assert len(missing) < len(plan.sections), (
            f"{f.name} shares no section with the declared profile "
            f"({lay.profile.language}) — wrong dialect?")


def test_reading_the_whole_palace_writes_nothing(lay):
    before = {p: p.stat().st_mtime_ns for p in lay.home.rglob("*") if p.is_file()}
    audit.problems(lay)
    audit.health(lay)
    audit.expected_index(lay)
    after = {p: p.stat().st_mtime_ns for p in lay.home.rglob("*") if p.is_file()}
    assert after == before
