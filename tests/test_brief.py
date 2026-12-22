"""`palace brief` — the context pack, for an agent that cannot read files.

This is the floor of the portability promise. Rules files reach Claude Code and
Antigravity; MCP reaches those plus Codex and Cursor; `brief` reaches *anything*
that can run a command or be pasted into, including a web chat with no tools at
all. So its contract is narrow and strict: everything the next session needs to
re-enter one project, and nothing it would have to go and fetch.

The thing it must never do is summarise. A brief that paraphrased a decision
would be a second copy of it, written by a model, drifting from the first — the
exact failure the decision log exists to prevent. It quotes or it stays quiet.
"""
import json

import pytest

from palacelib import cli, rooms

from test_cli import build_home, run


@pytest.fixture
def home(tmp_path, prof):
    h = build_home(tmp_path, prof)
    # a room that cites one decision and leaves the other alone
    lay_plan = prof.floor_plan
    raw = (h / "palace" / "rooms" / "orchard.md").read_text(encoding="utf-8")
    room = rooms.parse(raw, lay_plan)
    room = rooms.set_section(room, lay_plan.now,
                             "Pump quoted at 1,100 — ball with Dana.")
    room = rooms.set_section(room, lay_plan.decisions, "- D-001")
    (h / "palace" / "rooms" / "orchard.md").write_text(rooms.render(room),
                                                       encoding="utf-8")
    run(h, "state", "--room", "orchard", "--status", "quoted",
        "--next", "unblock the second quote")
    run(h, "now", "Two quotes in, one to go.")
    return h


def brief(home, *args, capsys=None):
    rc = run(home, "brief", *args)
    return rc


# --- what a brief carries ------------------------------------------------

def test_a_brief_carries_the_atrium_the_row_the_room_and_the_decisions(
        home, capsys):
    assert brief(home, "orchard") == 0
    out = capsys.readouterr().out
    assert "Two quotes in, one to go." in out            # the atrium's now
    assert "unblock the second quote" in out             # this room's row
    assert "Pump quoted at 1,100" in out                 # the room itself
    assert "drip over sprinkler" in out                  # the cited decision
    assert "half the water" in out                       # ...including its why


def test_a_brief_quotes_the_decision_it_never_paraphrases(home, capsys):
    """The decision log exists so one decision says one thing in one place. A
    brief that reworded it would be a second copy with a different author."""
    brief(home, "orchard")
    out = capsys.readouterr().out
    assert "drip over sprinkler" in out
    assert "half the water" in out


def test_a_brief_does_not_carry_decisions_the_room_does_not_cite(home, capsys):
    run(home, "decide", "--project", "greenhouse", "--what", "unrelated choice",
        "--why", "unrelated reason", "--source", "s")
    capsys.readouterr()
    brief(home, "orchard")
    assert "unrelated choice" not in capsys.readouterr().out


def test_a_brief_names_where_the_palace_is(home, capsys):
    """An agent that *can* read files should be told where to look rather than
    be handed everything forever."""
    brief(home, "orchard")
    assert str(home) in capsys.readouterr().out


# --- the whole-palace brief ---------------------------------------------

def test_with_no_room_the_brief_is_the_atrium(home, capsys):
    assert brief(home) == 0
    out = capsys.readouterr().out
    assert "Two quotes in, one to go." in out
    assert "orchard" in out
    assert "Pump quoted at 1,100" not in out    # one screen, not every room


# --- failure is loud ----------------------------------------------------

def test_an_unknown_room_fails_and_says_which_rooms_exist(home, capsys):
    assert brief(home, "no-such-room") != 0
    err = capsys.readouterr().err
    assert "no-such-room" in err and "orchard" in err


# --- machine-readable ---------------------------------------------------

def test_json_carries_the_same_facts_in_fields(home, capsys):
    assert brief(home, "orchard", "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["room"]["slug"] == "orchard"
    assert "Pump quoted at 1,100" in data["room"]["text"]
    assert data["atrium"]["now"] == "Two quotes in, one to go."
    assert data["row"]["next_step"] == "unblock the second quote"
    assert [d["id"] for d in data["decisions"]] == ["D-001"]
    assert data["decisions"][0]["why"].startswith("half the water")
    assert data["home"] == str(home)


def test_json_for_the_whole_palace_has_no_room(home, capsys):
    brief(home, "--json")
    data = json.loads(capsys.readouterr().out)
    assert data["room"] is None
    assert [r["room"] for r in data["rooms"]] == ["orchard"]


def test_json_is_valid_even_when_the_room_holds_markdown_and_quotes(home, capsys):
    plan = None
    from palacelib import anchor
    lay = anchor.Layout(home)
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       lay.profile.floor_plan)
    room = rooms.set_section(room, lay.profile.floor_plan.now,
                             'A "quoted" line, a \\ backslash and | a pipe.')
    lay.room("orchard").write_text(rooms.render(room), encoding="utf-8")
    brief(home, "orchard", "--json")
    data = json.loads(capsys.readouterr().out)
    assert '"quoted"' in data["room"]["text"]


# --- it writes nothing --------------------------------------------------

def test_brief_is_read_only(home):
    from test_cli import snapshot
    before = snapshot(home)
    run(home, "brief", "orchard")
    run(home, "brief")
    assert snapshot(home) == before


def test_brief_is_not_offered_a_dry_run(home):
    """It changes nothing, so rehearsing it would be noise. This is the other
    half of the invariant: read-only commands stay read-only."""
    from palacelib import cli as c
    sub = [a for a in c.build_parser()._actions if getattr(a, "choices", None)][0]
    opts = {s for a in sub.choices["brief"]._actions for s in a.option_strings}
    assert "--dry-run" not in opts


# --- the console is not always UTF-8 ------------------------------------

class Cp1252Stdout:
    """A Windows console as Python finds it by default.

    Found by running `palace brief` for real against a palace with "≈" in it:
    the whole command died with a codec error. `brief` exists to be piped into
    another tool, so a character the terminal cannot show must not be able to
    stop it.
    """

    encoding = "cp1252"

    def __init__(self):
        self.buf = []

    def __init__(self):
        self.buf = []
        self.encoding = "cp1252"
        self.errors = "strict"

    def write(self, s):
        # a real stream encodes on write and raises right here; the whole point
        # of the fix is that by now the encoding is no longer cp1252
        s.encode(self.encoding, self.errors)
        self.buf.append(s)
        return len(s)

    def flush(self):
        pass

    def reconfigure(self, **kw):
        self.encoding = kw.get("encoding", self.encoding)
        self.errors = kw.get("errors", self.errors)


def test_brief_survives_a_character_the_console_cannot_encode(home, monkeypatch):
    from palacelib import anchor
    lay = anchor.Layout(home)
    room = rooms.parse(lay.room("orchard").read_text(encoding="utf-8"),
                       lay.profile.floor_plan)
    room = rooms.set_section(room, lay.profile.floor_plan.now,
                             "Flow ≈ 2 L/min on an 8″ run, 30 µm filter.")
    lay.room("orchard").write_text(rooms.render(room), encoding="utf-8")

    fake = Cp1252Stdout()
    monkeypatch.setattr("sys.stdout", fake)
    rc = run(home, "brief", "orchard")
    assert rc == 0, "a character the console cannot encode killed the command"
    assert "≈" in "".join(fake.buf)


def test_json_output_survives_it_too(home, monkeypatch):
    fake = Cp1252Stdout()
    monkeypatch.setattr("sys.stdout", fake)
    assert run(home, "brief", "orchard", "--json") == 0


# --- the shape an agent keys off ----------------------------------------

def test_the_headings_are_the_engines_not_the_palaces(tmp_path, pt, capsys):
    """Content is the palace's words; structure is the engine's. An agent
    told to "read the Decisions section of a brief" must find the same
    heading whatever language the palace is written in — otherwise the one
    artefact meant to travel between hosts needs a translation table first."""
    h = build_home(tmp_path, pt)
    run(h, "now", "Duas cotações dentro, falta uma.")
    run(h, "state", "--room", "orchard", "--status", "cotado", "--next", "destravar")
    capsys.readouterr()

    run(h, "brief", "orchard")
    out = capsys.readouterr().out
    for heading in ("## Now", "## In the atrium", "## Room", "## Decisions"):
        assert heading in out, f"{heading!r} missing — a reader cannot key off it"
    assert "Duas cotações dentro" in out          # the content stays its own


def test_the_bundle_title_is_the_palaces_own(tmp_path, pt, capsys):
    h = build_home(tmp_path, pt)
    capsys.readouterr()
    run(h, "brief")
    assert pt.bundle.title in capsys.readouterr().out


# --- a thin brief says it is thin ---------------------------------------

def test_a_brief_that_found_no_atrium_says_so(home, capsys, pt):
    """The silent failure this prevents: a palace whose declared dialect does
    not match its files parses to an empty atrium, and the brief then hands an
    agent a confident-looking pack with the "where am I" missing. It must say
    that it came up empty, because the agent is about to act on it."""
    import shutil
    from palacelib import profile as pm
    shutil.copy(pm.BUILTIN_DIR / "pt-BR.toml", home / "palace" / "profile.toml")
    capsys.readouterr()

    rc = run(home, "brief", "orchard")
    out = capsys.readouterr().out
    assert rc == 0                              # still usable, just honest
    assert "palace check" in out, "a thin brief must point at the diagnosis"
