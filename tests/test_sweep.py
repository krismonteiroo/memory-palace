"""The ball, declared — and the sweep that chases it.

This is the one thing the palace knows that no other memory system does: not
what happened, but **who owes the next move, and for how long**. Everything
here exists to turn that from a sentence someone wrote into something a program
can count.

The reading was a regular expression over Portuguese prose. It worked, and it
could only ever work for the dialect it was written for, and only for sentences
shaped the way that one person happens to write them. So a thread can now
*declare* its owner in a small marker that is the same in every language, and
the prose pattern stays as the fallback for every room that has not been
touched since.

The sweep is what that buys: the list of threads that have not moved, with the
person they are sitting with. It is the one output a memory system can give
that its owner cannot cheaply produce by reading — and the reason it is safe to
produce is that it never guesses. A thread that declares nothing is reported as
declaring nothing.
"""
import datetime as dt
import json

import pytest

from palacelib import anchor, cli, rooms, sweep, threads

from test_cli import build_home, run, snapshot

TODAY = dt.date(2026, 12, 22)


@pytest.fixture
def home(tmp_path, prof):
    return build_home(tmp_path, prof)


@pytest.fixture
def lay(home, prof):
    return anchor.Layout(home, prof)


def set_now(lay, slug, text):
    room = rooms.parse(lay.room(slug).read_text(encoding="utf-8"),
                       lay.profile.floor_plan)
    lay.room(slug).write_text(
        rooms.render(rooms.set_section(room, lay.profile.floor_plan.now, text)),
        encoding="utf-8")


def parse(text, ball=None, today=TODAY):
    from palacelib.profile import builtin
    return threads.parse_now(text, ball or builtin("en").ball, today)


# ======================================================================
#  declaring the ball
# ======================================================================

def test_a_thread_can_declare_who_has_the_ball(prof):
    t = parse("**Pump mount**: the supplier declined `ball:Dana`")[0].threads[0]
    assert t.ball == "Dana"
    assert t.declared is True


def test_a_declared_name_may_have_more_than_one_word(prof):
    t = parse("**Spec**: waiting `ball:Dana Okoye since:30/11`")[0].threads[0]
    assert t.ball == "Dana Okoye"


def test_a_declaration_can_say_when_it_started(prof):
    t = parse("**Spec**: waiting `ball:Dana since:2026-11-30`")[0].threads[0]
    assert t.since == "2026-11-30"


def test_blocked_is_a_word_on_its_own(prof):
    assert parse("**S**: x `ball:Dana blocked`")[0].threads[0].blocked
    assert not parse("**S**: x `ball:Dana`")[0].threads[0].blocked


def test_the_marker_is_the_same_in_every_dialect(pt):
    """The prose is the palace's; the declaration is the engine's. A room in
    Portuguese declares its owner with the same four letters."""
    t = parse("**Spec sheet**: parado `ball:Ana blocked`", pt.ball)[0].threads[0]
    assert t.ball == "Ana" and t.blocked and t.declared


def test_a_declaration_wins_over_the_prose_pattern(pt):
    """Both present: the one someone wrote on purpose is the one that counts."""
    t = parse("**S**: bola com o Ana — `ball:Bruno`", pt.ball)[0].threads[0]
    assert t.ball == "Bruno" and t.declared


def test_the_prose_pattern_still_reads_a_room_nobody_migrated(pt):
    t = parse("**S**: bola travada com o Ana", pt.ball)[0].threads[0]
    assert t.ball == "Ana" and t.blocked
    assert t.declared is False


def test_a_marker_that_declares_nothing_useful_is_ignored(prof):
    t = parse("**S**: see `ball:` for who")[0].threads[0]
    assert t.ball == "" and not t.declared


def test_an_ordinary_code_span_is_not_a_declaration(prof):
    """Rooms are full of code spans. Only one that opens with `ball:` counts."""
    t = parse("**S**: run `git status` and see `OVERVIEW.md`")[0].threads[0]
    assert t.ball == "" and not t.declared


def test_the_marker_survives_a_round_trip_through_the_room(lay):
    before = lay.room("orchard").read_text(encoding="utf-8")
    set_now(lay, "orchard", "**S**: x `ball:Dana since:30/11`")
    after = lay.room("orchard").read_text(encoding="utf-8")
    assert "`ball:Dana since:30/11`" in after
    room = rooms.parse(after, lay.profile.floor_plan)
    assert rooms.render(room) == after


# ======================================================================
#  the sweep
# ======================================================================

def test_a_ball_sitting_with_someone_else_too_long_is_reported(lay):
    set_now(lay, "orchard", "**Spec sheet**: sent `ball:Dana since:2026-11-01`")
    found = sweep.run(lay, today=TODAY)
    assert [t.title for t in found.stale] == ["Spec sheet"]
    assert found.stale[0].ball == "Dana"
    assert found.stale[0].days >= 50


def test_a_ball_that_moved_recently_is_left_alone(lay):
    set_now(lay, "orchard", "**Spec sheet**: sent `ball:Dana since:2026-12-20`")
    assert sweep.run(lay, today=TODAY).stale == []


def test_my_own_ball_is_not_chased(lay, prof):
    """The sweep is a list of people to chase. Something waiting on you is a
    different list, and conflating them makes both useless."""
    set_now(lay, "orchard", "**Mine**: todo `ball:me since:2026-01-01`")
    found = sweep.run(lay, today=TODAY)
    assert found.stale == []
    assert [t.title for t in found.mine] == ["Mine"]


def test_a_thread_with_no_owner_is_reported_as_having_none(lay):
    """Not a defect — a thread with no next move is a thread with no next
    move. But it is worth seeing, because usually it means one was forgotten."""
    set_now(lay, "orchard", "**Orphan**: nobody said whose it is")
    assert [t.title for t in sweep.run(lay, today=TODAY).ownerless] == ["Orphan"]


def test_a_blocked_thread_is_called_out_separately(lay):
    set_now(lay, "orchard", "**Stuck**: x `ball:Dana blocked since:2026-11-01`")
    found = sweep.run(lay, today=TODAY)
    assert [t.title for t in found.blocked] == ["Stuck"]


def test_the_threshold_comes_from_the_profile(lay, prof):
    from dataclasses import replace
    set_now(lay, "orchard", "**S**: x `ball:Dana since:2026-12-19`")
    patient = anchor.Layout(lay.home, prof)
    assert sweep.run(patient, today=TODAY).stale == []
    strict = anchor.Layout(lay.home, replace(
        prof, limits=replace(prof.limits, ball_stale_days=1)))
    assert len(sweep.run(strict, today=TODAY).stale) == 1


def test_a_room_that_has_not_been_touched_in_a_long_time_is_reported(lay, prof):
    found = sweep.run(lay, today=TODAY)       # the fixture room says 2026-10-20
    assert "orchard" in [r.slug for r in found.stale_rooms]
    assert found.stale_rooms[0].days > prof.limits.stale_days


def test_a_room_can_set_its_own_patience(lay, prof):
    """OKF has a field for exactly this. A room that is meant to sit still for
    a quarter should not be nagged about every month."""
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.set_meta(room, "stale_after", "2027-06-01")),
        encoding="utf-8")
    assert [r.slug for r in sweep.run(lay, today=TODAY).stale_rooms] == []


def test_the_sweep_never_guesses_a_track_or_an_owner(lay):
    """The rule the whole reader is built on, restated where it matters most:
    anything not declared comes back empty rather than plausible."""
    set_now(lay, "orchard",
            "### Track 2\n\n**A**: Dana mentioned something about this")
    found = sweep.run(lay, today=TODAY)
    assert [t.ball for t in found.ownerless] == [""]


def test_the_sweep_writes_nothing(lay):
    set_now(lay, "orchard", "**S**: x `ball:Dana since:2026-01-01`")
    before = snapshot(lay.home)
    sweep.run(lay, today=TODAY)
    assert snapshot(lay.home) == before


# ======================================================================
#  through the CLI
# ======================================================================

def test_palace_sweep_lists_what_is_waiting(home, lay, capsys):
    set_now(lay, "orchard", "**Spec sheet**: sent `ball:Dana since:2026-11-01`")
    capsys.readouterr()
    assert run(home, "sweep") == 0
    out = capsys.readouterr().out
    assert "Spec sheet" in out and "Dana" in out and "orchard" in out


def test_palace_sweep_says_so_when_nothing_is_waiting(home, lay, capsys):
    set_now(lay, "orchard", "**S**: x `ball:Dana since:2026-12-21`")
    # the fixture room is itself months old, so bring it up to date first —
    # otherwise "nothing is waiting" would be false, and the sweep says so
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       lay.profile.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.touch(room, TODAY.isoformat())), encoding="utf-8")
    capsys.readouterr()
    run(home, "sweep")
    assert "nothing" in capsys.readouterr().out.lower()


def test_palace_sweep_has_a_machine_readable_form(home, lay, capsys):
    set_now(lay, "orchard", "**Spec sheet**: sent `ball:Dana since:2026-11-01`")
    capsys.readouterr()
    run(home, "sweep", "--json")
    data = json.loads(capsys.readouterr().out)
    assert data["stale"][0]["title"] == "Spec sheet"
    assert data["stale"][0]["ball"] == "Dana"
    assert data["stale"][0]["room"] == "orchard"


def test_palace_sweep_is_read_only(home, lay):
    before = snapshot(home)
    run(home, "sweep")
    assert snapshot(home) == before
