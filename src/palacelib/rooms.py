"""The room file: one project's durable memory.

The floor plan is fixed — same sections, same order, every room — so that
reading one room teaches you how to read all of them, and so that a command
can update one part without understanding the rest. *Which* sections those are
is not this module's business: the plan arrives from the palace's profile, and
a room carries the plan it was read with, so nothing downstream has to ask
again.

The hard rule in this module is **round-trip stability**: ``render(parse(t))``
returns ``t`` byte for byte. Everything else depends on it. The palace is meant
to be edited by hand *and* by commands, interleaved; if opening a room rewrote
it even slightly, hand edits would erode a little on every automated touch and
nobody would see it happening. The tests pin this, including for content the
format does not understand.

Stdlib only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .anchor import from_lf, to_lf
from .profile import FloorPlan, Profile

_FM = re.compile(r"\A---\n(.*?)\n---\n", re.S)
_H1 = re.compile(r"^#\s+(.+?)\s*$", re.M)
_H2 = re.compile(r"^##\s+(.+?)[ \t]*$", re.M)
_DEC = re.compile(r"^D-\d{3,}$")
_LINK = re.compile(r"\[\[([^\]]+)\]\]")

#: Frontmatter keys the engine itself reads; everything else is carried along.
#: ``timestamp``, ``type``, ``title``, ``description`` and ``stale_after`` are
#: OKF's own spellings — adopted rather than mirrored, so no fact in a room has
#: two names that can drift apart. ``updated`` is the name the format used
#: before OKF and is still read, so a room that has not been migrated keeps
#: working; ``palace migrate`` renames it.
KNOWN_META = ("type", "title", "description", "timestamp", "updated",
              "status", "repo", "stale_after")

#: What ``type:`` a room declares, per OKF's one required field.
ROOM_TYPE = "room"


@dataclass(frozen=True)
class Section:
    heading: str
    body: str          # kept verbatim, trailing newlines and all


@dataclass(frozen=True)
class Room:
    slug: str
    sections: tuple[Section, ...]
    meta: tuple[tuple[str, str], ...] = ()          # every frontmatter key, in file order
    _preamble: str = ""                             # between the H1 and the first H2
    present: tuple[str, ...] = ()                   # headings the FILE actually had
    plan: FloorPlan | None = None                   # the dialect it was read with
    _newline: str = "\n"                            # the ending the FILE used

    def get(self, key: str, default: str = "") -> str:
        for k, v in self.meta:
            if k == key:
                return v
        return default

    @property
    def updated(self) -> str:
        """The day this room last told the truth.

        Read from OKF's ``timestamp`` where the room has been migrated, and
        from the older ``updated`` where it has not. One of the two, never
        both — ``palace check`` says so if a room carries each with a
        different value, because then nobody knows which one is the fact.
        """
        return self.get("timestamp") or self.get("updated")

    @property
    def date_key(self) -> str:
        """Which spelling of the date this file actually uses."""
        return "timestamp" if self.get("timestamp") else "updated"

    @property
    def status(self) -> str:
        return self.get("status")

    @property
    def repo(self) -> str:
        return self.get("repo")

    @property
    def type(self) -> str:
        return self.get("type")

    @property
    def title(self) -> str:
        return self.get("title") or self.slug

    @property
    def description(self) -> str:
        return self.get("description")

    @property
    def stale_after(self) -> str:
        return self.get("stale_after")

    def section(self, heading: str) -> str:
        for s in self.sections:
            if s.heading == heading:
                return s.body.strip()
        return ""

    @property
    def decision_ids(self) -> list[str]:
        if self.plan is None:
            return []
        return [l.lstrip("- ").strip()
                for l in self.section(self.plan.decisions).splitlines()
                if _DEC.match(l.lstrip("- ").strip())]

    @property
    def corridors(self) -> list[str]:
        if self.plan is None:
            return []
        return _LINK.findall(self.section(self.plan.corridors))

    @property
    def now(self) -> str:
        return self.section(self.plan.now) if self.plan else ""


def parse(text: str, plan: FloorPlan) -> Room:
    """Tolerant: anything not understood is carried along untouched."""
    text, newline = to_lf(text)
    meta: list[tuple[str, str]] = []
    body = text
    m = _FM.match(text)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta.append((k.strip(), v.strip()))
        body = text[m.end():]

    h1 = _H1.search(body)
    slug = h1.group(1).strip() if h1 else ""
    after_h1 = body[h1.end():] if h1 else body

    heads = list(_H2.finditer(after_h1))
    preamble = after_h1[:heads[0].start()] if heads else after_h1
    found: dict[str, str] = {}
    heads_order: list[str] = []
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(after_h1)
        name = h.group(1).strip()
        found[name] = after_h1[h.end():end]
        heads_order.append(name)

    # the floor plan first, in order; then anything else the file carried
    sections = [Section(n, found.get(n, "\n")) for n in plan.sections]
    sections += [Section(n, found[n])
                 for n in heads_order if n not in plan.sections]

    return Room(slug=slug, sections=tuple(sections), meta=tuple(meta),
                _preamble=preamble, present=tuple(heads_order), plan=plan,
                _newline=newline)


def render(room: Room) -> str:
    """Inverse of parse. ``render(parse(t)) == t`` is a tested guarantee.

    Frontmatter keeps the order the file wrote it in, including keys this
    version does not understand. Sorting ours first would silently rewrite the
    header of every room an automated command so much as opens — and a key we
    do not understand today is exactly the key a later version adds.
    """
    lines = ["---"]
    lines += [f"{k}: {v}" for k, v in room.meta if v]
    lines.append("---")
    out = "\n".join(lines) + "\n"
    out += f"# {room.slug}\n" + room._preamble
    for s in room.sections:
        # a heading the file did not carry stays absent, so that merely opening
        # a room never grows it; filling it in via set_section makes it appear
        if s.heading not in room.present:
            continue
        out += f"## {s.heading}" + s.body
    return from_lf(out, room._newline)


def set_section(room: Room, heading: str, body: str) -> Room:
    """Replace one section's body; every other byte is preserved."""
    if heading not in [s.heading for s in room.sections]:
        raise KeyError(f"no section {heading!r} in room {room.slug!r}")
    new = []
    for s in room.sections:
        new.append(Section(s.heading, "\n" + body.strip() + "\n\n")
                   if s.heading == heading else s)
    present = room.present if heading in room.present else room.present + (heading,)
    # the last heading that will actually be rendered keeps a single newline
    rendered = [i for i, s in enumerate(new) if s.heading in present]
    if rendered:
        last = rendered[-1]
        if new[last].body.endswith("\n\n"):
            new[last] = Section(new[last].heading, new[last].body[:-1])
    return replace(room, sections=tuple(new), present=present)


def set_meta(room: Room, key: str, value: str) -> Room:
    """Set one frontmatter key, in place if it is already there.

    A key that exists keeps its position — the header of a room a human
    arranged is not ours to reorder. A new key is appended, which is the only
    position that cannot disturb what was already written.
    """
    meta = list(room.meta)
    for i, (k, _) in enumerate(meta):
        if k == key:
            meta[i] = (key, value)
            break
    else:
        meta.append((key, value))
    return replace(room, meta=tuple(meta))


def rename_meta(room: Room, old: str, new_key: str) -> Room:
    """Rename a frontmatter key, keeping its position and its value."""
    meta = [(new_key if k == old else k, v) for k, v in room.meta]
    return replace(room, meta=tuple(meta))


def touch(room: Room, today: str) -> Room:
    """Record that the room told the truth today, under the key it already
    uses — migrating a room is `palace migrate`'s job, not a side effect of
    editing it."""
    return set_meta(room, room.date_key, today)


def new(slug: str, updated: str, profile: Profile, status: str = "",
        repo: str = "") -> Room:
    status = status or profile.statuses.active
    allowed = profile.statuses.all
    if status not in allowed:
        raise ValueError(f"status must be one of {allowed}, got {status!r}")
    plan = profile.floor_plan
    sections = tuple(Section(h, "\n\n") for h in plan.sections[:-1]) + \
               (Section(plan.sections[-1], "\n"),)
    # a new room is born conformant: OKF's required `type` first, then the
    # facts about it, in the order a reader wants them
    meta = [("type", ROOM_TYPE), ("title", slug), ("timestamp", updated),
            ("status", status)]
    if repo:
        meta.append(("repo", repo))
    return Room(slug=slug, sections=sections, meta=tuple(meta),
                _preamble="\n", present=plan.sections, plan=plan)


def check(room: Room, profile: Profile) -> list[str]:
    """Everything wrong with this room, in plain language. Empty = healthy."""
    problems: list[str] = []
    plan, statuses = profile.floor_plan, profile.statuses.all
    ceiling = profile.limits.room_lines
    for h in plan.sections:
        if h not in room.present:
            problems.append(f"missing section {h!r}")
    if room.status and room.status not in statuses:
        problems.append(f"status {room.status!r} is not one of {statuses}")
    if not room.updated:
        problems.append("no date — a room needs 'timestamp:' (or the older "
                        "'updated:'), or nothing can tell whether it is stale")
    if room.get("timestamp") and room.get("updated") and \
            room.get("timestamp") != room.get("updated"):
        problems.append(
            f"carries both 'timestamp: {room.get('timestamp')}' and "
            f"'updated: {room.get('updated')}' — two names for one fact, and "
            f"nothing says which is true. Drop one.")
    n = len(render(room).splitlines())
    if n > ceiling:
        problems.append(f"{n} lines — over the {ceiling}-line ceiling; "
                        f"move detail to the project's own LOG/DIGEST and point at it")
    for line in room.section(plan.decisions).splitlines():
        cited = line.lstrip("- ").strip()
        if cited and not _DEC.match(cited):
            problems.append(
                f"{plan.decisions!r} holds {cited!r}: rooms carry D-NNN ids only, "
                f"the text belongs in decisions.md")
    return problems


def replace_status(room: Room, status: str, profile: Profile) -> Room:
    """Change a room's status, validated — archiving must not invent one."""
    allowed = profile.statuses.all
    if status not in allowed:
        raise ValueError(f"status must be one of {allowed}, got {status!r}")
    return set_meta(room, "status", status)
