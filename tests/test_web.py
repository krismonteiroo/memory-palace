"""The web view: a mirror that may not lie.

Three things are worth pinning here:

* **it never writes.** The handler has one verb, and the suite asserts the
  bytes on disk are identical after a full crawl.
* **a slug is not a path.** ``/room/../../STATE`` must 404, not read a file.
* **the join is real.** A room cites ``D-001``; the page must show the
  decision's *text*, or the whole point of the view is gone.
"""
import datetime as dt
import re

import pytest

from palacelib import anchor, audit, cli, decisions, rooms, state, web
from palacelib.anchor import Layout

TODAY = dt.date(2026, 12, 2)


@pytest.fixture
def lay(tmp_path, prof):
    """A small palace: one room in the atrium, one dormant, three decisions."""
    h = tmp_path / "hub"
    (h / "palace" / "rooms").mkdir(parents=True)
    fp, t = prof.floor_plan, prof.decisions.table
    (h / "palace" / "decisions.md").write_text(
        f"# {prof.decisions.title}\n\n{t.header}\n{t.rule}\n"
        "| D-001 | 2026-10-19 | orchard | drip over sprinkler "
        "| the trial plot cannot pause | field notes |\n"
        "| D-002 | 2026-10-20 | orchard | the old pump stays | reason on record "
        "| field notes | superseded_by: D-003 |\n"
        "| D-003 | 2026-10-21 | orchard | the old pump goes | supplier changed "
        "| field notes | supersedes: D-002 |\n",
        encoding="utf-8")

    orchard = rooms.new("orchard", updated="2026-11-30", profile=prof, repo=str(h))
    orchard = rooms.set_section(orchard, fp.now,
                                "After the quote: **Dana** questions the line.")
    orchard = rooms.set_section(orchard, "Door", "The drip irrigation build.")
    orchard = rooms.set_section(orchard, fp.decisions, "- D-001\n- D-003")
    orchard = rooms.set_section(orchard, fp.corridors, "- [[permits]]\n- [[ghost]]")
    (h / "palace" / "rooms" / "orchard.md").write_text(rooms.render(orchard),
                                                       encoding="utf-8")

    permits = rooms.replace_status(
        rooms.new("permits", updated="2026-10-26", profile=prof),
        prof.statuses.dormant, prof)
    permits = rooms.set_section(permits, "Door", "Every permit in one place.")
    (h / "palace" / "rooms" / "permits.md").write_text(rooms.render(permits),
                                                       encoding="utf-8")

    st = state.upsert(state.new(prof), "orchard", "post-quote", "answer Dana")
    st = state.set_now(st, "Day closed: nine repos and the palace standing.")
    (h / "STATE.md").write_text(state.render(st), encoding="utf-8")
    return Layout(h, prof)


def snapshot(home):
    return {p.relative_to(home).as_posix(): p.read_bytes()
            for p in home.rglob("*") if p.is_file()}


# --- markdown ----------------------------------------------------------

def test_markdown_escapes_before_it_formats():
    out = web.md("<script>alert(1)</script> & co")
    assert "<script>" not in out
    assert "&lt;script&gt;" in out and "&amp;" in out


def test_markdown_covers_what_the_rooms_use():
    out = web.md("**forte** e `código` e [[kris]] e [x](https://a.b)\n\n"
                 "- um\n  - aninhado\n\n> nota\n\n| A | B |\n|---|---|\n| 1 | 2 |")
    assert "<strong>forte</strong>" in out
    assert "<code>código</code>" in out
    assert '<a class="wiki" href="/room/kris">kris</a>' in out
    assert '<a href="https://a.b">x</a>' in out
    assert "<li>um</li>" in out and "<li>aninhado</li>" in out
    assert "<blockquote>" in out
    assert "<th>A</th>" in out and "<td>2</td>" in out


def test_markdown_does_not_format_inside_code():
    assert "<strong>" not in web.md("`a **b** c`")


def test_a_javascript_url_never_becomes_a_link():
    out = web.md("[clique](javascript:alert(1))")
    assert "<a" not in out


def test_an_escaped_pipe_stays_one_cell():
    out = web.md("| A | B |\n|---|---|\n" + r"| x \| y | z |")
    assert out.count("<td>") == 2
    assert "x | y" in out


# --- the atrium --------------------------------------------------------

def test_atrium_shows_the_now_and_one_card_per_state_row(lay):
    page = web.page_atrium(lay, TODAY)
    assert "nine repos" in page
    assert 'href="/room/orchard"' in page
    assert "answer Dana" in page          # what the atrium says
    assert "questions the line" in page           # what the room says, beside it


def test_atrium_lists_a_dormant_room_apart(lay):
    page = web.page_atrium(lay, TODAY)
    assert "Dormant" in page
    assert "Every permit" in page


def test_atrium_flags_a_state_row_with_no_room_file(lay):
    st = state.upsert(audit.load_state(lay), "ghost", "x", "y")
    lay.state.write_text(state.render(st), encoding="utf-8")
    assert "no room file" in web.page_atrium(lay, TODAY)


def test_atrium_flags_an_active_room_missing_from_the_atrium(lay):
    solta = rooms.new("solta", updated="2026-11-01", profile=lay.profile)
    lay.room("solta").write_text(rooms.render(solta), encoding="utf-8")
    assert "not in the atrium" in web.page_atrium(lay, TODAY)


# --- a room ------------------------------------------------------------

def test_room_shows_the_whole_floor_plan(lay):
    page = web.page_room(lay, "orchard", TODAY)
    for heading in lay.profile.floor_plan.sections:
        assert f">{heading}</h2>" in page, f"{heading} missing from the page"


def test_room_shows_the_text_of_the_decisions_it_cites(lay):
    page = web.page_room(lay, "orchard", TODAY)
    assert "drip over sprinkler" in page
    assert "the trial plot cannot pause" in page     # the why comes along


def test_room_renders_the_supersede_chain(lay):
    page = web.page_room(lay, "orchard", TODAY)
    assert "supersed" in page and "D-002" in page


def test_room_flags_a_decision_that_is_not_in_the_log(lay):
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       lay.profile.floor_plan)
    room = rooms.set_section(room, lay.profile.floor_plan.decisions,
                             "- D-001\n- D-999")
    lay.room("orchard").write_text(rooms.render(room), encoding="utf-8")
    page = web.page_room(lay, "orchard", TODAY)
    assert "D-999" in page and "absent from decisions.md" in page


def test_room_shows_decisions_of_this_project_that_it_does_not_cite(lay):
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       lay.profile.floor_plan)
    room = rooms.set_section(room, lay.profile.floor_plan.decisions, "- D-001")
    lay.room("orchard").write_text(rooms.render(room), encoding="utf-8")
    page = web.page_room(lay, "orchard", TODAY)
    assert "the room does not cite" in page
    assert "the old pump goes" in page


def test_room_flags_a_corridor_leading_nowhere(lay):
    page = web.page_room(lay, "orchard", TODAY)
    assert 'href="/room/permits"' in page
    assert "ghost" in page and "flag" in page


# --- decisions and health ---------------------------------------------

def test_decisions_page_keeps_both_halves_of_a_chain(lay):
    page = web.page_decisions(lay)
    assert "the old pump stays" in page and "the old pump goes" in page
    assert "dec dim" in page              # the superseded one is dimmed, not hidden


def test_decisions_page_filters_by_project(lay):
    assert "D-001" in web.page_decisions(lay, "orchard")
    assert "No decision" in web.page_decisions(lay, "nonexistent")


def test_check_page_says_the_same_thing_as_palace_check(lay, capsys):
    cli.cmd_check(None, lay)
    printed = capsys.readouterr().out.strip().splitlines()
    page = web.page_check(lay, TODAY)
    for line in printed[:-1]:                     # last line is the count
        _, _, what = line.partition(": ")
        assert what.split(",")[0][:40] in re.sub(r"<[^>]+>", "", page)


def test_check_page_is_clean_when_the_palace_is(lay):
    lay.room("orchard").write_text(
        rooms.render(rooms.set_section(
            rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                        lay.profile.floor_plan),
            lay.profile.floor_plan.corridors, "- [[permits]]")), encoding="utf-8")
    assert audit.problems(lay) == []
    assert "palace ok" in web.page_check(lay, TODAY)


# --- routing -----------------------------------------------------------

class _Route:
    """The routing table, exercised without a socket."""

    def __init__(self, lay):
        self.h = web.make_handler(lay)

    def __call__(self, path, query=None):
        return web.PalaceHandler._route(self.h, path, query or {})


def test_known_routes_answer_200(lay):
    route = _Route(lay)
    for path in ("/", "/decisions", "/check", "/room/orchard", "/room/permits"):
        assert route(path)[1] == 200, path


@pytest.mark.parametrize("path", [
    "/room/../../STATE",
    "/room/..%2f..%2fSTATE.md",
    "/room/",
    "/room/nao-existe",
    "/palace/decisions.md",
    "/qualquer-coisa",
])
def test_a_slug_is_never_a_path(lay, path):
    body, code = _Route(lay)(path)
    assert code == 404
    assert "Day closed" not in body          # nothing of the palace leaked


def test_a_broken_file_shows_the_traceback_not_a_blank_page(lay):
    lay.decisions.write_text(f"# {lay.profile.decisions.title}\n", encoding="utf-8")
    body, code = _Route(lay)("/room/orchard")
    assert code == 200                        # a missing decision is a flag, not a crash
    assert "D-001" in body


def test_reading_the_whole_view_writes_nothing(lay):
    before = snapshot(lay.home)
    route = _Route(lay)
    for path in ("/", "/decisions", "/check", "/room/orchard", "/room/permits", "/nope"):
        route(path)
    assert snapshot(lay.home) == before


def test_the_handler_has_no_write_verb():
    verbs = [n for n in dir(web.PalaceHandler) if n.startswith("do_")]
    assert verbs == ["do_GET"]


# --- threads, grouped the way the room declared ------------------------

NOW = (
    "Source of all of it: `OVERVIEW.md`.\n\n"
    "### Track 1 · Fast-Track Samples\n\n"
    "**Housing attach**: goes on the TWS line (27/11) — ball with Me\n\n"
    "### Track 2 · R&D Line\n\n"
    "**Pump mount 8\"**: the supplier declined (30/11) — ball with Dana\n"
    "**Arrival formats**: 8\" ring, housing in a tray\n"
    "**Spec sheet**: ball stuck with Sam\n"
)


@pytest.fixture
def grouped(lay):
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       lay.profile.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.set_section(room, lay.profile.floor_plan.now, NOW)),
        encoding="utf-8")
    return lay


def test_the_room_page_shows_the_groups_the_room_declared(grouped):
    page = web.page_room(grouped, "orchard", TODAY)
    assert "Track 1 · Fast-Track Samples" in page
    assert "Track 2 · R&amp;D Line" in page        # escaped, as it must be
    assert "Housing attach" in page and "Pump mount" in page


def test_each_thread_carries_the_ball_the_room_named(grouped):
    page = web.page_room(grouped, "orchard", TODAY)
    assert "your move" in page                 # "ball with Me"
    assert "with Dana" in page
    assert "stuck with Sam" in page


def test_a_thread_with_no_ball_gets_no_badge(grouped):
    """Most unowned threads are finished, not orphaned. The page must not
    turn 'nothing pending' into a complaint."""
    page = web.page_room(grouped, "orchard", TODAY)
    assert "sem dono" not in page
    assert "Arrival formats" in page     # still shown, just unbadged


def test_the_last_move_is_shown_when_the_text_dates_it(grouped):
    page = web.page_room(grouped, "orchard", TODAY)
    assert "move: 27/11" in page and "move: 30/11" in page


def test_loose_prose_in_a_group_survives_as_prose(grouped):
    assert "Source of all of it" in web.page_room(grouped, "orchard", TODAY)


def test_a_room_that_declared_nothing_reads_as_it_always_did(lay):
    """A room of plain prose — no cards, no scoreboard, no change."""
    page = web.page_room(lay, "permits", TODAY)
    assert 'class="thread' not in page
    assert "threads</span>" not in page


def test_the_atrium_swaps_the_wall_for_a_scoreboard(grouped):
    page = web.page_atrium(grouped, TODAY)
    assert "Track 2 · R&amp;D Line" in page or "Track 2 · R&D Line" in page
    assert "Your move" in page               # the atrium card's own label
    assert "the supplier declined" not in page   # the wall stays in the room


def test_the_check_page_counts_the_balls_per_room(grouped):
    page = web.page_check(grouped, TODAY)
    assert "Declared threads" in page


def test_a_busy_port_raises_instead_of_sharing(lay):
    """On Windows SO_REUSEADDR would let the bind succeed on a port that is
    already listening — and you would read another app believing it is the
    palace. The server must refuse."""
    import socket
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen(1)
    port = taken.getsockname()[1]
    try:
        with pytest.raises(OSError):
            web.serve(lay.home, "127.0.0.1", port)
    finally:
        taken.close()


def test_a_declaration_is_shown_as_a_badge_and_not_also_as_text(lay):
    """The badge *is* the marker, rendered. Printing the raw span underneath
    it says the same thing twice and makes the page look like a draft."""
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       lay.profile.floor_plan)
    room = rooms.set_section(room, lay.profile.floor_plan.now,
                             "**Spec**: sent and waiting `ball:Dana since:2026-10-01`")
    lay.room("orchard").write_text(rooms.render(room), encoding="utf-8")
    page = web.page_room(lay, "orchard", TODAY)
    assert "with Dana" in page                     # the badge
    assert "ball:Dana" not in page                 # ...and not the raw marker
    assert "sent and waiting" in page              # the prose survives
