"""The anchor: how the palace finds its content from anywhere on the machine.

This is the v2 requirement in one module — a session opened in any folder, on
any machine, must find the same palace. Every other command depends on it, so
it is the first thing built and the first thing tested.
"""
import json

import pytest

from palacelib import anchor


def make_palace(root):
    """A minimal but valid palace content root."""
    (root / "palace" / "rooms").mkdir(parents=True)
    (root / "palace" / "decisions.md").write_text("# Decisions\n", encoding="utf-8")
    (root / "STATE.md").write_text("# STATE\n", encoding="utf-8")
    return root


# --- resolution order ---------------------------------------------------

def test_explicit_path_wins_over_everything(tmp_path, monkeypatch):
    chosen = make_palace(tmp_path / "chosen")
    other = make_palace(tmp_path / "other")
    monkeypatch.setenv(anchor.ENV_VAR, str(other))
    assert anchor.resolve(explicit=str(chosen)) == chosen.resolve()


def test_env_var_wins_over_config_and_cwd(tmp_path, monkeypatch):
    env = make_palace(tmp_path / "env")
    cfg = make_palace(tmp_path / "cfg")
    anchor.write_config(cfg, config_path=tmp_path / "palace.json")
    monkeypatch.setenv(anchor.ENV_VAR, str(env))
    assert anchor.resolve(config_path=tmp_path / "palace.json") == env.resolve()


def test_config_file_is_used_when_no_env(tmp_path, monkeypatch):
    cfg = make_palace(tmp_path / "cfg")
    p = tmp_path / "palace.json"
    anchor.write_config(cfg, config_path=p)
    monkeypatch.delenv(anchor.ENV_VAR, raising=False)
    assert anchor.resolve(config_path=p) == cfg.resolve()


def test_walks_up_from_cwd_as_a_last_resort(tmp_path, monkeypatch):
    root = make_palace(tmp_path / "ws")
    deep = root / "a" / "b" / "c"
    deep.mkdir(parents=True)
    monkeypatch.delenv(anchor.ENV_VAR, raising=False)
    monkeypatch.chdir(deep)
    assert anchor.resolve(config_path=tmp_path / "missing.json") == root.resolve()


# --- failure is loud, never silent -------------------------------------

def test_no_palace_anywhere_raises_with_guidance(tmp_path, monkeypatch):
    monkeypatch.delenv(anchor.ENV_VAR, raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(anchor.PalaceNotFound) as e:
        anchor.resolve(config_path=tmp_path / "missing.json")
    # the error has to tell the user how to fix it, not just that it failed
    assert "palace install" in str(e.value)


def test_a_configured_path_that_vanished_is_reported_not_ignored(tmp_path, monkeypatch):
    """Silently falling through to a different palace would split the memory
    in two without anyone noticing — the exact failure the mail engine hit."""
    gone = tmp_path / "gone"
    p = tmp_path / "palace.json"
    p.write_text(json.dumps({"home": str(gone)}), encoding="utf-8")
    monkeypatch.delenv(anchor.ENV_VAR, raising=False)
    monkeypatch.chdir(make_palace(tmp_path / "ws"))
    with pytest.raises(anchor.PalaceNotFound) as e:
        anchor.resolve(config_path=p)
    assert str(gone) in str(e.value)


def test_env_var_pointing_nowhere_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv(anchor.ENV_VAR, str(tmp_path / "nope"))
    with pytest.raises(anchor.PalaceNotFound):
        anchor.resolve(config_path=tmp_path / "missing.json")


def test_a_folder_without_the_palace_dir_is_not_a_palace(tmp_path, monkeypatch):
    (tmp_path / "ws").mkdir()
    monkeypatch.delenv(anchor.ENV_VAR, raising=False)
    monkeypatch.chdir(tmp_path / "ws")
    with pytest.raises(anchor.PalaceNotFound):
        anchor.resolve(config_path=tmp_path / "missing.json")


# --- install writes something the next session can read -----------------

def test_write_config_round_trips(tmp_path):
    root = make_palace(tmp_path / "ws")
    p = tmp_path / "palace.json"
    anchor.write_config(root, config_path=p)
    assert json.loads(p.read_text(encoding="utf-8"))["home"] == str(root.resolve())
    assert anchor.resolve(config_path=p) == root.resolve()


def test_write_config_refuses_a_path_that_is_not_a_palace(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(anchor.PalaceNotFound):
        anchor.write_config(tmp_path / "empty", config_path=tmp_path / "palace.json")


def test_write_config_creates_its_parent_directory(tmp_path):
    root = make_palace(tmp_path / "ws")
    p = tmp_path / "nested" / "deeper" / "palace.json"
    anchor.write_config(root, config_path=p)
    assert p.exists()


# --- derived paths ------------------------------------------------------

def test_layout_paths_hang_off_the_resolved_home(tmp_path):
    root = make_palace(tmp_path / "ws")
    lay = anchor.Layout(root.resolve())
    assert lay.palace_dir == root.resolve() / "palace"
    assert lay.rooms_dir == root.resolve() / "palace" / "rooms"
    assert lay.decisions == root.resolve() / "palace" / "decisions.md"
    assert lay.state == root.resolve() / "STATE.md"
    assert lay.ignored == root.resolve() / "palace" / "ignored.txt"


def test_room_path_slugifies(tmp_path):
    lay = anchor.Layout(make_palace(tmp_path / "ws").resolve())
    assert lay.room("cam-module").name == "cam-module.md"
    assert lay.room("Cam Module").name == "cam-module.md"
    assert lay.room("UCB_DAL-10").name == "ucb_dal-10.md"
