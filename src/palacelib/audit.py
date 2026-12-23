"""What the palace can say about its own health — as data, not as output.

``palace check`` used to build the problem list and print it in the same
breath. That was fine while the CLI was the only reader; the moment a second
one appears (the web view, tomorrow a report) it either re-implements the same
rules and drifts away from them, or it scrapes stdout. Both are the "two
spellings of the same thing" failure this repo keeps designing against.

So the rules live here, pure, and the CLI only prints what this module finds.
The reading helpers live here too, for the same reason: loading the rooms is
not a CLI concern.

Stdlib only.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from . import anchor, decisions, hooks, okf, rooms, state
from .anchor import Layout


# ---------------------------------------------------------------- reading

def read(path: Path, default: str = "") -> str:
    return path.read_text(encoding="utf-8") if path.exists() else default


def load_rooms(lay: Layout) -> dict[str, rooms.Room]:
    out: dict[str, rooms.Room] = {}
    if lay.rooms_dir.exists():
        for f in sorted(lay.rooms_dir.glob("*.md")):
            out[f.stem] = rooms.parse(f.read_text(encoding="utf-8"),
                                      lay.profile.floor_plan)
    return out


def load_state(lay: Layout) -> state.State:
    blank = state.render(state.new(lay.profile))
    return state.parse(read(lay.state, blank), lay.profile)


def load_decisions(lay: Layout) -> list[decisions.Decision]:
    return decisions.parse(read(lay.decisions), lay.profile)


# ---------------------------------------------------------------- problems

def problems(lay: Layout) -> list[str]:
    """Everything wrong across the whole palace, in plain language.

    One line per problem, prefixed with the file it belongs to. Empty = healthy.
    """
    found: list[str] = []
    room_map = load_rooms(lay)
    dec_rows = load_decisions(lay)
    known_ids = {d.id for d in dec_rows}

    for slug, room in room_map.items():
        for p in rooms.check(room, lay.profile):
            found.append(f"rooms/{slug}.md: {p}")
        for cid in room.decision_ids:
            if cid not in known_ids:
                found.append(f"rooms/{slug}.md: cites {cid}, which is not in "
                             f"decisions.md")
        if room.repo and hooks.is_unanchored(room.repo):
            found.append(f"rooms/{slug}.md: repo {room.repo!r} is a relative "
                         f"path; it resolves against whatever directory a "
                         f"command runs in, so nothing will reliably match it")
        for corridor in room.corridors:
            if anchor.slugify(corridor) not in room_map:
                found.append(f"rooms/{slug}.md: corridor [[{corridor}]] leads "
                             f"nowhere — no such room")

    for p in decisions.check(dec_rows):
        found.append(f"decisions.md: {p}")

    st = load_state(lay)
    for p in state.check(st, lay.profile):
        found.append(f"STATE.md: {p}")
    for r in st.rows:
        if anchor.slugify(r.room) not in room_map:
            found.append(f"STATE.md: row '{r.room}' has no room file")

    return found


# ---------------------------------------------------------------- health

@dataclass(frozen=True)
class Health:
    """The measurements behind the problems: how close to each ceiling, and
    how old each room is. A room under the ceiling is not a *problem*, but
    knowing it sits at 140/150 lines is what stops it becoming one."""
    state_lines: int = 0
    now_lines: int = 0
    room_lines: dict[str, int] = field(default_factory=dict)
    stale_days: dict[str, int] = field(default_factory=dict)   # -1 = no date

    @property
    def oldest(self) -> list[tuple[str, int]]:
        return sorted(self.stale_days.items(), key=lambda kv: -kv[1])


def today() -> dt.date:
    """One place asks the clock, so one place can be frozen in a test."""
    return dt.date.today()


def days_since(iso: str, today: dt.date) -> int:
    """Days between an ISO date and ``today``; -1 when the date is unusable."""
    try:
        return (today - dt.date.fromisoformat(str(iso).strip())).days
    except (ValueError, TypeError):
        return -1


def health(lay: Layout, today: dt.date | None = None) -> Health:
    today = today or dt.date.today()
    st = load_state(lay)
    room_map = load_rooms(lay)
    return Health(
        state_lines=len(state.render(st).splitlines()),
        now_lines=len([l for l in st.now.splitlines() if l.strip()]),
        room_lines={s: len(rooms.render(r).splitlines())
                    for s, r in room_map.items()},
        stale_days={s: days_since(r.updated, today) for s, r in room_map.items()},
    )


# ---------------------------------------------------------------- okf

def expected_index(lay: Layout) -> str:
    """What `palace/index.md` should say about the palace as it is now."""
    rows = load_decisions(lay)
    return okf.render_index(lay, load_rooms(lay), len(rows),
                            rows[-1].id if rows else "")


def okf_problems(lay: Layout) -> list[str]:
    """Conformance, in the same shape as `problems` — one line each."""
    return [str(f) for f in okf.conformance(
        lay, load_rooms(lay), read(lay.decisions), read(lay.index),
        expected_index(lay))]
