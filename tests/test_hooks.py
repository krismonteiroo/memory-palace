"""The hooks: the part that writes without being asked.

Everything else in this project waits to be told. This does not, which makes it
the most dangerous code here and the reason the negatives come first. They are
the specification; the behaviour is what has to fit them.

* **Fires once per session.** Never twice, however many times the host calls.
* **Never when the session changed nothing.** A session that read some files
  has nothing to record and must not say otherwise.
* **Respects `autoclose = off`.** The setting is the owner's, not ours.
* **Fails open.** An internal error exits 0 with empty output. A broken hook
  that blocks the agent is worse than no hook at all — it is a tool that makes
  the machine unusable and does not say why.

And one rule that shapes the whole design: **nothing on the automatic path is
written by a model.** The journal records facts a program can observe — what
changed, when, where. Anything needing judgement is proposed, never applied.
"""
import datetime as dt
import json

import pytest

from palacelib import anchor, audit, hooks

from test_cli import build_home, snapshot

TODAY = dt.date(2026, 12, 22)
SESSION = "sess-abc123"


@pytest.fixture
def home(tmp_path, prof):
    return build_home(tmp_path, prof)


@pytest.fixture
def lay(home, prof):
    return anchor.Layout(home, prof)


@pytest.fixture
def repo(tmp_path, lay, prof):
    """A folder a room actually owns, with something changed in it.

    The room has to declare the repo. A folder no room claims has nothing to
    nudge about, and nudging anyway would push someone into opening a room for
    every one-off task — which is what the birth threshold exists to prevent.
    """
    from palacelib import rooms
    d = tmp_path / "work"
    d.mkdir()
    (d / "a.txt").write_text("changed\n", encoding="utf-8")
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.set_meta(room, "repo", str(d))), encoding="utf-8")
    return d


def stop_payload(cwd, session=SESSION, host="claude", **extra):
    if host == "claude":
        return {"session_id": session, "hook_event_name": "Stop",
                "cwd": str(cwd), "permission_mode": "default", **extra}
    return {"conversationId": session, "hookEventName": "Stop",
            "cwd": str(cwd), "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False, **extra}


def start_payload(cwd, session=SESSION, host="claude"):
    if host == "claude":
        return {"session_id": session, "hook_event_name": "SessionStart",
                "cwd": str(cwd), "permission_mode": "default"}
    return {"conversationId": session, "hookEventName": "SessionStart",
            "cwd": str(cwd)}


def changed(n=3):
    """What a session that touched files looks like to the hook."""
    return {"files_changed": n, "lines_changed": 42}


# ======================================================================
#  the negatives — these are the contract
# ======================================================================

def test_the_close_is_asked_for_once_per_session_and_never_twice(lay, repo):
    first = hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                          autoclose="block", today=TODAY)
    second = hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                           autoclose="block", today=TODAY)
    assert hooks.asks_to_continue(first, "claude")
    assert not hooks.asks_to_continue(second), "it asked the same session twice"


def test_a_different_session_is_asked_on_its_own_merits(lay, repo):
    hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                  autoclose="block", today=TODAY)
    other = hooks.on_stop(lay, stop_payload(repo, session="sess-other"),
                          evidence=changed(), autoclose="block", today=TODAY)
    assert hooks.asks_to_continue(other, "claude")


def test_a_folder_no_room_claims_gets_no_nudge(lay, tmp_path):
    """Nudging about an unclaimed folder would push someone into opening a
    room for every one-off task."""
    stray = tmp_path / "stray"
    stray.mkdir()
    hooks.on_stop(lay, stop_payload(stray), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    assert hooks.on_session_start(lay, start_payload(stray), today=TODAY) == {}


def test_a_session_that_changed_nothing_is_left_alone(lay, repo):
    out = hooks.on_stop(lay, stop_payload(repo),
                        evidence={"files_changed": 0, "lines_changed": 0},
                        autoclose="block", today=TODAY)
    assert not hooks.asks_to_continue(out)
    assert out == {} or not out.get("hookSpecificOutput")


def test_autoclose_off_never_asks_for_anything(lay, repo):
    out = hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                        autoclose="off", today=TODAY)
    assert not hooks.asks_to_continue(out)


def test_autoclose_nudge_mentions_it_but_does_not_block(lay, repo):
    """The default. It says what is unrecorded and lets the turn end — the
    owner watches it behave before letting it take the wheel."""
    out = hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                        autoclose="nudge", today=TODAY)
    assert not hooks.asks_to_continue(out)
    assert "checkpoint" in json.dumps(out).lower()


def test_an_internal_error_fails_open_and_says_nothing(lay, repo, monkeypatch):
    """A hook that crashes must not be able to stop the agent working. Exit 0,
    empty output, and the failure goes to stderr where a person can find it."""
    monkeypatch.setattr(hooks, "_append_journal",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("full")))
    out = hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                        autoclose="block", today=TODAY)
    assert out == {}


def test_a_hook_never_blocks_in_a_read_only_session(lay, repo):
    """Plan mode changes nothing by definition, so there is nothing to close
    and no reason to hold the turn open."""
    out = hooks.on_stop(lay, stop_payload(repo, permission_mode="plan"),
                        evidence=changed(), autoclose="block", today=TODAY)
    assert not hooks.asks_to_continue(out)


def test_antigravity_is_never_asked_twice_within_one_turn(lay, repo):
    """Its own flag says the agent is already doing what a Stop hook asked
    for. Asking again there is how a loop starts."""
    out = hooks.on_stop(lay, stop_payload(repo, host="antigravity",
                                          continuationActive=True),
                        evidence=changed(), autoclose="block", today=TODAY,
                        host="antigravity")
    assert not hooks.asks_to_continue(out, "antigravity")


def test_no_automatic_path_ever_calls_a_model(lay, repo):
    """Stated as a test because it is the promise that makes the automatic
    writes safe: everything written without being asked is observable fact."""
    import palacelib.hooks as h
    source = __import__("pathlib").Path(h.__file__).read_text(encoding="utf-8")
    for word in ("openai", "anthropic", "completion", "prompt("):
        assert word not in source.lower()


# ======================================================================
#  tier 1 — the journal
# ======================================================================

def test_the_journal_records_what_a_program_can_see(lay, repo):
    hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    rows = hooks.read_journal(lay, TODAY)
    assert len(rows) == 1
    row = rows[0]
    assert row["session"] == SESSION
    assert row["cwd"] == str(repo)
    assert row["files_changed"] == 3
    assert row["date"] == TODAY.isoformat()
    assert row["host"] == "claude"


def test_the_journal_holds_no_prose_at_all(lay, repo):
    """It cannot be wrong about what happened, because it never says what
    happened — only what changed."""
    hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    row = hooks.read_journal(lay, TODAY)[0]
    for value in row.values():
        assert not (isinstance(value, str) and len(value) > 300)
    assert "summary" not in row and "text" not in row


def test_the_journal_is_one_json_object_per_line(lay, repo):
    for i in range(3):
        hooks.on_stop(lay, stop_payload(repo, session=f"s{i}"),
                      evidence=changed(), autoclose="nudge", today=TODAY)
    raw = hooks.journal_path(lay, TODAY).read_text(encoding="utf-8")
    assert len(raw.strip().splitlines()) == 3
    for line in raw.strip().splitlines():
        json.loads(line)


def test_a_session_that_changed_nothing_leaves_no_journal_row(lay, repo):
    hooks.on_stop(lay, stop_payload(repo),
                  evidence={"files_changed": 0, "lines_changed": 0},
                  autoclose="nudge", today=TODAY)
    assert hooks.read_journal(lay, TODAY) == []


def test_the_journal_is_the_only_thing_the_stop_hook_writes(lay, repo):
    before = snapshot(lay.home)
    hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                  autoclose="block", today=TODAY)
    after = snapshot(lay.home)
    new = set(after) - set(before)
    assert all("journal" in p for p in new), f"it also wrote {new}"
    assert {k: v for k, v in after.items() if k in before} == before


# ======================================================================
#  tier 2 — the nudge
# ======================================================================

def test_session_start_is_silent_only_where_no_room_owns_the_folder(lay,
                                                                     tmp_path):
    """It used to be silent whenever nothing was unrecorded, which made it a
    chaser rather than a guide. Silence now means one thing: this folder is
    not a project."""
    stray = tmp_path / "nothing-here"
    stray.mkdir()
    assert hooks.on_session_start(lay, start_payload(stray), today=TODAY) == {}


def test_session_start_names_what_went_unrecorded(lay, repo, prof):
    """The line that replaces someone remembering."""
    hooks.on_stop(lay, stop_payload(repo, session="s1"), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    hooks.on_stop(lay, stop_payload(repo, session="s2"), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    out = hooks.on_session_start(lay, start_payload(repo, session="s3"),
                                 today=TODAY)
    text = hooks.injected_text(out, "claude")
    assert "2 session" in text
    assert "checkpoint" in text.lower()


def test_the_nudge_counts_only_sessions_newer_than_the_room(lay, repo, prof):
    """A room written after the work was done is a room that was recorded.

    "After" is the room file's own modification time, set explicitly here: in
    real use the checkpoint is minutes later, and in a test it lands in the
    same tick of a clock that cannot separate them.
    """
    import os
    import time
    from palacelib import rooms
    hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.touch(room, TODAY.isoformat())), encoding="utf-8")
    later = time.time() + 60
    os.utime(lay.room("orchard"), (later, later))
    # the orientation still arrives; what must be gone is the chase
    text = hooks.injected_text(
        hooks.on_session_start(lay, start_payload(repo), today=TODAY), "claude")
    assert "checkpoint" not in text.lower(), "it still asks for a checkpoint"


def test_the_nudge_is_shaped_the_way_each_host_reads_it(lay, repo):
    hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    c = hooks.on_session_start(lay, start_payload(repo, session="x"),
                               today=TODAY, host="claude")
    assert c["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert c["hookSpecificOutput"]["additionalContext"]

    a = hooks.on_session_start(lay, start_payload(repo, session="y",
                                                  host="antigravity"),
                               today=TODAY, host="antigravity")
    assert a["injectSteps"][0]["systemMessage"]["systemMessage"]


def test_session_start_writes_nothing_ever(lay, repo):
    hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    before = snapshot(lay.home)
    hooks.on_session_start(lay, start_payload(repo, session="x"), today=TODAY)
    assert snapshot(lay.home) == before


# ======================================================================
#  the shape each host expects when the close IS asked for
# ======================================================================

def test_claude_is_asked_to_continue_in_the_shape_it_documents(lay, repo):
    out = hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                        autoclose="block", today=TODAY, host="claude")
    assert out["continue"] is True
    assert out["hookSpecificOutput"]["hookEventName"] == "Stop"
    assert "checkpoint" in out["hookSpecificOutput"]["additionalContext"].lower()


def test_antigravity_is_asked_to_continue_in_the_shape_it_documents(lay, repo):
    out = hooks.on_stop(lay, stop_payload(repo, host="antigravity"),
                        evidence=changed(), autoclose="block", today=TODAY,
                        host="antigravity")
    assert out["decision"] == "continue"
    assert "checkpoint" in out["reason"].lower()


def test_the_room_the_work_belongs_to_is_named(lay, repo, prof):
    """Telling an agent to "run checkpoint" without saying on what is how it
    ends up guessing."""
    out = hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                        autoclose="block", today=TODAY)
    assert "orchard" in out["hookSpecificOutput"]["additionalContext"]


# ======================================================================
#  the payload shapes, read from what the hosts actually send
# ======================================================================

def test_each_host_session_id_is_read_from_its_own_field(lay, repo):
    hooks.on_stop(lay, stop_payload(repo, session="c1", host="claude"),
                  evidence=changed(), autoclose="nudge", today=TODAY)
    hooks.on_stop(lay, stop_payload(repo, session="a1", host="antigravity"),
                  evidence=changed(), autoclose="nudge", today=TODAY,
                  host="antigravity")
    assert {r["session"] for r in hooks.read_journal(lay, TODAY)} == {"c1", "a1"}


def test_a_payload_missing_everything_is_survived(lay):
    """Hosts change. A field that is not there must read as "unknown", not as
    a crash in something that runs on every turn."""
    assert hooks.on_stop(lay, {}, evidence=changed(), autoclose="block",
                         today=TODAY) == {}
    assert hooks.on_session_start(lay, {}, today=TODAY) == {}


# ======================================================================
#  the evidence — observed, never claimed
# ======================================================================

def git(d, *args):
    import subprocess
    return subprocess.run(["git", *args], cwd=d, capture_output=True, text=True)


@pytest.fixture
def git_repo(tmp_path):
    d = tmp_path / "gitwork"
    d.mkdir()
    git(d, "init", "-q")
    git(d, "config", "user.email", "t@example.com")
    git(d, "config", "user.name", "T")
    (d / "a.txt").write_text("one\n", encoding="utf-8")
    git(d, "add", "-A")
    git(d, "commit", "-q", "-m", "first")
    return d


def test_a_clean_checkout_is_no_evidence_of_work(git_repo):
    assert hooks.evidence_for(str(git_repo))["files_changed"] == 0


def test_an_edited_file_counts(git_repo):
    (git_repo / "a.txt").write_text("one\ntwo\n", encoding="utf-8")
    ev = hooks.evidence_for(str(git_repo))
    assert ev["files_changed"] == 1
    assert ev["lines_changed"] >= 1


def test_a_brand_new_file_counts_too(git_repo):
    """Untracked files are the normal shape of new work; a diff that only
    looked at tracked files would call a whole new module "no change"."""
    (git_repo / "new.py").write_text("print(1)\n", encoding="utf-8")
    assert hooks.evidence_for(str(git_repo))["files_changed"] == 1


def test_a_folder_that_is_not_a_repo_is_not_an_error(tmp_path):
    assert hooks.evidence_for(str(tmp_path / "nope"))["files_changed"] == 0


def test_gathering_evidence_never_writes_to_the_repo(git_repo):
    before = {p.relative_to(git_repo).as_posix(): p.read_bytes()
              for p in git_repo.rglob("*") if p.is_file() and ".git" not in p.parts}
    hooks.evidence_for(str(git_repo))
    after = {p.relative_to(git_repo).as_posix(): p.read_bytes()
             for p in git_repo.rglob("*") if p.is_file() and ".git" not in p.parts}
    assert after == before


# ======================================================================
#  the entry point the hosts actually call
# ======================================================================

def run_hook(home, event, payload, *extra):
    import io
    import sys as _sys
    from palacelib import cli
    out = io.StringIO()
    stdin, stdout = _sys.stdin, _sys.stdout
    _sys.stdin, _sys.stdout = io.StringIO(json.dumps(payload)), out
    try:
        rc = cli.main(["--palace", str(home), "hook", event, *extra])
    finally:
        _sys.stdin, _sys.stdout = stdin, stdout
    return rc, out.getvalue()


def test_the_hook_entry_point_prints_one_json_object(home, repo):
    rc, out = run_hook(home, "stop", stop_payload(repo))
    assert rc == 0
    json.loads(out or "{}")


def test_the_hook_entry_point_always_exits_zero(home):
    """Whatever happens. A non-zero exit from a Stop hook is how a host
    decides the turn failed."""
    rc, _ = run_hook(home, "stop", {"not": "a real payload"})
    assert rc == 0
    rc, _ = run_hook(home, "session-start", {})
    assert rc == 0


def test_unreadable_input_does_not_take_the_hook_down(home):
    import io
    import sys as _sys
    from palacelib import cli
    out = io.StringIO()
    stdin, stdout = _sys.stdin, _sys.stdout
    _sys.stdin, _sys.stdout = io.StringIO("{ not json"), out
    try:
        rc = cli.main(["--palace", str(home), "hook", "stop"])
    finally:
        _sys.stdin, _sys.stdout = stdin, stdout
    assert rc == 0
    assert out.getvalue().strip() in ("", "{}")


def test_the_hook_reads_the_autoclose_setting_from_the_palace(home, repo, lay):
    """The setting belongs to the palace, not to the host's config — so it
    travels with the content and says the same thing in every agent."""
    import shutil
    from palacelib import profile as pm
    text = (pm.BUILTIN_DIR / "en.toml").read_text(encoding="utf-8")
    (home / "palace" / "profile.toml").write_text(
        text.replace('autoclose = "nudge"', 'autoclose = "off"'), encoding="utf-8")
    rc, out = run_hook(home, "stop", stop_payload(repo))
    assert rc == 0 and out.strip() in ("", "{}")


# ======================================================================
#  one row per session, not per turn
# ======================================================================

def test_a_second_turn_in_one_session_updates_its_row_instead_of_adding_one(
        lay, repo):
    """Found in production on day one: 14 sessions had written 234 rows, and
    the nudge counts rows and calls them "session(s)". The one line designed
    to replace someone remembering was reporting a number that was wrong by
    more than an order of magnitude."""
    for _ in range(5):
        hooks.on_stop(lay, stop_payload(repo), evidence=changed(2),
                      autoclose="nudge", today=TODAY)
    rows = hooks.read_journal(lay, TODAY)
    assert len(rows) == 1, f"five turns wrote {len(rows)} rows"


def test_the_row_accumulates_what_the_session_touched(lay, repo):
    hooks.on_stop(lay, stop_payload(repo), evidence=changed(2),
                  autoclose="nudge", today=TODAY)
    hooks.on_stop(lay, stop_payload(repo), evidence=changed(7),
                  autoclose="nudge", today=TODAY)
    row = hooks.read_journal(lay, TODAY)[0]
    assert row["files_changed"] == 7, "the high-water mark is what was touched"
    assert row["turns"] == 2


def test_two_sessions_in_one_folder_are_two_rows(lay, repo):
    hooks.on_stop(lay, stop_payload(repo, session="a"), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    hooks.on_stop(lay, stop_payload(repo, session="b"), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    assert len(hooks.read_journal(lay, TODAY)) == 2


def test_the_nudge_counts_sessions_because_rows_are_sessions(lay, repo):
    for n in range(3):
        for _ in range(4):           # four turns each
            hooks.on_stop(lay, stop_payload(repo, session=f"s{n}"),
                          evidence=changed(), autoclose="nudge", today=TODAY)
    out = hooks.on_session_start(lay, start_payload(repo, session="new"),
                                 today=TODAY)
    assert "3 session" in hooks.injected_text(out, "claude")


# ======================================================================
#  a folder nobody claims is a signal, not noise
# ======================================================================

def test_an_unclaimed_folder_is_still_recorded(lay, tmp_path):
    """"This folder came back fourteen times" is the birth threshold talking.
    Dropping those rows would throw away the one piece of evidence that says
    a room should exist."""
    stray = tmp_path / "stray"
    stray.mkdir()
    hooks.on_stop(lay, stop_payload(stray, session="s1"), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    assert [r["cwd"] for r in hooks.read_journal(lay, TODAY)] == [str(stray)]


def test_folders_that_keep_coming_back_can_be_counted(lay, tmp_path):
    stray = tmp_path / "stray"
    stray.mkdir()
    for n in range(4):
        hooks.on_stop(lay, stop_payload(stray, session=f"s{n}"),
                      evidence=changed(), autoclose="nudge", today=TODAY)
    recurring = hooks.unclaimed_folders(lay, TODAY)
    assert recurring and recurring[0]["sessions"] == 4
    assert recurring[0]["cwd"] == str(stray)


# ======================================================================
#  a room's repo must be a real place
# ======================================================================

def test_a_relative_repo_path_never_matches_a_folder(lay, prof, tmp_path):
    """`repo: selex-translate` resolves against whatever directory the hook
    happens to run in. It would match almost nothing, and the one time it
    matched it would be the wrong folder — which is worse."""
    from palacelib import rooms
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.set_meta(room, "repo", "orchard")), encoding="utf-8")
    somewhere = tmp_path / "orchard"
    somewhere.mkdir()
    assert hooks.room_for(lay, str(somewhere)) == ""


def test_check_says_so_when_a_room_declares_a_relative_repo(lay, prof):
    from palacelib import audit, rooms
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.set_meta(room, "repo", "orchard")), encoding="utf-8")
    assert any("relative" in p for p in audit.problems(lay))


def test_a_tilde_repo_path_is_not_a_relative_one(lay, prof, sandboxed_home):
    """`~/projects/thing` is anchored at the home directory and means the same
    thing from anywhere. Only a path with no anchor at all is ambiguous."""
    from palacelib import audit, rooms
    target = sandboxed_home / "projects" / "orchard"
    target.mkdir(parents=True)
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.set_meta(room, "repo", "~/projects/orchard")),
        encoding="utf-8")
    assert not any("relative" in p for p in audit.problems(lay))
    assert hooks.room_for(lay, str(target)) == "orchard"


# ======================================================================
#  "already recorded" is a moment, not a day
# ======================================================================

def test_work_done_after_a_checkpoint_on_the_same_day_still_counts(lay, repo,
                                                                   prof):
    """Caught by the acceptance run, not by the suite. The room's date and the
    journal row's date were both "today", and the comparison excluded equal
    dates — so a room checkpointed in the morning never nudged about the
    afternoon. The one thing meant to replace someone remembering was silently
    off for a whole day at a time."""
    from palacelib import rooms
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.touch(room, TODAY.isoformat())), encoding="utf-8")

    hooks.on_stop(lay, stop_payload(repo, session="afternoon"),
                  evidence=changed(), autoclose="nudge", today=TODAY)
    assert hooks.unrecorded(lay, "orchard", TODAY), \
        "same-day work after a checkpoint reads as recorded"


def test_work_done_before_the_checkpoint_does_not_count(lay, repo, prof):
    """The other half: the checkpoint has to actually silence what it
    recorded, or the nudge cries wolf every session.

    The room's modification time is set explicitly rather than by writing and
    hoping. In real use the two are minutes apart; in a test they land in the
    same tick of a clock that cannot tell them apart, and that is a race in
    the test, not behaviour worth having.
    """
    import os
    import time
    from palacelib import rooms
    hooks.on_stop(lay, stop_payload(repo, session="morning"),
                  evidence=changed(), autoclose="nudge", today=TODAY)
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.touch(room, TODAY.isoformat())), encoding="utf-8")
    later = time.time() + 60
    os.utime(lay.room("orchard"), (later, later))
    assert hooks.unrecorded(lay, "orchard", TODAY) == []


def test_a_journal_row_carries_the_moment_not_just_the_day(lay, repo):
    hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    row = hooks.read_journal(lay, TODAY)[0]
    assert "at" in row and "T" in row["at"], row


# ======================================================================
#  a session that opens in a room is told so, without being asked
# ======================================================================

def test_opening_in_a_room_hands_over_its_state_unprompted(lay, repo, prof):
    """The gap the owner found: the hook only spoke when work had gone
    unrecorded, so a clean room that had sat for two months said nothing at
    all. The agent then started blind, and someone had to type "resume X" —
    which is the one thing this was built to make unnecessary."""
    from palacelib import rooms, state
    st = state.upsert(audit.load_state(lay), "orchard", "pump quoted",
                      "chase Dana on the spec sheet")
    lay.state.write_text(state.render(st), encoding="utf-8")

    out = hooks.on_session_start(lay, start_payload(repo), today=TODAY)
    text = hooks.injected_text(out, "claude")
    assert "orchard" in text
    assert "chase Dana on the spec sheet" in text, "the next step is the point"


def test_it_says_how_long_the_room_has_been_sitting(lay, repo, prof):
    """A room that last spoke two months ago is telling you something
    different from one that spoke yesterday, and the agent should act
    differently."""
    text = hooks.injected_text(
        hooks.on_session_start(lay, start_payload(repo), today=TODAY), "claude")
    assert "days" in text


def test_it_points_at_the_full_pack_rather_than_pasting_it(lay, repo):
    """A real room's brief runs to 25,000 characters. Injecting that into
    every session would be a tax on all of them; naming the tool costs a
    line."""
    text = hooks.injected_text(
        hooks.on_session_start(lay, start_payload(repo), today=TODAY), "claude")
    assert "palace_brief" in text or "palace brief" in text
    assert len(text) < 1200, f"{len(text)} characters on every session"


def test_it_names_what_is_waiting_on_someone_else(lay, repo, prof):
    """Resuming a project where the ball is with somebody usually means
    chasing, not working. Knowing that before starting is the difference
    between two minutes and an afternoon."""
    from palacelib import rooms
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    room = rooms.set_section(room, prof.floor_plan.now,
                             "**Spec**: sent `ball:Dana since:2026-10-01`")
    lay.room("orchard").write_text(rooms.render(room), encoding="utf-8")
    text = hooks.injected_text(
        hooks.on_session_start(lay, start_payload(repo), today=TODAY), "claude")
    assert "Dana" in text


def test_the_unrecorded_nudge_still_arrives_alongside_it(lay, repo):
    hooks.on_stop(lay, stop_payload(repo, session="earlier"),
                  evidence=changed(), autoclose="nudge", today=TODAY)
    text = hooks.injected_text(
        hooks.on_session_start(lay, start_payload(repo, session="new"),
                               today=TODAY), "claude")
    assert "orchard" in text
    assert "checkpoint" in text.lower(), "the chase for unrecorded work is gone"


def test_a_folder_with_no_room_is_still_left_alone(lay, tmp_path):
    """Orientation is for a project that exists. Speaking up in every folder
    would be noise, and it would push someone towards a room per errand."""
    stray = tmp_path / "stray"
    stray.mkdir()
    assert hooks.on_session_start(lay, start_payload(stray), today=TODAY) == {}


def test_antigravity_is_oriented_in_its_own_shape(lay, repo):
    out = hooks.on_session_start(lay, start_payload(repo, host="antigravity"),
                                 today=TODAY, host="antigravity")
    assert out["injectSteps"][0]["systemMessage"]["systemMessage"]


def test_the_orientation_puts_one_fact_per_line(lay, repo, prof):
    """Run together, the atrium's next step ran straight into the next
    sentence — "...responder ao Shin Waiting on someone else:". One fact per
    line reads better and parses better."""
    from palacelib import state
    st = state.upsert(audit.load_state(lay), "orchard", "quoted", "chase Dana")
    lay.state.write_text(state.render(st), encoding="utf-8")
    text = hooks.injected_text(
        hooks.on_session_start(lay, start_payload(repo), today=TODAY), "claude")
    assert len(text.splitlines()) >= 3, text
