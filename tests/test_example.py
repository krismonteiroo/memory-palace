"""The example palace that ships with the engine.

A tool whose first screen is empty is a tool nobody evaluates. So a small
invented palace travels with the code: three rooms, a handful of decisions, an
atrium that says where things stand. Clone, run one command, see the thing
working.

It has a second job, and the second job is why these tests exist. It is the
only palace in the repository, which makes it the thing the README screenshots,
the thing `palace serve --demo` opens, and the thing a reader learns the format
from. If any of those drifts from the others, the project teaches something it
does not do.

So: it must be conformant, it must pass every check the engine makes of a real
palace, and it must demonstrate the features that are hard to explain in
prose — a declared ball, a superseded decision, a room with tracks.
"""
import pytest

from palacelib import anchor, audit, brief, cli, okf, rooms, sweep, threads

EXAMPLE = anchor.Path(__file__).resolve().parents[1] / "examples" / "demo-palace"


@pytest.fixture
def lay():
    if not anchor.is_palace(EXAMPLE):
        pytest.fail(f"the example palace is missing from {EXAMPLE}")
    return anchor.Layout(EXAMPLE)


# --- it is a real palace, not a sketch ----------------------------------

def test_the_example_passes_the_ordinary_check(lay, capsys):
    assert cli.main(["--palace", str(EXAMPLE), "check"]) == 0


def test_the_example_is_okf_conformant(lay, capsys):
    """It is the first bundle anyone will point an OKF reader at."""
    assert cli.main(["--palace", str(EXAMPLE), "check", "--okf"]) == 0


def test_every_room_round_trips_byte_for_byte(lay):
    for f in sorted(lay.rooms_dir.glob("*.md")):
        raw = f.read_text(encoding="utf-8")
        assert rooms.render(rooms.parse(raw, lay.profile.floor_plan)) == raw


def test_the_example_speaks_the_default_dialect(lay):
    """A reader learning the format from it should be reading the words the
    engine ships with, not one palace's private vocabulary."""
    assert lay.profile.language == "en"


# --- it shows what is hard to explain -----------------------------------

def test_it_has_enough_rooms_to_look_like_a_palace(lay):
    assert len(list(lay.rooms_dir.glob("*.md"))) >= 3


def test_at_least_one_room_declares_a_ball(lay):
    """The declaration is the feature nobody will discover from prose."""
    declared = []
    for slug, room in audit.load_rooms(lay).items():
        for g in threads.parse_now(room.now, lay.profile.ball):
            declared += [t for t in g.threads if t.declared]
    assert declared, "no room shows how to declare an owner"


def test_the_sweep_finds_something_to_report(lay):
    """An example whose sweep is empty teaches that the sweep does nothing."""
    found = sweep.run(lay)
    assert found.stale or found.blocked, "the sweep has nothing to show"


def test_the_decision_log_shows_a_supersede(lay):
    """Changing your mind without erasing the old row is the rule that is
    least obvious and most load-bearing."""
    rows = audit.load_decisions(lay)
    assert any(d.superseded_by for d in rows)
    assert any(d.supersedes for d in rows)


def test_at_least_one_room_declares_tracks(lay):
    titled = []
    for slug, room in audit.load_rooms(lay).items():
        titled += [g.title for g in threads.parse_now(room.now, lay.profile.ball)
                   if g.title]
    assert titled, "no room shows how to group a snapshot"


def test_a_brief_of_the_example_is_a_useful_thing_to_read(lay):
    slug = sorted(audit.load_rooms(lay))[0]
    text = brief.as_text(brief.build(lay, slug), lay)
    assert "## Decisions this room cites" in text
    assert "Incomplete brief" not in text, "the example's own brief is thin"


# --- it is an example, not someone's data -------------------------------

#: Words that must not appear in anything this repository publishes. Set
#: PALACE_FORBIDDEN to a comma-separated list — employers, clients, colleagues,
#: whatever your own palace is full of. It is deliberately *not* hardcoded: a
#: list of the real names you are protecting is more revealing than any single
#: mention of one would be, and it would ship in the public repository forever.
def forbidden_words() -> list[str]:
    import os
    raw = os.environ.get("PALACE_FORBIDDEN", "")
    return [w.strip().lower() for w in raw.split(",") if w.strip()]


def mentions(text: str, word: str) -> bool:
    """Whole words only.

    Substring matching looked fine until a three-letter project name matched
    "written", "committed" and "little" in every file in the repository. A
    guard that cries wolf on its own source is a guard that gets switched off.
    """
    import re
    return re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])",
                     text) is not None


def test_the_example_holds_nothing_you_told_us_to_keep_out(lay):
    """It ships in a public repository. Run with PALACE_FORBIDDEN set — the
    scrub before a release does — and this fails on anything real that crept
    in. With nothing set it passes, which is right: a stranger's clone has no
    names to protect."""
    words = forbidden_words()
    if not words:
        pytest.skip("set PALACE_FORBIDDEN=a,b,c to check for real names")
    blob = " ".join(p.read_text(encoding="utf-8")
                    for p in sorted(EXAMPLE.rglob("*.md"))).lower()
    found = [w for w in words if mentions(blob, w)]
    assert not found, f"the example mentions {found}"


#: authorship is deliberate, and the author's name belongs in both
AUTHORED = {"LICENSE", "pyproject.toml"}


def tracked_files(root):
    """What git would publish. Scanning the working tree instead would flag
    the developer's own palace sitting beside the engine — which is ignored,
    which is the whole point of ignoring it."""
    import subprocess
    out = subprocess.run(["git", "ls-files"], cwd=root,
                         capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        pytest.skip("not a git checkout")
    return [root / n for n in out.stdout.splitlines() if n.strip()]


def test_nothing_git_would_publish_carries_a_real_name(lay):
    """The example is the obvious place for a leak and not the likeliest one.
    A fixture, a docstring or a committed screenshot is where it happens."""
    words = forbidden_words()
    if not words:
        pytest.skip("set PALACE_FORBIDDEN=a,b,c to check for real names")
    root = EXAMPLE.parents[1]
    leaks = []
    for f in tracked_files(root):
        if f.name in AUTHORED or f.suffix.lower() in (
                ".png", ".jpg", ".pdf", ".pptx", ".docx"):
            continue
        try:
            text = f.read_text(encoding="utf-8").lower()
        except (OSError, UnicodeDecodeError):
            continue
        leaks += [f"{f.relative_to(root)}: {w}" for w in words
                  if mentions(text, w)]
    assert not leaks, "real names in files git would publish: " + str(leaks)


def test_reading_the_example_writes_nothing(lay):
    before = {p: p.stat().st_mtime_ns for p in EXAMPLE.rglob("*") if p.is_file()}
    audit.problems(lay)
    sweep.run(lay)
    audit.expected_index(lay)
    after = {p: p.stat().st_mtime_ns for p in EXAMPLE.rglob("*") if p.is_file()}
    assert after == before


# --- a stranger can run it with no setup --------------------------------

def test_demo_resolves_the_example_without_any_config(tmp_path, monkeypatch):
    """The first thing someone does with a clone. If it needs `palace init`
    first, most people never see the tool work at all."""
    monkeypatch.delenv(anchor.ENV_VAR, raising=False)
    monkeypatch.chdir(tmp_path)
    assert cli.main(["--config", str(tmp_path / "none.json"),
                     "--demo", "check"]) == 0


def test_demo_also_works_for_the_commands_worth_showing(tmp_path, monkeypatch,
                                                        capsys):
    monkeypatch.delenv(anchor.ENV_VAR, raising=False)
    monkeypatch.chdir(tmp_path)
    cfg = ["--config", str(tmp_path / "none.json"), "--demo"]
    assert cli.main([*cfg, "sweep"]) == 0
    assert "Dana" in capsys.readouterr().out
    assert cli.main([*cfg, "brief", "orchard"]) == 0
    assert "drip over sprinkler" in capsys.readouterr().out
