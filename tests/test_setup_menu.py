"""`palace init` with nobody telling it where to go.

The one irreversible-feeling decision in this tool is where your memory is
going to live, and it is the one decision a flag is worst at collecting. So
run with no arguments it asks — and the asking has to be good, because a menu
that is confusing about this is worse than a flag that is merely terse.

Three rules the tests hold down:

* **It never acts on a default you did not see.** Every prompt shows what it
  will do if you press enter.
* **It never overwrites a palace.** If it finds one, it offers to adopt or move
  it, and those are different answers with different consequences, spelled out.
* **It is rehearsable and interruptible.** Ctrl-C part-way through leaves
  nothing behind; `--dry-run` says what it would do and stops.

The prompting is a pure function over an ``ask`` callable, so the tests drive
it by handing it answers instead of by typing.
"""
import json

import pytest

from palacelib import anchor, cli, setup

from test_cli import build_home, snapshot


def answers(*values):
    """An `ask` that returns these answers in order, then refuses more."""
    queue = list(values)
    asked = []

    def ask(prompt, default=""):
        asked.append((prompt, default))
        if not queue:
            raise AssertionError(f"the menu asked more than expected: {prompt!r}")
        value = queue.pop(0)
        return default if value == "" else value

    ask.asked = asked
    return ask


# --- choosing a home ----------------------------------------------------

def test_it_asks_where_and_uses_the_answer(tmp_path):
    target = tmp_path / "my-memory"
    ask = answers(str(target), "en", "y")
    plan = setup.plan_init(ask, found=[], default_home=tmp_path / "suggested")
    assert plan.home == target


def test_pressing_enter_takes_the_suggestion_it_showed(tmp_path):
    suggested = tmp_path / "suggested"
    ask = answers("", "", "y")
    plan = setup.plan_init(ask, found=[], default_home=suggested)
    assert plan.home == suggested
    first_prompt, first_default = ask.asked[0]
    assert str(suggested) in str(first_default), \
        "the suggestion was used but never shown"


def test_every_prompt_shows_its_default(tmp_path):
    ask = answers("", "", "y")
    setup.plan_init(ask, found=[], default_home=tmp_path / "s")
    for prompt, default in ask.asked:
        assert default != "" or "[y/N]" in prompt or "[Y/n]" in prompt, \
            f"the prompt {prompt!r} offers a default it does not show"


def test_a_relative_answer_becomes_an_absolute_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    plan = setup.plan_init(answers("memory", "en", "y"), found=[],
                           default_home=tmp_path / "s")
    assert plan.home.is_absolute()


def test_a_tilde_is_expanded(sandboxed_home):
    plan = setup.plan_init(answers("~/memory", "en", "y"), found=[],
                           default_home=sandboxed_home / "s")
    assert plan.home == sandboxed_home / "memory"


# --- choosing a dialect -------------------------------------------------

def test_it_offers_the_profiles_that_ship(tmp_path):
    ask = answers(str(tmp_path / "m"), "pt-BR", "y")
    plan = setup.plan_init(ask, found=[], default_home=tmp_path / "s")
    assert plan.profile == "pt-BR"
    assert "pt-BR" in " ".join(p for p, _ in ask.asked)


def test_a_profile_that_does_not_exist_is_asked_again_not_accepted(tmp_path):
    ask = answers(str(tmp_path / "m"), "klingon", "en", "y")
    plan = setup.plan_init(ask, found=[], default_home=tmp_path / "s")
    assert plan.profile == "en"


# --- a palace that already exists ---------------------------------------

def test_it_offers_to_adopt_one_it_found(tmp_path, prof):
    """Someone running this twice, or on a second machine, has a palace
    already. Making them type its path again is how a second palace gets
    created by accident."""
    existing = build_home(tmp_path, prof)
    ask = answers("1")
    plan = setup.plan_init(ask, found=[existing], default_home=tmp_path / "s")
    assert plan.action == "adopt"
    assert plan.home == existing


def test_adopting_scaffolds_nothing(tmp_path, prof):
    existing = build_home(tmp_path, prof)
    plan = setup.plan_init(answers("1"), found=[existing],
                           default_home=tmp_path / "s")
    assert plan.writes_content is False


def test_it_can_be_told_to_move_the_one_it_found(tmp_path, prof):
    existing = build_home(tmp_path, prof)
    target = tmp_path / "elsewhere"
    ask = answers("m", str(target), "y")
    plan = setup.plan_init(ask, found=[existing], default_home=tmp_path / "s")
    assert plan.action == "move"
    assert plan.move_from == existing
    assert plan.home == target


def test_moving_and_adopting_are_spelled_out_as_different_things(tmp_path, prof):
    existing = build_home(tmp_path, prof)
    ask = answers("1")
    setup.plan_init(ask, found=[existing], default_home=tmp_path / "s")
    menu = " ".join(p for p, _ in ask.asked).lower()
    assert "move" in menu and ("use it where it is" in menu or "adopt" in menu)


def test_refusing_everything_cancels_rather_than_guessing(tmp_path, prof):
    existing = build_home(tmp_path, prof)
    plan = setup.plan_init(answers("q"), found=[existing],
                           default_home=tmp_path / "s")
    assert plan.action == "cancel"


def test_it_will_not_create_a_palace_on_top_of_one(tmp_path, prof):
    existing = build_home(tmp_path, prof)
    ask = answers(str(existing), str(tmp_path / "other"), "en", "y")
    plan = setup.plan_init(ask, found=[], default_home=tmp_path / "s")
    assert plan.home == tmp_path / "other", "it accepted an occupied path"


# --- the move is a move, not a copy -------------------------------------

def test_moving_carries_the_content_and_leaves_nothing_behind(tmp_path, prof):
    source = build_home(tmp_path, prof)
    before = snapshot(source)
    target = tmp_path / "elsewhere"
    setup.move_palace(source, target)
    assert snapshot(target) == before
    assert not (source / "palace").exists()
    assert not (source / "STATE.md").exists()


def test_moving_refuses_rather_than_merging_into_a_palace(tmp_path, prof):
    source = build_home(tmp_path, prof)
    target = build_home(tmp_path, prof, name="other")
    with pytest.raises(setup.SetupError, match="already"):
        setup.move_palace(source, target)


def test_moving_into_a_folder_that_merely_exists_is_fine(tmp_path, prof):
    source = build_home(tmp_path, prof)
    target = tmp_path / "existing-folder"
    target.mkdir()
    (target / "README.md").write_text("mine\n", encoding="utf-8")
    setup.move_palace(source, target)
    assert (target / "palace" / "rooms").is_dir()
    assert (target / "README.md").read_text(encoding="utf-8") == "mine\n"


def test_a_move_that_fails_half_way_leaves_the_source_intact(tmp_path, prof,
                                                             monkeypatch):
    source = build_home(tmp_path, prof)
    before = snapshot(source)
    import shutil
    monkeypatch.setattr(shutil, "move",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("busy")))
    with pytest.raises(OSError):
        setup.move_palace(source, tmp_path / "elsewhere")
    assert snapshot(source) == before


# --- through the CLI ----------------------------------------------------

def test_init_with_no_arguments_runs_the_menu(tmp_path, monkeypatch, capsys):
    target = tmp_path / "chosen"
    replies = iter([str(target), "en", "y"])
    monkeypatch.setattr("builtins.input", lambda *a: next(replies))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init", "--config", str(tmp_path / "palace.json")]) == 0
    assert (target / "STATE.md").exists()
    assert json.loads((tmp_path / "palace.json").read_text(encoding="utf-8")
                      )["home"] == str(target.resolve())


def test_the_menu_can_be_cancelled_without_writing_anything(tmp_path,
                                                            monkeypatch, capsys):
    replies = iter([str(tmp_path / "chosen"), "en", "n"])
    monkeypatch.setattr("builtins.input", lambda *a: next(replies))
    monkeypatch.chdir(tmp_path)
    rc = cli.main(["init", "--config", str(tmp_path / "palace.json")])
    assert rc != 0
    assert not (tmp_path / "chosen").exists()
    assert not (tmp_path / "palace.json").exists()


def test_an_interrupted_menu_leaves_nothing_behind(tmp_path, monkeypatch):
    def interrupt(*a):
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", interrupt)
    monkeypatch.chdir(tmp_path)
    rc = cli.main(["init", "--config", str(tmp_path / "palace.json")])
    assert rc != 0
    assert not (tmp_path / "palace.json").exists()


def test_the_flag_still_works_for_anyone_who_prefers_it(tmp_path):
    """A menu is for the first time. Scripts and second machines want the
    flag, and the flag must not start asking questions."""
    assert cli.main(["init", "--home", str(tmp_path / "m"),
                     "--config", str(tmp_path / "palace.json")]) == 0


def test_an_answer_the_menu_does_not_recognise_is_asked_again(tmp_path, prof):
    """Typing a path at the "which one?" prompt is the obvious mistake, and
    falling through to "make a new one" would silently discard the answer and
    then ask a question that looks like the same one."""
    existing = build_home(tmp_path, prof)
    ask = answers("/some/path/i/typed/by/mistake", "1")
    plan = setup.plan_init(ask, found=[existing], default_home=tmp_path / "s")
    assert plan.action == "adopt"
    assert len([p for p, _ in ask.asked if "number" in p]) == 2


def test_making_a_new_one_is_an_explicit_answer(tmp_path, prof):
    existing = build_home(tmp_path, prof)
    plan = setup.plan_init(answers("n", str(tmp_path / "fresh"), "en", "y"),
                           found=[existing], default_home=tmp_path / "s")
    assert plan.action == "create" and plan.home == tmp_path / "fresh"
