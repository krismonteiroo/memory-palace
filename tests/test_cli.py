"""The CLI: the only door into the palace.

Three guarantees carry everything else:

* **--dry-run never writes.** It is parametrized over every mutating command,
  so a command added later without honouring it fails here rather than in your
  files.
* **multi-file commands are all-or-nothing.** `new` touches a room, the atrium
  and the decision log; a half-applied `new` would leave a room nothing points
  at.
* **the CLI writes the palace's words, not its own.** Every command runs here
  against both shipped dialects, because a command that hardcoded a status or a
  heading would write a file its own parser could not read back.
"""
import json

import pytest

from palacelib import anchor, cli, decisions, profile as profile_mod, rooms, state


def build_home(tmp_path, prof, name="hub"):
    """A real palace on disk, in ``prof``'s dialect, with one room in it."""
    h = tmp_path / name
    (h / "palace" / "rooms").mkdir(parents=True)
    (h / "palace" / "profile.toml").write_text(
        (profile_mod.BUILTIN_DIR / f"{prof.language}.toml").read_text(encoding="utf-8"),
        encoding="utf-8")
    t = prof.decisions.table
    (h / "palace" / "decisions.md").write_text(
        f"# {prof.decisions.title}\n\n{t.header}\n{t.rule}\n"
        "| D-001 | 2026-10-19 | orchard | drip over sprinkler | "
        "half the water | field trial |\n",
        encoding="utf-8")
    (h / "STATE.md").write_text(state.render(state.new(prof)), encoding="utf-8")
    (h / "palace" / "rooms" / "orchard.md").write_text(
        rooms.render(rooms.new("orchard", updated="2026-10-20", profile=prof)),
        encoding="utf-8")
    return h


@pytest.fixture
def home(tmp_path, prof):
    return build_home(tmp_path, prof)


@pytest.fixture(params=["en", "pt-BR"])
def any_home(request, tmp_path):
    """The same palace, built in each dialect the engine ships."""
    p = profile_mod.builtin(request.param)
    return build_home(tmp_path, p, name=f"hub-{request.param}"), p


def run(home, *args, **kw):
    return cli.main(["--palace", str(home), *args], **kw)


def snapshot(home):
    return {p.relative_to(home).as_posix(): p.read_bytes()
            for p in home.rglob("*") if p.is_file()}


def read_rooms(home, prof, slug):
    return rooms.parse((home / "palace" / "rooms" / f"{slug}.md")
                       .read_text(encoding="utf-8"), prof.floor_plan)


def read_decisions(home, prof):
    return decisions.parse((home / "palace" / "decisions.md")
                           .read_text(encoding="utf-8"), prof)


# --- the dry-run guarantee ---------------------------------------------

MUTATING = [
    ("new", "new-room"),
    ("archive", "orchard"),
    ("decide", "--project", "orchard", "--what", "x", "--why", "y", "--source", "s"),
    ("state", "--room", "orchard", "--status", "s", "--next", "n"),
    ("now", "fresh text"),
    ("ignore", "--path", "."),
]


@pytest.mark.parametrize("args", MUTATING, ids=[a[0] for a in MUTATING])
def test_dry_run_never_writes(home, args, capsys):
    before = snapshot(home)
    rc = run(home, *args, "--dry-run")
    assert rc == 0
    assert snapshot(home) == before, f"{args[0]} wrote to disk under --dry-run"
    assert capsys.readouterr().out.strip(), "a dry run must say what it would do"


@pytest.mark.parametrize("args", MUTATING, ids=[a[0] for a in MUTATING])
def test_without_dry_run_it_does_write(home, args):
    before = snapshot(home)
    assert run(home, *args) == 0
    assert snapshot(home) != before


# --- new ----------------------------------------------------------------

def test_new_creates_room_state_row_and_a_birth_decision(any_home):
    home, prof = any_home
    assert run(home, "new", "palace") == 0
    assert (home / "palace" / "rooms" / "palace.md").exists()
    assert rooms.check(read_rooms(home, prof, "palace"), prof) == []
    assert "[[palace]]" in (home / "STATE.md").read_text(encoding="utf-8")
    rows = read_decisions(home, prof)
    assert rows[-1].project == "palace"
    assert rows[-1].what == prof.phrases.birth_what.format(slug="palace")


def test_new_writes_the_dialects_own_status_and_next_step(any_home):
    home, prof = any_home
    run(home, "new", "palace")
    assert read_rooms(home, prof, "palace").status == prof.statuses.active
    assert prof.phrases.default_next in (home / "STATE.md").read_text(encoding="utf-8")


def test_new_result_passes_check_in_either_dialect(any_home):
    home, _ = any_home
    assert run(home, "new", "palace") == 0
    assert run(home, "check") == 0


def test_new_refuses_to_overwrite_an_existing_room(home):
    assert run(home, "new", "orchard") != 0


def test_new_is_atomic_when_a_later_write_fails(home, monkeypatch):
    """A room nothing points at is worse than no room at all."""
    import palacelib.cli as c
    real = c._write

    def fail_on_state(path, text):
        if path.name == "STATE.md":
            raise OSError("disk full")
        return real(path, text)

    monkeypatch.setattr(c, "_write", fail_on_state)
    before = snapshot(home)
    assert run(home, "new", "palace") != 0
    assert snapshot(home) == before, "a failed `new` left files behind"


# --- archive ------------------------------------------------------------

def test_archive_flips_status_and_leaves_the_room_on_disk(any_home):
    home, prof = any_home
    run(home, "state", "--room", "orchard", "--status", "a", "--next", "b")
    assert run(home, "archive", "orchard") == 0
    assert read_rooms(home, prof, "orchard").status == prof.statuses.closed
    assert "[[orchard]]" not in (home / "STATE.md").read_text(encoding="utf-8")


def test_archive_accepts_the_dormant_status(any_home):
    home, prof = any_home
    assert run(home, "archive", "orchard", "--status", prof.statuses.dormant) == 0
    assert read_rooms(home, prof, "orchard").status == prof.statuses.dormant


def test_archive_refuses_a_status_this_palace_does_not_speak(home, pt):
    """pt-BR's word for dormant is a perfectly good status — somewhere else."""
    assert run(home, "archive", "orchard", "--status", pt.statuses.dormant) != 0


def test_archive_of_an_unknown_room_fails_loudly(home):
    assert run(home, "archive", "ghost") != 0


# --- where --------------------------------------------------------------

def test_where_finds_the_room_for_a_repo_path(home, tmp_path):
    repo = tmp_path / "repos" / "orchard-ctl"
    repo.mkdir(parents=True)
    run(home, "new", "orchard-ctl", "--repo", str(repo))
    assert cli.main(["--palace", str(home), "where", "--path", str(repo)]) == 0


def test_where_reports_a_folder_with_no_room(home, tmp_path, capsys):
    orphan = tmp_path / "something-new"
    orphan.mkdir()
    cli.main(["--palace", str(home), "where", "--path", str(orphan)])
    assert "no room" in capsys.readouterr().out.lower()


def test_where_stays_quiet_about_an_ignored_folder(home, tmp_path, capsys):
    orphan = tmp_path / "scratch"
    orphan.mkdir()
    (home / "palace" / "ignored.txt").write_text(str(orphan) + "\n", encoding="utf-8")
    cli.main(["--palace", str(home), "where", "--path", str(orphan)])
    assert "ignored" in capsys.readouterr().out.lower()


def test_ignore_adds_a_folder_to_the_list(home, tmp_path):
    orphan = tmp_path / "scratch"
    orphan.mkdir()
    assert run(home, "ignore", "--path", str(orphan)) == 0
    assert str(orphan) in (home / "palace" / "ignored.txt").read_text(encoding="utf-8")


# --- check --------------------------------------------------------------

def test_check_passes_on_a_healthy_palace(any_home):
    home, _ = any_home
    assert run(home, "check") == 0


def test_check_fails_and_names_the_broken_room(home, prof, capsys):
    bad = home / "palace" / "rooms" / "broken.md"
    bad.write_text(f"---\nstatus: invented\n---\n# broken\n\n"
                   f"## {prof.floor_plan.now}\nx\n", encoding="utf-8")
    assert run(home, "check") != 0
    assert "broken" in capsys.readouterr().out


def test_check_fails_loudly_when_the_rooms_speak_another_dialect(tmp_path, pt, capsys):
    """The failure mode the profile introduces: content in one language, a
    profile declaring another. It has to be noisy, never a silent half-read."""
    home = build_home(tmp_path, pt)
    (home / "palace" / "profile.toml").write_text(
        (profile_mod.BUILTIN_DIR / "en.toml").read_text(encoding="utf-8"),
        encoding="utf-8")
    assert run(home, "check") != 0
    assert "missing section" in capsys.readouterr().out


def test_check_flags_a_corridor_pointing_nowhere(home, prof, capsys):
    r = read_rooms(home, prof, "orchard")
    r = rooms.set_section(r, prof.floor_plan.corridors, "- [[no-such-room]]")
    (home / "palace" / "rooms" / "orchard.md").write_text(rooms.render(r),
                                                          encoding="utf-8")
    assert run(home, "check") != 0
    assert "no-such-room" in capsys.readouterr().out


def test_check_flags_a_room_citing_an_unknown_decision(home, prof, capsys):
    r = read_rooms(home, prof, "orchard")
    r = rooms.set_section(r, prof.floor_plan.decisions, "- D-999")
    (home / "palace" / "rooms" / "orchard.md").write_text(rooms.render(r),
                                                          encoding="utf-8")
    assert run(home, "check") != 0
    assert "D-999" in capsys.readouterr().out


def test_check_flags_a_state_row_with_no_room_file(home, capsys):
    run(home, "state", "--room", "nonexistent", "--status", "a", "--next", "b")
    assert run(home, "check") != 0
    assert "nonexistent" in capsys.readouterr().out


# --- the palace with no declared dialect --------------------------------

def test_a_palace_with_no_profile_falls_back_to_the_shipped_default(tmp_path, prof):
    """A fresh clone must be able to open the example without one."""
    home = build_home(tmp_path, prof)
    (home / "palace" / "profile.toml").unlink()
    assert run(home, "check") == 0


# --- recording where the palace is --------------------------------------

def test_init_records_the_home_for_later_sessions(tmp_path):
    """`init` is what chooses a home; every later session resolves it from
    the file it writes."""
    cfg = tmp_path / "palace.json"
    home = tmp_path / "fresh"
    assert cli.main(["init", "--home", str(home), "--config", str(cfg)]) == 0
    assert json.loads(cfg.read_text(encoding="utf-8"))["home"] == str(home.resolve())
    assert anchor.resolve(config_path=cfg) == home.resolve()


def test_commands_fail_with_guidance_when_no_palace_is_configured(
        tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(anchor.ENV_VAR, raising=False)
    monkeypatch.chdir(tmp_path)
    rc = cli.main(["--config", str(tmp_path / "none.json"), "check"])
    assert rc != 0
    assert "palace install" in capsys.readouterr().err


# --- superseding through the CLI ----------------------------------------

def test_decide_supersedes_an_existing_decision(any_home):
    home, prof = any_home
    assert run(home, "decide", "--project", "orchard", "--what", "sprinkler after all",
               "--why", "drip lines clog", "--source", "trial",
               "--supersedes", "D-001") == 0
    rows = {r.id: r for r in read_decisions(home, prof)}
    assert rows["D-001"].superseded_by == "D-002"
    assert rows["D-002"].supersedes == "D-001"
    # the old text is never erased
    assert "drip over sprinkler" in (home / "palace" / "decisions.md").read_text(
        encoding="utf-8")


def test_decide_supersede_is_a_dry_run_too(home):
    before = snapshot(home)
    assert run(home, "decide", "--project", "p", "--what", "w", "--why", "y",
               "--source", "s", "--supersedes", "D-001", "--dry-run") == 0
    assert snapshot(home) == before


def test_decide_supersede_of_an_unknown_id_fails(home):
    assert run(home, "decide", "--project", "p", "--what", "w", "--why", "y",
               "--source", "s", "--supersedes", "D-404") != 0
