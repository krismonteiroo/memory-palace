"""Proposals: how anything outside a session gets a say.

Most of what a palace should know does not happen inside an AI session. It
arrives by email, in a meeting, from a supplier who finally answered. The
palace cannot watch any of that — but the tools that already do can hand it
over, and the inbox is where they hand it.

**The dependency points the right way.** The engine defines the shape of a
proposal and nothing else. It does not know what a triage brief looks like, or
a task ledger, or any one person's email pipeline — those live in private
repositories and change on their own schedule, and an engine that parsed them
would be broken by every change it did not make. A feeder emits the documented
shape; `ingest` files it.

**Nothing in the inbox is true yet.** A proposal is a thing someone might
accept. It changes no room, no decision and no atrium line until `accept` is
run, and `accept` applies exactly one. That is the whole reason the automatic
path is safe to have at all: the machine proposes, and the judgement stays
where it was.
"""
import json

import pytest

from palacelib import anchor, ingest, rooms

from test_cli import build_home, run, snapshot


@pytest.fixture
def home(tmp_path, prof):
    return build_home(tmp_path, prof)


@pytest.fixture
def lay(home, prof):
    return anchor.Layout(home, prof)


def proposal(**over):
    base = {"source": "mailflow", "room": "orchard", "kind": "decision",
            "evidence": "mail 146, 02/12",
            "payload": {"what": "go with the standard bonder",
                        "why": "the clean-cell version was refused",
                        "source": "Bruno, 02/12"}}
    base.update(over)
    return base


def drop(tmp_path, *proposals):
    f = tmp_path / "feed.json"
    f.write_text(json.dumps(list(proposals), ensure_ascii=False), encoding="utf-8")
    return f


# --- filing --------------------------------------------------------------

def test_a_proposal_lands_in_the_inbox_and_nowhere_else(home, lay, tmp_path):
    before = snapshot(home)
    assert run(home, "ingest", "--from", str(drop(tmp_path, proposal()))) == 0
    after = snapshot(home)
    new = set(after) - set(before)
    assert new and all("inbox" in p for p in new), f"it also wrote {new}"
    assert {k: v for k, v in after.items() if k in before} == before


def test_filing_the_same_feed_twice_does_not_file_it_twice(home, lay, tmp_path):
    """A feeder runs on a schedule. If re-running it doubled the inbox,
    nobody would run it on a schedule."""
    f = drop(tmp_path, proposal())
    run(home, "ingest", "--from", str(f))
    run(home, "ingest", "--from", str(f))
    assert len(ingest.pending(lay)) == 1


def test_two_different_proposals_both_land(home, lay, tmp_path):
    run(home, "ingest", "--from", str(drop(
        tmp_path, proposal(), proposal(evidence="mail 147, 03/12"))))
    assert len(ingest.pending(lay)) == 2


def test_a_proposal_for_an_unknown_room_is_refused_loudly(home, tmp_path, capsys):
    rc = run(home, "ingest", "--from",
             str(drop(tmp_path, proposal(room="no-such-room"))))
    assert rc != 0
    assert "no-such-room" in capsys.readouterr().err


def test_a_proposal_of_an_unknown_kind_is_refused(home, tmp_path, capsys):
    assert run(home, "ingest", "--from",
               str(drop(tmp_path, proposal(kind="teleport")))) != 0
    assert "kind" in capsys.readouterr().err.lower()


def test_a_feed_that_is_not_json_is_refused_without_writing(home, tmp_path, capsys):
    bad = tmp_path / "feed.json"
    bad.write_text("{ not json", encoding="utf-8")
    before = snapshot(home)
    assert run(home, "ingest", "--from", str(bad)) != 0
    assert snapshot(home) == before


def test_ingest_rehearses(home, lay, tmp_path):
    before = snapshot(home)
    assert run(home, "ingest", "--from", str(drop(tmp_path, proposal())),
               "--dry-run") == 0
    assert snapshot(home) == before


# --- reading -------------------------------------------------------------

def test_the_inbox_lists_what_is_waiting_with_where_it_came_from(home, lay,
                                                                 tmp_path, capsys):
    run(home, "ingest", "--from", str(drop(tmp_path, proposal())))
    capsys.readouterr()
    assert run(home, "inbox") == 0
    out = capsys.readouterr().out
    assert "orchard" in out and "mailflow" in out and "mail 146" in out


def test_an_empty_inbox_says_so(home, capsys):
    run(home, "inbox")
    assert "nothing" in capsys.readouterr().out.lower()


def test_a_proposal_can_be_read_in_full_before_being_judged(home, lay,
                                                            tmp_path, capsys):
    run(home, "ingest", "--from", str(drop(tmp_path, proposal())))
    pid = ingest.pending(lay)[0].id
    capsys.readouterr()
    run(home, "inbox", "--show", pid)
    out = capsys.readouterr().out
    assert "the clean-cell version was refused" in out


# --- accepting -----------------------------------------------------------

def test_accepting_a_decision_records_it_and_clears_the_proposal(home, lay,
                                                                 prof, capsys):
    from test_cli import read_decisions
    run(home, "ingest", "--from", str(drop(home, proposal())))
    pid = ingest.pending(lay)[0].id
    assert run(home, "accept", pid) == 0
    rows = read_decisions(home, prof)
    assert rows[-1].what == "go with the standard bonder"
    assert rows[-1].project == "orchard"
    assert ingest.pending(lay) == []


def test_accepting_applies_exactly_one_proposal(home, lay, prof):
    from test_cli import read_decisions
    run(home, "ingest", "--from", str(drop(
        home, proposal(), proposal(evidence="second",
                                   payload={"what": "b", "why": "y",
                                            "source": "s"}))))
    first = ingest.pending(lay)[0]
    before = len(read_decisions(home, prof))
    run(home, "accept", first.id)
    assert len(read_decisions(home, prof)) == before + 1
    assert len(ingest.pending(lay)) == 1


def test_accepting_an_unknown_id_fails_and_lists_what_is_there(home, lay,
                                                               tmp_path, capsys):
    run(home, "ingest", "--from", str(drop(tmp_path, proposal())))
    capsys.readouterr()
    assert run(home, "accept", "p-does-not-exist") != 0
    assert ingest.pending(lay)[0].id in capsys.readouterr().err


def test_accept_rehearses(home, lay, tmp_path):
    run(home, "ingest", "--from", str(drop(tmp_path, proposal())))
    pid = ingest.pending(lay)[0].id
    before = snapshot(home)
    assert run(home, "accept", pid, "--dry-run") == 0
    assert snapshot(home) == before
    assert ingest.pending(lay), "a rehearsal consumed the proposal"


def test_a_failed_accept_leaves_the_proposal_where_it_was(home, lay, monkeypatch):
    """Otherwise a half-applied proposal is gone and nobody can retry it."""
    run(home, "ingest", "--from", str(drop(home, proposal())))
    pid = ingest.pending(lay)[0].id
    import palacelib.cli as c
    monkeypatch.setattr(c, "_write",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("full")))
    assert run(home, "accept", pid) != 0
    assert [p.id for p in ingest.pending(lay)] == [pid]


# --- discarding ----------------------------------------------------------

def test_discarding_removes_it_and_changes_nothing_else(home, lay, prof,
                                                        tmp_path):
    from test_cli import read_decisions
    run(home, "ingest", "--from", str(drop(tmp_path, proposal())))
    before = len(read_decisions(home, prof))
    pid = ingest.pending(lay)[0].id
    assert run(home, "discard", pid) == 0
    assert ingest.pending(lay) == []
    assert len(read_decisions(home, prof)) == before


# --- the session feeder --------------------------------------------------

def test_the_journal_becomes_a_checkpoint_proposal(home, lay, prof, tmp_path):
    """The other half of "never having to remember": what the hooks recorded
    turns into something waiting to be accepted, not into a room edit."""
    import datetime as dt
    from palacelib import hooks
    repo = tmp_path / "work"
    repo.mkdir()
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.set_meta(room, "repo", str(repo))), encoding="utf-8")
    today = dt.date(2026, 12, 22)
    hooks.on_stop(lay, {"session_id": "s1", "cwd": str(repo)},
                  evidence={"files_changed": 4, "lines_changed": 9},
                  autoclose="nudge", today=today)

    assert run(home, "ingest", "session") == 0
    waiting = ingest.pending(lay)
    assert [p.kind for p in waiting] == ["checkpoint"]
    assert waiting[0].room == "orchard"
    assert "4" in json.dumps(waiting[0].payload)


def test_the_session_feeder_proposes_nothing_when_nothing_is_unrecorded(home):
    assert run(home, "ingest", "session") == 0
    from palacelib import ingest as ing
    assert ing.pending(anchor.Layout(home)) == []


def test_a_checkpoint_proposal_is_never_applied_automatically(home, lay, prof,
                                                              tmp_path):
    """Accepting it hands the work to whoever is reading, with the facts
    attached. It cannot write the room itself — that needs judgement, and
    judgement is the thing the automatic path never has."""
    import datetime as dt
    from palacelib import hooks
    repo = tmp_path / "w"
    repo.mkdir()
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.set_meta(room, "repo", str(repo))), encoding="utf-8")
    hooks.on_stop(lay, {"session_id": "s1", "cwd": str(repo)},
                  evidence={"files_changed": 1, "lines_changed": 1},
                  autoclose="nudge", today=dt.date(2026, 12, 22))
    run(home, "ingest", "session")
    pid = ingest.pending(lay)[0].id
    room_before = lay.room("orchard").read_bytes()
    run(home, "accept", pid)
    assert lay.room("orchard").read_bytes() == room_before
