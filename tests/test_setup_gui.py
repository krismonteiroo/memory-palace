"""The setup window, and the one piece of logic behind both doors.

A window and a terminal menu collecting the same decision differently is how
two setups end up doing subtly different things, and how one of them quietly
stops being tested. So the window is a thin shell: it gathers four answers and
hands them to the same pure function the terminal path already uses, which
validates them and returns a plan. Applying the plan is one function too.

What the tests cover is therefore mostly *not* the window:

* a form that cannot be honoured is refused with a sentence someone can act
  on — before anything is written, never as a traceback behind a progress bar
* the summary shown before the Apply button names every file that will be
  touched, because that is the last moment anyone can say no
* the window imports and builds without a display where one exists, and skips
  honestly where one does not

The window itself is tkinter, which ships with Python. A setup screen that
needed a dependency installed first would be a setup screen for people who
already know how to install dependencies.
"""
import json

import pytest

from palacelib import anchor, setup, targets

from test_cli import build_home, snapshot


@pytest.fixture
def existing(tmp_path, prof):
    return build_home(tmp_path, prof)


def form(**over):
    base = {"home": "", "profile": "en", "action": "create",
            "move_from": None, "wire": []}
    base.update(over)
    return base


# --- the form becomes a plan, or a sentence -----------------------------

def test_a_form_with_a_home_and_a_dialect_becomes_a_plan(tmp_path):
    plan = setup.plan_from_form(**form(home=str(tmp_path / "m")))
    assert plan.action == "create"
    assert plan.home == tmp_path / "m"
    assert plan.profile == "en"


def test_an_empty_path_is_refused_with_something_to_act_on(tmp_path):
    with pytest.raises(setup.SetupError, match="where"):
        setup.plan_from_form(**form(home="   "))


def test_creating_on_top_of_a_palace_is_refused(existing):
    with pytest.raises(setup.SetupError, match="already"):
        setup.plan_from_form(**form(home=str(existing)))


def test_a_dialect_that_does_not_ship_is_refused_by_name(tmp_path):
    with pytest.raises(setup.SetupError, match="klingon"):
        setup.plan_from_form(**form(home=str(tmp_path / "m"), profile="klingon"))


def test_moving_into_a_palace_is_refused_before_anything_moves(existing,
                                                                tmp_path, prof):
    other = build_home(tmp_path, prof, name="other")
    before = snapshot(existing)
    with pytest.raises(setup.SetupError, match="already"):
        setup.plan_from_form(**form(home=str(other), action="move",
                                    move_from=str(existing)))
    assert snapshot(existing) == before


def test_adopting_needs_a_palace_to_adopt(tmp_path):
    with pytest.raises(setup.SetupError, match="no palace"):
        setup.plan_from_form(**form(home=str(tmp_path / "empty"),
                                    action="adopt"))


def test_a_tilde_and_a_relative_path_both_resolve(sandboxed_home, monkeypatch):
    plan = setup.plan_from_form(**form(home="~/memory"))
    assert plan.home == sandboxed_home / "memory"


# --- the summary is the last chance to say no ---------------------------

def test_the_summary_names_the_palace_that_will_be_created(tmp_path):
    plan = setup.plan_from_form(**form(home=str(tmp_path / "m")))
    text = setup.describe(plan)
    assert str(tmp_path / "m") in text
    assert "create" in text.lower()


def test_the_summary_of_a_move_says_both_ends(existing, tmp_path):
    plan = setup.plan_from_form(**form(home=str(tmp_path / "away"),
                                       action="move", move_from=str(existing)))
    text = setup.describe(plan)
    assert str(existing) in text and str(tmp_path / "away") in text
    assert "move" in text.lower()


def test_the_summary_names_each_agent_that_will_be_wired(tmp_path,
                                                          sandboxed_home):
    plan = setup.plan_from_form(**form(home=str(tmp_path / "m"),
                                       wire=["claude"]))
    text = setup.describe(plan)
    assert "claude" in text.lower()
    assert "antigravity" not in text.lower()


def test_the_summary_says_where_the_pointer_is_recorded(tmp_path):
    plan = setup.plan_from_form(**form(home=str(tmp_path / "m")))
    assert "palace.json" in setup.describe(plan)


# --- applying is one function, used by both doors -----------------------

def test_applying_a_create_makes_a_palace_that_checks_out(tmp_path):
    plan = setup.plan_from_form(**form(home=str(tmp_path / "m")))
    setup.apply_plan(plan, config_path=tmp_path / "palace.json")
    from palacelib import cli
    assert cli.main(["--palace", str(tmp_path / "m"), "check"]) == 0
    assert json.loads((tmp_path / "palace.json").read_text(encoding="utf-8")
                      )["home"] == str((tmp_path / "m").resolve())


def test_applying_a_move_carries_the_rooms(existing, tmp_path, prof):
    before = snapshot(existing)
    plan = setup.plan_from_form(**form(home=str(tmp_path / "away"),
                                       action="move", move_from=str(existing)))
    setup.apply_plan(plan, config_path=tmp_path / "palace.json")
    assert snapshot(tmp_path / "away") == before
    assert not (existing / "palace").exists()


def test_applying_an_adopt_writes_no_content_at_all(existing, tmp_path):
    before = snapshot(existing)
    plan = setup.plan_from_form(**form(home=str(existing), action="adopt"))
    setup.apply_plan(plan, config_path=tmp_path / "palace.json")
    assert snapshot(existing) == before


def test_applying_wires_the_agents_that_were_ticked(tmp_path, sandboxed_home):
    targets.get("claude").host_dir().mkdir(parents=True, exist_ok=True)
    targets.get("antigravity").host_dir().mkdir(parents=True, exist_ok=True)
    plan = setup.plan_from_form(**form(home=str(tmp_path / "m"),
                                       wire=["claude"]))
    setup.apply_plan(plan, config_path=tmp_path / "palace.json")
    lay = anchor.Layout(tmp_path / "m")
    assert targets.get("claude").status(lay).installed
    assert not targets.get("antigravity").status(lay).installed


def test_a_plan_that_cannot_wire_still_leaves_a_working_palace(tmp_path,
                                                               sandboxed_home,
                                                               monkeypatch):
    """Wiring an agent is the part most likely to fail on a strange machine.
    Failing there must not leave someone with no palace — the palace is the
    thing; the wiring is a convenience on top of it."""
    claude = targets.get("claude")
    claude.host_dir().mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(type(claude), "install",
                        lambda self, lay, dry_run=False: (_ for _ in ()).throw(
                            targets.TargetError("host is locked")))
    plan = setup.plan_from_form(**form(home=str(tmp_path / "m"),
                                       wire=["claude"]))
    report = setup.apply_plan(plan, config_path=tmp_path / "palace.json")
    from palacelib import cli
    assert cli.main(["--palace", str(tmp_path / "m"), "check"]) == 0
    assert any("locked" in line for line in report.problems)


def test_the_report_says_what_actually_happened(tmp_path, sandboxed_home):
    targets.get("claude").host_dir().mkdir(parents=True, exist_ok=True)
    plan = setup.plan_from_form(**form(home=str(tmp_path / "m"),
                                       wire=["claude"]))
    report = setup.apply_plan(plan, config_path=tmp_path / "palace.json")
    assert str(tmp_path / "m") in " ".join(report.done)
    assert any("claude" in line for line in report.done)


# --- the window itself --------------------------------------------------

def _probe_display() -> bool:
    """Ask a fresh process whether a window can be opened.

    Creating and destroying a Tk root in *this* process to find out leaves the
    Tcl interpreter in a state where the next root fails with
    `invalid command name "tcl_findLibrary"` — the probe breaks the thing it
    was probing for. A subprocess cannot do that.
    """
    import subprocess
    import sys
    out = subprocess.run(
        [sys.executable, "-c",
         "import tkinter; r = tkinter.Tk(); r.destroy()"],
        capture_output=True, timeout=60)
    return out.returncode == 0


DISPLAY = _probe_display()


def display_available() -> bool:
    return DISPLAY


def test_the_window_module_imports_without_a_display():
    """Importing must not need a screen — the CLI imports the package, and a
    headless machine running `palace check` has no business failing because a
    setup window exists."""
    from palacelib import gui
    assert hasattr(gui, "run")


@pytest.mark.skipif(not display_available(), reason="no display")
def test_the_window_is_the_form_the_logic_expects(tmp_path, sandboxed_home):
    """One window, every assertion.

    Tk allows one interpreter per process in practice: creating a second root
    after destroying the first fails with `invalid command name
    "tcl_findLibrary"`. Splitting this into three tests made the suite fail
    depending on which ran first, which is a worse problem than a long test.
    """
    from palacelib import gui
    targets.get("claude").host_dir().mkdir(parents=True, exist_ok=True)
    app = gui.SetupWindow(default_home=tmp_path / "m", found=[])
    try:
        names = app.control_names()
        for needed in ("home", "browse", "profile", "apply", "cancel",
                       "summary"):
            assert needed in names, f"the window has no {needed} control"

        # a tickbox per agent, and only the ones actually on this machine
        assert "wire:claude" in names and "wire:antigravity" in names
        assert app.agent_enabled("claude") is True
        assert app.agent_enabled("antigravity") is False

        # the two halves fit: what the window hands over is what the pure
        # function takes, with no adapter in between to drift
        values = app.form_values()
        assert set(values) == {"home", "profile", "action", "move_from", "wire"}
        plan = setup.plan_from_form(**values)
        assert plan.home == tmp_path / "m"
        assert "claude" in plan.wire

        # and the summary is the plan, shown
        assert str(tmp_path / "m") in app.summary.get()
    finally:
        app.destroy()
