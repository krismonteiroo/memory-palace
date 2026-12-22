"""The atrium — one screen that answers "where am I?".

It answers it without opening anything else, and its only
real enemy is growth: the moment it stops fitting on a screen, nobody reads it,
and the palace is back to costing a full re-read to re-enter. So the ceiling is
checked, not suggested, and the file stays a **pointer board** — one line per
room, the detail living in the room itself.

Like ``rooms``, this module round-trips byte for byte, and for the same reason:
you will edit this file by hand between automated updates, and nothing you
write may quietly disappear.

Stdlib only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .anchor import from_lf, to_lf
from .profile import Profile

_ESC = "\\|"
_ROW = re.compile(r"^\|\s*\[\[([^\]]+)\]\]\s*\|")


@dataclass(frozen=True)
class Row:
    room: str
    status: str
    next_step: str


@dataclass(frozen=True)
class State:
    now: str
    rows: tuple[Row, ...]
    _before: str = ""       # everything above the table, verbatim
    _after: str = ""        # everything below it, verbatim
    _now_span: tuple[int, int] = (-1, -1)   # char span of the opening block
    _has_table: bool = False
    # ^ whether the file HAS a table, independent of whether it has rows. An
    # empty table that is dropped on render loses its position in the document,
    # and the next row lands wherever the file happens to end.
    profile: Profile | None = None
    # ^ the dialect this atrium was read with, so render writes the same header
    # it just matched. Two spellings of one header is how a parser stops
    # recognising the file it wrote a moment ago.
    _newline: str = "\n"        # the line ending the FILE used; render restores it

    @property
    def header(self) -> str:
        return self.profile.atrium.table.header if self.profile else ""

    @property
    def rule(self) -> str:
        return self.profile.atrium.table.rule if self.profile else ""


def _escape(t: str) -> str:
    return " ".join(str(t).split()).replace("|", _ESC)


def _unescape(t: str) -> str:
    return t.replace(_ESC, "|").strip()


def parse(text: str, profile: Profile) -> State:
    text, newline = to_lf(text)
    header = profile.atrium.table.header
    lines = text.splitlines(keepends=True)
    start = end = -1
    for i, l in enumerate(lines):
        if l.strip() == header:
            start = i
        elif start >= 0 and not l.strip().startswith("|"):
            end = i
            break
    if start >= 0 and end < 0:
        end = len(lines)

    rows: list[Row] = []
    if start >= 0:
        for l in lines[start + 2:end]:
            if not _ROW.match(l.strip()):
                continue
            cells = re.split(r"(?<!\\)\|", l.strip())[1:-1]
            if len(cells) >= 3:
                rows.append(Row(
                    room=_unescape(cells[0]).strip("[]"),
                    status=_unescape(cells[1]),
                    next_step=_unescape(cells[2])))

    before = "".join(lines[:start]) if start >= 0 else text
    after = "".join(lines[end:]) if start >= 0 else ""

    m = re.search(r"^##\s+" + re.escape(profile.atrium.now_heading) +
                  r"[ \t]*\n(.*?)(?=^##\s|\Z)", before, re.S | re.M)
    now = m.group(1).strip() if m else ""
    span = (m.start(1), m.end(1)) if m else (-1, -1)
    return State(now=now, rows=tuple(rows), _before=before, _after=after,
                 _now_span=span, _has_table=start >= 0, profile=profile,
                 _newline=newline)


def render(st: State) -> str:
    table = "\n".join(
        [st.header, st.rule] +
        [f"| [[{r.room}]] | {_escape(r.status)} | {_escape(r.next_step)} |"
         for r in st.rows])
    if not st.rows and not st._has_table:
        return from_lf(st._before + st._after, st._newline)
    return from_lf(st._before + table + "\n" + st._after, st._newline)


def set_now(st: State, text: str) -> State:
    """Replace the opening block; every other byte of the preamble survives."""
    if st._now_span == (-1, -1):
        return replace(st, now=text.strip())
    a, b = st._now_span
    old = st._before[a:b]
    # keep exactly the whitespace the old body ended with, or the new text
    # would be glued onto the heading that follows it
    tail = old[len(old.rstrip()):] or "\n\n"
    before = st._before[:a] + text.strip() + tail + st._before[b:]
    return replace(st, now=text.strip(), _before=before)


def upsert(st: State, room: str, status: str, next_step: str) -> State:
    rows = list(st.rows)
    for i, r in enumerate(rows):
        if r.room == room:
            rows[i] = Row(room, status, next_step)
            break
    else:
        rows.append(Row(room, status, next_step))
    return replace(st, rows=tuple(rows))


def remove(st: State, room: str) -> State:
    return replace(st, rows=tuple(r for r in st.rows if r.room != room))


def new(profile: Profile) -> State:
    a = profile.atrium
    before = (f"# {a.title}\n\n## {a.now_heading}\n{a.empty_now}\n\n"
              f"## {a.active_heading}\n\n")
    after = f"\n## {a.archive_heading}\n{a.archive_pointer}\n"
    return parse(before + a.table.header + "\n" + a.table.rule + "\n" + after,
                 profile)


def check(st: State, profile: Profile) -> list[str]:
    """Everything that would make the atrium stop being read. Empty = healthy."""
    problems: list[str] = []
    ceiling, now_ceiling = profile.limits.state_lines, profile.limits.now_lines
    title, now_heading = profile.atrium.title, profile.atrium.now_heading
    n = len(render(st).splitlines())
    if n > ceiling:
        problems.append(
            f"{n} lines — over the {ceiling}-line ceiling. {title}.md is a pointer "
            f"board: move detail into the rooms, or archive rooms that are done")
    now_lines = len([l for l in st.now.splitlines() if l.strip()])
    if now_lines > now_ceiling:
        problems.append(f"{now_heading!r} is {now_lines} lines — over "
                        f"{now_ceiling}; it is the one-paragraph answer to "
                        f"\"where am I\"")
    for r in st.rows:
        if not r.next_step.strip():
            problems.append(f"room '{r.room}' has no next step — a line with no "
                            f"next step belongs in a room, not in the atrium")
        if not r.status.strip():
            problems.append(f"room '{r.room}' has no state")
    seen: set[str] = set()
    for r in st.rows:
        if r.room in seen:
            problems.append(f"room '{r.room}' is listed twice")
        seen.add(r.room)
    return problems
