"""The global decision log — ``palace/decisions.md``.

One decision is one row, written once, with its *why* beside it. Rooms cite
only the ``D-NNN`` id; the text lives here and nowhere else, so a decision can
never say two different things in two files.

Two invariants the tests hold down:

* **ids are never reused.** A room that cites ``D-041`` must mean one thing
  forever, so allocation takes a high-water mark and not just "max row + 1" —
  deleting a row by hand must not hand its number out again.
* **prose cannot corrupt the table.** A ``|`` typed into a decision would split
  the row into new columns, silently shifting every field after it. Pipes are
  escaped on the way in and restored on the way out.

Changing a decision never erases the old one: ``supersede`` links the two and
leaves the original text in place. The snapshot holds the truth; the history
stays readable beside it.

Stdlib only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .anchor import to_lf
from .profile import Profile

_ID = re.compile(r"^D-(\d+)$")
_ESC = "\\|"


@dataclass(frozen=True)
class Decision:
    id: str
    date: str
    project: str
    what: str
    why: str
    source: str
    supersedes: str = ""
    superseded_by: str = ""


def _unescape(cell: str) -> str:
    return cell.replace(_ESC, "|").strip()


def _escape(text: str) -> str:
    """A pipe would open a new column; a newline would end the row."""
    return " ".join(str(text).split()).replace("|", _ESC)


def parse(text: str, profile: Profile) -> list[Decision]:
    text, _ = to_lf(text)
    header = profile.decisions.table.header
    rows: list[Decision] = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|") or line.startswith("|--") or line == header:
            continue
        # split on pipes that are not escaped
        cells = [c for c in re.split(r"(?<!\\)\|", line)[1:-1]]
        if len(cells) < 6 or not _ID.match(cells[0].strip()):
            continue
        extra = [_unescape(c) for c in cells[6:]]
        sup = next((e for e in extra if e.startswith("supersedes:")), "")
        by = next((e for e in extra if e.startswith("superseded_by:")), "")
        plain = [e for e in extra if e and ":" not in e[:15]]
        rows.append(Decision(
            id=cells[0].strip(), date=_unescape(cells[1]), project=_unescape(cells[2]),
            what=_unescape(cells[3]), why=_unescape(cells[4]), source=_unescape(cells[5]),
            supersedes=sup.split(":", 1)[1].strip() if sup else "",
            superseded_by=(by.split(":", 1)[1].strip() if by
                           else (plain[0] if plain else "")),
        ))
    return rows


def row(d: Decision) -> str:
    cells = [d.id, _escape(d.date), _escape(d.project), _escape(d.what),
             _escape(d.why), _escape(d.source)]
    line = "| " + " | ".join(cells) + " |"
    if d.supersedes:
        line += f" supersedes: {d.supersedes} |"
    if d.superseded_by:
        line += f" superseded_by: {d.superseded_by} |"
    return line


def render(rows: list[Decision], profile: Profile) -> str:
    table = profile.decisions.table
    return "\n".join([table.header, table.rule] + [row(d) for d in rows]) + "\n"


def next_id(rows: list[Decision], high_water: str = "") -> str:
    """The next free id. ``high_water`` keeps burned numbers burned."""
    nums = [int(_ID.match(r.id).group(1)) for r in rows if _ID.match(r.id)]
    if high_water and _ID.match(high_water):
        nums.append(int(_ID.match(high_water).group(1)))
    return f"D-{(max(nums) + 1) if nums else 1:03d}"


def add(text: str, profile: Profile, date: str, project: str, what: str,
        why: str, source: str, high_water: str = "", **extra) -> tuple[str, str]:
    """Append one decision. Returns (new text, allocated id)."""
    table = profile.decisions.table
    text, _ = to_lf(text)
    rows = parse(text, profile)
    new = Decision(id=next_id(rows, high_water), date=date, project=project,
                   what=what, why=why, source=source,
                   supersedes=extra.get("supersedes", ""))
    body = text.rstrip("\n")
    if table.header not in body:
        head = body + "\n\n" if body else f"# {profile.decisions.title}\n\n"
        body = head + table.header + "\n" + table.rule
    return body + "\n" + row(new) + "\n", new.id


def supersede(text: str, profile: Profile, old_id: str, date: str, project: str,
              what: str, why: str, source: str,
              high_water: str = "") -> tuple[str, str]:
    """Replace a decision without erasing it: both rows stay, linked."""
    text, _ = to_lf(text)
    rows = parse(text, profile)
    by_id = {r.id: r for r in rows}
    if old_id not in by_id:
        raise KeyError(f"{old_id} is not in the decision log")
    if by_id[old_id].superseded_by:
        raise ValueError(
            f"{old_id} was already superseded by {by_id[old_id].superseded_by}; "
            f"supersede that one instead, so the chain stays single-file")

    new_id = next_id(rows, high_water)
    out = []
    for r in rows:
        out.append(replace(r, superseded_by=new_id) if r.id == old_id else r)
    out.append(Decision(id=new_id, date=date, project=project, what=what,
                        why=why, source=source, supersedes=old_id))
    head = text.split(profile.decisions.table.header)[0].rstrip("\n")
    prefix = head + "\n\n" if head else ""
    return prefix + render(out, profile), new_id


def check(rows: list[Decision]) -> list[str]:
    """Everything wrong with the log, in plain language. Empty = healthy."""
    problems: list[str] = []
    seen: set[str] = set()
    ids = {r.id for r in rows}
    for r in rows:
        if r.id in seen:
            problems.append(f"{r.id} appears more than once — ids are never reused")
        seen.add(r.id)
        if not r.why.strip():
            problems.append(f"{r.id} has no why — a decision without its reason "
                            f"cannot be re-evaluated later")
        if not r.what.strip():
            problems.append(f"{r.id} has no decision text")
        for field, target in (("supersedes", r.supersedes),
                              ("superseded_by", r.superseded_by)):
            if target and target not in ids:
                problems.append(f"{r.id}.{field} points at {target}, which is not "
                                f"in the log")
    return problems
