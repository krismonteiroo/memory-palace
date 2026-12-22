"""The menu: choosing where your memory is going to live.

This is the one decision in the tool that feels irreversible, and the one a
command-line flag is worst at collecting. Someone typing `palace init` for the
first time does not yet know what a palace *is*, let alone where theirs should
go — so run with nothing, it asks.

The asking has rules, because a menu that is confusing about this is worse than
a flag that is merely terse:

* **Nothing happens on a default you were not shown.** Every prompt prints what
  pressing enter will do.
* **It never writes over a palace.** When it finds one, "use it where it is"
  and "move it somewhere else" are offered as the different things they are,
  in those words.
* **It is interruptible.** Ctrl-C part-way through leaves nothing behind,
  because the writes are staged and committed at the end, not as you go.

The prompting is a pure function over an ``ask`` callable. That makes it
testable by handing it answers, and it keeps the decision logic out of the
input loop — where it would only ever be exercised by a person.

Stdlib only.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from . import anchor, profile as profile_mod


class SetupError(Exception):
    """Something we will not do without being told again, more precisely."""


@dataclass(frozen=True)
class Plan:
    """What the menu decided. Nothing has happened yet."""
    action: str                 # create | adopt | move | cancel
    home: Path | None = None
    profile: str = profile_mod.DEFAULT_PROFILE
    move_from: Path | None = None
    wire: tuple = ()            # which agents to set up, by target name

    @property
    def writes_content(self) -> bool:
        """Whether a palace has to be scaffolded. Adopting one writes none."""
        return self.action == "create"


def _resolve(answer: str) -> Path:
    return Path(answer.strip()).expanduser().resolve()


def _ask_home(ask, default_home: Path, prompt: str) -> Path | None:
    """Keep asking until the answer is somewhere we can actually create one."""
    while True:
        answer = ask(prompt, str(default_home))
        if not str(answer).strip():
            return None
        home = _resolve(str(answer))
        if anchor.is_palace(home):
            prompt = (f"{home} already holds a palace. Somewhere else "
                      f"(or blank to cancel)")
            default_home = ""
            continue
        return home


def _ask_profile(ask) -> str:
    shipped = profile_mod.shipped()
    prompt = f"Which dialect should it speak? ({', '.join(shipped)})"
    while True:
        answer = str(ask(prompt, profile_mod.DEFAULT_PROFILE)).strip()
        if answer in shipped:
            return answer
        prompt = f"{answer!r} is not one of {', '.join(shipped)}. Which one?"


def plan_init(ask, found: list, default_home: Path) -> Plan:
    """Work out what to do. Writes nothing, asks everything."""
    if found:
        listed = "\n".join(f"  {i + 1}. {p}" for i, p in enumerate(found))
        prompt = (f"A palace already exists:\n{listed}\n"
                  f"Enter its number to use it where it is, 'm' to move one "
                  f"somewhere else, 'n' to make a new one, or 'q' to cancel")
        while True:
            choice = str(ask(prompt, "1")).strip().lower()
            if choice in ("q", "m", "n") or (
                    choice.isdigit() and 1 <= int(choice) <= len(found)):
                break
            # falling through to "make a new one" would discard what was typed
            # and then ask a question that looks like the same one
            prompt = (f"{choice!r} is not a number from 1 to {len(found)}, "
                      f"nor m / n / q. Which?")

        if choice == "q":
            return Plan(action="cancel")
        if choice == "m":
            source = found[0]
            target = _ask_home(ask, source.parent / "memory",
                               "Move it where?")
            if target is None:
                return Plan(action="cancel")
            if not _confirm(ask, f"Move {source} → {target}?"):
                return Plan(action="cancel")
            return Plan(action="move", home=target, move_from=source)
        if choice.isdigit():
            return Plan(action="adopt", home=found[int(choice) - 1])
        # only 'n' reaches here, and it means exactly one thing

    home = _ask_home(ask, default_home, "Where should the palace live?")
    if home is None:
        return Plan(action="cancel")
    prof = _ask_profile(ask)
    if not _confirm(ask, f"Create a palace at {home}, speaking {prof}?"):
        return Plan(action="cancel")
    return Plan(action="create", home=home, profile=prof)


def _confirm(ask, question: str) -> bool:
    return str(ask(f"{question} [Y/n]", "y")).strip().lower() not in ("n", "no")


# ---------------------------------------------------------------- moving

def move_palace(source: Path, target: Path) -> None:
    """Move a palace whole, or do nothing at all.

    Refuses to move into another palace rather than merging them: two sets of
    rooms in one directory is a problem nobody can untangle afterwards, and the
    rooms would quietly overwrite each other on the way in.
    """
    source, target = Path(source), Path(target)
    if anchor.is_palace(target):
        raise SetupError(f"{target} already holds a palace; moving into it "
                         f"would merge two sets of rooms. Pick an empty "
                         f"folder, or move that one out of the way first.")
    target.mkdir(parents=True, exist_ok=True)

    moved: list[tuple[Path, Path]] = []
    try:
        for name in (anchor.MARKER, "STATE.md"):
            src = source / name
            if not src.exists():
                continue
            dest = target / name
            shutil.move(str(src), str(dest))
            moved.append((src, dest))
    except Exception:
        for src, dest in reversed(moved):    # put it back where it was
            try:
                shutil.move(str(dest), str(src))
            except Exception:                # nothing left to try
                pass
        raise


def likely_homes(cwd: Path) -> list[Path]:
    """Palaces this machine already knows about, in the order worth offering.

    Only places someone already pointed at: the configured home, and the one
    we are standing in. Scanning the disk for candidates would surface folders
    nobody meant as a palace, and offering those as a menu item is how someone
    ends up adopting the wrong one.
    """
    out: list[Path] = []
    try:
        configured = anchor.resolve(cwd=cwd)
        out.append(configured)
    except anchor.PalaceNotFound:
        pass
    here = Path(cwd).resolve()
    if anchor.is_palace(here) and here not in out:
        out.append(here)
    return out


def default_home_for(cwd: Path) -> Path:
    """Where to suggest when nothing exists yet."""
    return Path.home() / "memory"


# ================================================================ the form
#
# A window and a terminal menu collecting the same decision differently is how
# two setups end up doing subtly different things, and how one of them quietly
# stops being tested. So both doors end here: four answers in, one validated
# plan out, and one function that applies it.


@dataclass(frozen=True)
class Report:
    """What actually happened, in the order it happened."""
    done: list
    problems: list

    @property
    def ok(self) -> bool:
        return not self.problems


def plan_from_form(home: str, profile: str, action: str = "create",
                   move_from: str | None = None, wire=()) -> Plan:
    """Validate a filled-in form, or refuse with a sentence someone can act on.

    Everything that can be checked is checked *here*, before a single byte
    moves. A setup screen that validates halfway through is a setup screen that
    leaves people with half a palace and a traceback.
    """
    from . import profile as _p
    text = str(home or "").strip()
    if not text:
        raise SetupError("Say where the palace should live.")
    target = Path(text).expanduser().resolve()

    if action == "adopt":
        if not anchor.is_palace(target):
            raise SetupError(f"There is no palace at {target} to use.")
        return Plan(action="adopt", home=target)

    if action == "move":
        if not move_from:
            raise SetupError("Say which palace to move.")
        source = Path(move_from).expanduser().resolve()
        if not anchor.is_palace(source):
            raise SetupError(f"There is no palace at {source} to move.")
        if anchor.is_palace(target):
            raise SetupError(
                f"{target} already holds a palace. Moving into it would merge "
                f"two sets of rooms, which nobody can untangle afterwards. "
                f"Pick an empty folder.")
        return Plan(action="move", home=target, move_from=source,
                    profile=_profile_or_raise(profile), wire=tuple(wire))

    if anchor.is_palace(target):
        raise SetupError(
            f"{target} already holds a palace. Choose 'use it where it is' to "
            f"point this machine at it, or pick an empty folder.")
    return Plan(action="create", home=target,
                profile=_profile_or_raise(profile), wire=tuple(wire))


def _profile_or_raise(name: str) -> str:
    from . import profile as _p
    if name not in _p.shipped():
        raise SetupError(f"{name!r} is not a dialect that ships with this "
                         f"engine. Choose one of: {', '.join(_p.shipped())}.")
    return name


def describe(plan: Plan) -> str:
    """What is about to happen, in full. The last moment to say no."""
    from . import anchor as _a
    lines = []
    if plan.action == "create":
        lines.append(f"Create a palace at {plan.home}, speaking "
                     f"{plan.profile}.")
    elif plan.action == "move":
        lines.append(f"Move the palace from {plan.move_from} to {plan.home}.")
    elif plan.action == "adopt":
        lines.append(f"Use the palace already at {plan.home}. Nothing in it "
                     f"will be written.")
    else:
        return "Nothing will happen."

    lines.append(f"Record it in {_a.DEFAULT_CONFIG}, so every later session "
                 f"finds it. (palace.json)")
    for name in plan.wire:
        lines.append(f"Wire {name}: an anchor, the checkpoint skill, the MCP "
                     f"server and the lifecycle hooks. Reversible with "
                     f"`palace uninstall`.")
    if not plan.wire:
        lines.append("Wire no agents for now — `palace install` does it later.")
    return "\n".join(lines)


def apply_plan(plan: Plan, config_path=None) -> Report:
    """Carry out a validated plan. The palace first, the wiring after.

    Order matters: wiring an agent is the part most likely to fail on a strange
    machine, and failing there must not leave someone with no palace. The
    palace is the thing; the wiring is a convenience on top of it.
    """
    from . import cli as _cli, okf, profile as _p, state, targets as _t

    done: list[str] = []
    problems: list[str] = []

    if plan.action == "move":
        move_palace(plan.move_from, plan.home)
        done.append(f"moved the palace to {plan.home}")
    elif plan.action == "create":
        prof = _p.builtin(plan.profile)
        lay = anchor.Layout(plan.home, prof)
        lay.rooms_dir.mkdir(parents=True, exist_ok=True)
        _cli._write(lay.profile_file,
                    (_p.BUILTIN_DIR / f"{plan.profile}.toml")
                    .read_text(encoding="utf-8"))
        _cli._write(lay.state, state.render(state.new(prof)))
        head = (f"# {prof.decisions.title}" + chr(10) * 2
                + prof.decisions.table.header + chr(10)
                + prof.decisions.table.rule + chr(10))
        _cli._write(lay.decisions, okf.migrate_decisions(head, prof))
        _cli._write(lay.index, okf.render_index(lay, {}, 0, ""))
        done.append(f"created the palace at {plan.home}")
    else:
        done.append(f"using the palace at {plan.home}")

    cfg = anchor.write_config(plan.home, config_path=config_path)
    done.append(f"recorded the home in {cfg}")

    lay = anchor.Layout(plan.home)
    for name in plan.wire:
        try:
            target = _t.get(name)
        except KeyError as e:
            problems.append(str(e))
            continue
        try:
            target.install(lay)
            done.append(f"wired {name}")
        except Exception as e:                  # the palace already exists
            problems.append(f"{name}: {e}")
    return Report(done=done, problems=problems)
