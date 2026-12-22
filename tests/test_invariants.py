"""The rules a future change is most likely to break in silence.

Every other test module checks what one unit does. This one checks the things
that are true of the whole engine and that nothing in particular owns — so when
they break, no single test is the obvious place it should have failed.

They are written by discovery, not by list: the dry-run test asks the parser
which commands exist rather than being told, so a command added next year is
covered the day it is added, by someone who never read this file.
"""
import ast
import os
import pathlib
import sys

import pytest

from palacelib import anchor, cli, profile as pm, rooms, state

from test_cli import build_home, snapshot

SRC = pathlib.Path(anchor.__file__).resolve().parent

#: The real home, read at import time — before the autouse sandbox fixture has
#: had a chance to replace it. Comparing against `expanduser` at call time
#: would compare the sandbox with itself and pass for the wrong reason.
REAL_HOME = pathlib.Path(os.path.expanduser("~")).resolve()

#: Commands that do not touch the palace. Everything else must honour
#: --dry-run; adding a name here is a deliberate claim, not a shortcut.
READ_ONLY = {"where", "check", "brief", "serve", "doctor", "hook", "sweep", "inbox", "setup"}


def subcommands() -> dict:
    """Every subcommand the CLI declares, discovered from the parser itself."""
    parser = cli.build_parser()
    actions = [a for a in parser._actions if hasattr(a, "choices") and a.choices]
    return dict(actions[0].choices) if actions else {}


# --- every mutating command can be rehearsed ---------------------------

def test_every_command_is_covered_by_this_module():
    """A guard on the guard: if someone adds a command, they must classify it
    as read-only or let the dry-run invariant apply to it."""
    assert set(subcommands()), "the parser declares no subcommands"


@pytest.mark.parametrize("name", sorted(subcommands()))
def test_a_mutating_command_offers_a_dry_run(name):
    """Not "the commands we remembered" — every command the parser has."""
    if name in READ_ONLY:
        pytest.skip(f"{name} is declared read-only")
    flags = {s for a in subcommands()[name]._actions for s in a.option_strings}
    assert "--dry-run" in flags, (
        f"`palace {name}` can change things and offers no way to rehearse it")


# --- no command reaches outside the palace ------------------------------

def tree(root: pathlib.Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("args", [
    ("new", "greenhouse"),
    ("archive", "orchard"),
    ("decide", "--project", "orchard", "--what", "w", "--why", "y", "--source", "s"),
    ("state", "--room", "orchard", "--status", "s", "--next", "n"),
    ("now", "text"),
    ("ignore", "--path", "."),
    ("index",),
    ("migrate",),
], ids=lambda a: a[0])
def test_a_command_writes_only_inside_the_palace_it_was_given(tmp_path, prof, args):
    """The failure this prevents: a path joined from the wrong root, writing a
    whole parallel palace somewhere nobody looks. It happened once, in the mail
    engine, and nobody noticed for hours."""
    home = build_home(tmp_path, prof)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "untouched.txt").write_text("x", encoding="utf-8")
    before = tree(outside)

    cli.main(["--palace", str(home), *args])
    assert tree(outside) == before, f"`palace {args[0]}` wrote outside the palace"


# --- a failed command leaves nothing behind -----------------------------

@pytest.mark.parametrize("victim", ["STATE.md", "decisions.md"])
def test_a_staged_write_that_fails_restores_every_file(tmp_path, prof, monkeypatch,
                                                       victim):
    import palacelib.cli as c
    real = c._write

    def fail_on(path, text):
        if path.name == victim:
            raise OSError("disk full")
        return real(path, text)

    home = build_home(tmp_path, prof)
    monkeypatch.setattr(c, "_write", fail_on)
    before = snapshot(home)
    assert cli.main(["--palace", str(home), "new", "greenhouse"]) != 0
    assert snapshot(home) == before


# --- one spelling of every path -----------------------------------------

#: the names that belong to the Layout and to nothing else
PALACE_PATHS = {"palace", "rooms", "decisions.md", "STATE.md", "index.md",
                "ignored.txt", "profile.toml"}

#: `anchor` owns the paths; `profile` names its own file; the CLI's help text
#: may mention a filename, and the web view's prose may too — but neither may
#: *join* one, which is what this test actually looks for.
OWNS_PATHS = {"anchor.py"}


def path_joins(tree_: ast.AST) -> list[str]:
    """Every ``something / "<a palace name>"`` in a module."""
    found = []
    for node in ast.walk(tree_):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            right = node.right
            if isinstance(right, ast.Constant) and isinstance(right.value, str):
                if right.value in PALACE_PATHS:
                    found.append(f"line {node.lineno}: / {right.value!r}")
    return found


@pytest.mark.parametrize("module", sorted(p.name for p in SRC.glob("*.py")))
def test_only_the_layout_joins_palace_paths(module):
    """Two spellings of one directory is how a system quietly grows a second
    copy of itself. The Layout is the only place allowed to know them."""
    if module in OWNS_PATHS:
        pytest.skip(f"{module} is where the paths live")
    joins = path_joins(ast.parse((SRC / module).read_text(encoding="utf-8")))
    assert not joins, (f"{module} joins a palace path by hand: {joins}. "
                       f"Add it to anchor.Layout and use that instead.")


# --- the engine runs on a bare machine ----------------------------------

ENGINE_MODULES = sorted(p.stem for p in SRC.glob("*.py")
                        if p.stem not in {"__init__", "__main__"})


def imported_roots(tree_: ast.AST) -> set[str]:
    """The top-level package name of every import in a module, including the
    ones written inside a function — a deferred import is still a dependency."""
    roots = set()
    for node in ast.walk(tree_):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


@pytest.mark.parametrize("name", ENGINE_MODULES)
def test_every_module_imports_only_the_standard_library(name):
    """"Stdlib only" is a promise made in every module docstring. It is also
    why the palace can be opened on a machine where nothing is installed yet —
    before `pip` has run, which is exactly when you want to find your notes.

    Read statically, not by importing: a module that only reaches for a
    package inside one function would pass an import-time check and fail on
    the day that function is called.
    """
    tree_ = ast.parse((SRC / f"{name}.py").read_text(encoding="utf-8"))
    outside = sorted(r for r in imported_roots(tree_)
                     if r not in sys.stdlib_module_names)
    assert not outside, (f"palacelib.{name} imports {outside}, which is not in "
                         f"the standard library")


# --- the shipped profiles are not a special case ------------------------

@pytest.mark.parametrize("name", pm.shipped())
def test_a_palace_in_any_shipped_dialect_passes_its_own_check(tmp_path, name):
    """Whatever the engine ships, it must be able to live with."""
    prof = pm.builtin(name)
    home = build_home(tmp_path, prof, name=f"hub-{name}")
    assert cli.main(["--palace", str(home), "check"]) == 0
    assert cli.main(["--palace", str(home), "migrate"]) == 0
    assert cli.main(["--palace", str(home), "check", "--okf"]) == 0


# --- the suite never touches the real machine ---------------------------

def test_the_home_directory_tests_see_is_not_the_real_one(tmp_path):
    """Found by writing a test for `install --dry-run`: another test called
    `install` with no --skills-to, and the default destination is
    `~/.claude/skills`. It had been copying into the real one on every run.

    A suite that writes outside its sandbox can change the machine it is
    meant to be describing. The guard lives in conftest; this asserts it is
    actually on, because a guard nobody checks is a guard that gets removed.
    """
    assert pathlib.Path.home().resolve() != REAL_HOME,         "Path.home() is not sandboxed during tests"


def test_install_with_no_destination_lands_in_the_sandbox(tmp_path, prof):
    """The specific case that was escaping: every default path `install`
    computes has to resolve inside the sandbox."""
    from palacelib import targets
    home = build_home(tmp_path, prof)
    targets.get("claude").host_dir().mkdir(parents=True, exist_ok=True)
    cli.main(["--palace", str(home), "install", "--target", "claude"])
    landed = pathlib.Path.home() / ".claude" / "skills"
    assert landed.exists(), "install wrote its skills somewhere unexpected"
    # on Windows the sandbox itself sits under the user profile, so "outside
    # the home" is not the test — "not the real ~/.claude" is
    assert landed.resolve() != (REAL_HOME / ".claude" / "skills").resolve()
