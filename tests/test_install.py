"""`palace init`, `install`, `uninstall`, `doctor` — setting up a machine.

Four verbs, and the split between them is the point:

* **init** makes a palace that did not exist. It is the only command that
  chooses where your memory lives, and it asks rather than guessing.
* **install** wires the hosts on this machine to a palace that already exists.
* **uninstall** takes that wiring out again, leaving the hosts as they were.
* **doctor** answers "is any of this actually working?" without changing
  anything — which is the question you have when something is not.

The tests below are mostly about the seams: init refusing to overwrite,
install reporting what it skipped, doctor telling the truth when the answer is
"nothing is wired".
"""
import json

import pytest

from palacelib import anchor, cli, targets

from test_cli import build_home, snapshot


def run(*args):
    return cli.main(list(args))


# --- init ---------------------------------------------------------------

def test_init_scaffolds_a_palace_that_passes_its_own_check(tmp_path, capsys):
    home = tmp_path / "my-memory"
    assert run("init", "--home", str(home), "--config",
               str(tmp_path / "palace.json")) == 0
    assert (home / "STATE.md").exists()
    assert (home / "palace" / "rooms").is_dir()
    assert (home / "palace" / "profile.toml").exists()
    assert (home / "palace" / "decisions.md").exists()
    capsys.readouterr()
    assert cli.main(["--palace", str(home), "check"]) == 0


def test_init_records_where_the_palace_is(tmp_path):
    home, cfg = tmp_path / "m", tmp_path / "palace.json"
    run("init", "--home", str(home), "--config", str(cfg))
    assert json.loads(cfg.read_text(encoding="utf-8"))["home"] == str(home.resolve())
    assert anchor.resolve(config_path=cfg) == home.resolve()


def test_init_writes_the_profile_you_asked_for(tmp_path):
    home = tmp_path / "m"
    run("init", "--home", str(home), "--profile", "pt-BR",
        "--config", str(tmp_path / "palace.json"))
    assert anchor.Layout(home).profile.language == "pt-BR"


def test_init_refuses_to_walk_into_a_palace_that_already_exists(tmp_path, prof,
                                                                capsys):
    """The one command that could destroy a palace is the one that creates
    them. It does not overwrite; it stops and says so."""
    home = build_home(tmp_path, prof)
    before = snapshot(home)
    assert run("init", "--home", str(home),
               "--config", str(tmp_path / "palace.json")) != 0
    assert snapshot(home) == before
    assert "already" in capsys.readouterr().err.lower()


def test_init_rehearses(tmp_path):
    home = tmp_path / "m"
    assert run("init", "--home", str(home), "--dry-run",
               "--config", str(tmp_path / "palace.json")) == 0
    assert not home.exists()


def test_init_names_the_profiles_it_ships_when_asked_for_one_it_does_not(
        tmp_path, capsys):
    assert run("init", "--home", str(tmp_path / "m"), "--profile", "klingon",
               "--config", str(tmp_path / "palace.json")) != 0
    assert "en" in capsys.readouterr().err


# --- install ------------------------------------------------------------

def test_install_wires_every_host_it_finds(tmp_path, prof, sandboxed_home, capsys):
    home = build_home(tmp_path, prof)
    for t in targets.all_targets():
        t.host_dir().mkdir(parents=True, exist_ok=True)
    assert run("--palace", str(home), "install") == 0
    for t in targets.all_targets():
        assert t.status(anchor.Layout(home)).installed, f"{t.name} not wired"


def test_install_skips_a_host_that_is_not_on_this_machine(tmp_path, prof,
                                                          sandboxed_home, capsys):
    """Creating `~/.gemini/config` for someone who does not use it would be
    leaving litter on their machine."""
    home = build_home(tmp_path, prof)
    targets.get("claude").host_dir().mkdir(parents=True, exist_ok=True)
    assert run("--palace", str(home), "install") == 0
    out = capsys.readouterr().out
    assert "antigravity" in out and "not found" in out
    assert not targets.get("antigravity").plugin_dir().exists()


def test_install_can_be_told_one_target(tmp_path, prof, sandboxed_home):
    home = build_home(tmp_path, prof)
    for t in targets.all_targets():
        t.host_dir().mkdir(parents=True, exist_ok=True)
    run("--palace", str(home), "install", "--target", "claude")
    assert targets.get("claude").status(anchor.Layout(home)).installed
    assert not targets.get("antigravity").status(anchor.Layout(home)).installed


def test_install_rehearses(tmp_path, prof, sandboxed_home, capsys):
    home = build_home(tmp_path, prof)
    for t in targets.all_targets():
        t.host_dir().mkdir(parents=True, exist_ok=True)
    before = {p for p in sandboxed_home.rglob("*") if p.is_file()}
    assert run("--palace", str(home), "install", "--dry-run") == 0
    assert {p for p in sandboxed_home.rglob("*") if p.is_file()} == before
    assert "would" in capsys.readouterr().out


def test_an_unknown_target_fails_and_names_the_real_ones(tmp_path, prof, capsys):
    home = build_home(tmp_path, prof)
    assert run("--palace", str(home), "install", "--target", "emacs") != 0
    assert "claude" in capsys.readouterr().err


# --- uninstall ----------------------------------------------------------

def test_uninstall_puts_the_hosts_back(tmp_path, prof, sandboxed_home):
    home = build_home(tmp_path, prof)
    for t in targets.all_targets():
        t.host_dir().mkdir(parents=True, exist_ok=True)
    before = {p.relative_to(sandboxed_home).as_posix(): p.read_bytes()
              for p in sandboxed_home.rglob("*") if p.is_file()}
    run("--palace", str(home), "install")
    assert run("--palace", str(home), "uninstall") == 0
    after = {p.relative_to(sandboxed_home).as_posix(): p.read_bytes()
             for p in sandboxed_home.rglob("*") if p.is_file()}
    assert after == before


def test_uninstall_rehearses(tmp_path, prof, sandboxed_home):
    home = build_home(tmp_path, prof)
    for t in targets.all_targets():
        t.host_dir().mkdir(parents=True, exist_ok=True)
    run("--palace", str(home), "install")
    after_install = {p.relative_to(sandboxed_home).as_posix(): p.read_bytes()
                     for p in sandboxed_home.rglob("*") if p.is_file()}
    assert run("--palace", str(home), "uninstall", "--dry-run") == 0
    assert {p.relative_to(sandboxed_home).as_posix(): p.read_bytes()
            for p in sandboxed_home.rglob("*") if p.is_file()} == after_install


# --- doctor -------------------------------------------------------------

def test_doctor_says_where_the_palace_is_and_what_is_wired(tmp_path, prof,
                                                           sandboxed_home, capsys):
    home = build_home(tmp_path, prof)
    for t in targets.all_targets():
        t.host_dir().mkdir(parents=True, exist_ok=True)
    run("--palace", str(home), "install")
    capsys.readouterr()
    assert run("--palace", str(home), "doctor") == 0
    out = capsys.readouterr().out
    assert str(home) in out
    for name in targets.names():
        assert name in out
    assert "palace check" in out or "ok" in out.lower()


def test_doctor_is_honest_when_nothing_is_wired(tmp_path, prof, sandboxed_home,
                                                capsys):
    """The state you are in when you run it is usually "something is wrong",
    so an upbeat answer here would be the worst possible lie."""
    home = build_home(tmp_path, prof)
    run("--palace", str(home), "doctor")
    out = capsys.readouterr().out.lower()
    assert "nothing is wired" in out
    assert "palace brief" in out, "it must say what still works"


def test_doctor_reports_a_broken_palace_without_fixing_it(tmp_path, prof,
                                                          sandboxed_home, capsys):
    home = build_home(tmp_path, prof)
    (home / "palace" / "rooms" / "broken.md").write_text(
        "---\nstatus: invented\n---\n# broken\n", encoding="utf-8")
    before = snapshot(home)
    rc = run("--palace", str(home), "doctor")
    assert rc != 0
    assert snapshot(home) == before
    assert "broken" in capsys.readouterr().out


def test_doctor_writes_nothing_at_all(tmp_path, prof, sandboxed_home):
    home = build_home(tmp_path, prof)
    for t in targets.all_targets():
        t.host_dir().mkdir(parents=True, exist_ok=True)
    run("--palace", str(home), "install")
    host_before = {p.relative_to(sandboxed_home).as_posix(): p.read_bytes()
                   for p in sandboxed_home.rglob("*") if p.is_file()}
    palace_before = snapshot(home)
    run("--palace", str(home), "doctor")
    assert snapshot(home) == palace_before
    assert {p.relative_to(sandboxed_home).as_posix(): p.read_bytes()
            for p in sandboxed_home.rglob("*") if p.is_file()} == host_before
