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

from palacelib import anchor, hooks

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

def test_session_start_is_silent_when_there_is_nothing_due(lay, repo):
    out = hooks.on_session_start(lay, start_payload(repo), today=TODAY)
    assert out == {}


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
    """A room updated after the work was done is a room that was recorded."""
    from palacelib import rooms
    hooks.on_stop(lay, stop_payload(repo), evidence=changed(),
                  autoclose="nudge", today=TODAY)
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       prof.floor_plan)
    lay.room("orchard").write_text(
        rooms.render(rooms.touch(room, TODAY.isoformat())), encoding="utf-8")
    # the room now claims today, so today's sessions are accounted for
    assert hooks.on_session_start(lay, start_payload(repo), today=TODAY) == {}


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
