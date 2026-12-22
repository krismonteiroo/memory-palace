"""OKF — the Open Knowledge Format, as this palace speaks it.

OKF v0.3 is a deliberately small contract: a directory of markdown files, each
with YAML frontmatter carrying one required key, ``type``. Two filenames are
reserved — ``index.md`` for progressive disclosure and ``log.md`` for history —
and they carry no frontmatter at all. Everything else is convention.

The palace adopts it rather than exporting to it. An exporter would mean a
second copy of every room, and a second copy is a thing that drifts; the whole
repo is built against that. So the bundle root is ``palace/`` itself, a room is
an OKF concept of type ``room``, and the keys OKF names are the keys the room
already uses — ``timestamp`` is the room's date, not a mirror of it.

What this buys: any OKF reader can open the palace with no adapter. That
includes tools built for quite different purposes, which is the point of a
vendor-neutral format and the reason it is worth the three frontmatter lines.

Conformance is checked, not assumed: ``palace check --okf`` reports what a
stranger's reader would trip over. Tolerance runs the other way too — the spec
requires consumers to accept missing optional fields, unknown types, unknown
keys and broken links, and so does everything here.

Stdlib only.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import anchor, rooms
from .anchor import Layout

OKF_VERSION = "0.3"

#: reserved by the spec: no frontmatter, generated, never hand-authored
INDEX_FILE = "index.md"
LOG_FILE = "log.md"
RESERVED = (INDEX_FILE, LOG_FILE)

#: the `type:` of the decision log — one file, many decisions, so it is a log
DECISION_LOG_TYPE = "decision-log"


# ---------------------------------------------------------------- rooms

def description_of(room: rooms.Room, plan) -> str:
    """One line saying what this project *is*, taken from the room itself.

    From the door — the section whose whole job is to answer that in two lines.
    Never invented: a room that has not written one gets no description, and
    the index simply does not show one.
    """
    door = room.section(plan.door_or_second)
    first = next((l.strip() for l in door.splitlines() if l.strip()), "")
    return " ".join(first.replace("|", " ").split())[:200]


def migrate_room(room: rooms.Room, plan) -> rooms.Room:
    """Bring one room up to OKF, changing nothing a human wrote.

    Idempotent, and deliberately conservative: it adds the three keys OKF wants
    and renames the date to OKF's spelling. It never touches a section, never
    overwrites a `title` or `description` someone chose, and never invents a
    description for a room with an empty door.
    """
    out = room
    if out.get("updated") and not out.get("timestamp"):
        out = rooms.rename_meta(out, "updated", "timestamp")
    if not out.get("type"):
        out = rooms.set_meta(out, "type", rooms.ROOM_TYPE)
    if not out.get("title"):
        out = rooms.set_meta(out, "title", room.slug)
    if not out.get("description"):
        desc = description_of(room, plan)
        if desc:
            out = rooms.set_meta(out, "description", desc)
    return out


def needs_migration(room: rooms.Room, plan) -> bool:
    return rooms.render(migrate_room(room, plan)) != rooms.render(room)


# ---------------------------------------------------------------- the log

def migrate_decisions(text: str, profile) -> str:
    """Give the decision log the frontmatter OKF requires of it.

    The parser already ignores anything that is not a table row, so the block
    is inert to every reader the palace has — it exists for the ones it does
    not have yet.
    """
    body, newline = anchor.to_lf(text)
    if body.startswith("---\n"):
        return text
    head = (f"---\ntype: {DECISION_LOG_TYPE}\n"
            f"title: {profile.decisions.title}\n"
            f"description: Every decision in this palace, with its reason.\n"
            f"---\n")
    return anchor.from_lf(head + body, newline)


# ---------------------------------------------------------------- the index

def render_index(lay: Layout, room_map: dict, decision_count: int,
                 last_id: str) -> str:
    """``palace/index.md`` — the reserved file a reader opens first.

    No frontmatter, by the spec. Bundle metadata goes in the body, and the
    listing is one line per concept with its own description, so a reader can
    decide what to open without opening anything.

    Generated, never hand-edited: `palace check` compares the file on disk with
    what this function would write, so an index that has gone stale is a
    reported problem rather than a quiet lie about what the bundle holds.
    """
    p = lay.profile
    out = [f"# {p.bundle.title}", "", p.bundle.description, "",
           f"- `okf_version`: {OKF_VERSION}",
           f"- `language`: {p.language}"]
    if p.bundle.license:
        out.append(f"- `license`: {p.bundle.license}")
    out += ["- `generated_by`: palace index — do not edit by hand", ""]

    out += ["## Rooms", ""]
    if not room_map:
        out.append("*(no rooms yet)*")
    for slug in sorted(room_map):
        room = room_map[slug]
        bits = [f"[{room.title}](/rooms/{slug}.md)"]
        meta = " · ".join(x for x in (room.status, room.updated) if x)
        if meta:
            bits.append(meta)
        if room.description:
            bits.append(room.description)
        out.append("- " + " — ".join(bits))
    out += [""]

    out += ["## Decisions", "",
            f"- [{p.decisions.title}](/decisions.md) — {decision_count} "
            f"recorded" + (f", last {last_id}" if last_id else ""), ""]
    return anchor.from_lf("\n".join(out), "\n")


# ---------------------------------------------------------------- conformance

@dataclass(frozen=True)
class Finding:
    path: str
    problem: str

    def __str__(self) -> str:
        return f"{self.path}: {self.problem}"


def conformance(lay: Layout, room_map: dict, decisions_text: str,
                index_text: str, expected_index: str) -> list[Finding]:
    """What a stranger's OKF reader would trip over. Empty = conformant."""
    found: list[Finding] = []
    plan = lay.profile.floor_plan

    for slug in sorted(room_map):
        room = room_map[slug]
        where = f"rooms/{slug}.md"
        if not room.type:
            found.append(Finding(where, "no 'type:' — OKF's one required field; "
                                        "run `palace migrate`"))
        if room.date_key == "updated":
            found.append(Finding(where, "uses 'updated:' where OKF says "
                                        "'timestamp:'; run `palace migrate`"))
        if not room.get("title"):
            found.append(Finding(where, "no 'title:' — recommended, and it is "
                                        "what an index shows"))

    if decisions_text.strip() and not anchor.to_lf(decisions_text)[0].startswith("---\n"):
        found.append(Finding("decisions.md",
                             "no frontmatter — every non-reserved .md in an OKF "
                             "bundle declares a 'type:'; run `palace migrate`"))

    if not index_text.strip():
        found.append(Finding(INDEX_FILE,
                             "missing — the reserved file a reader opens first; "
                             "run `palace index`"))
    elif anchor.to_lf(index_text)[0] != anchor.to_lf(expected_index)[0]:
        found.append(Finding(INDEX_FILE,
                             "stale — it no longer matches the rooms on disk; "
                             "run `palace index`"))
    elif anchor.to_lf(index_text)[0].startswith("---\n"):
        found.append(Finding(INDEX_FILE,
                             "has frontmatter — index.md is reserved and carries "
                             "none"))
    return found
