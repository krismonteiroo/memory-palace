"""The context pack: everything one project needs, in one answer.

A room is written to be *true*, which makes it terse. It cites ``D-012`` and
stops, because the decision's text lives in exactly one place. Fine for storage,
expensive for re-entry — and impossible for an agent that cannot open files at
all.

So this module does the join once and hands back the result: the atrium's
opening block, this room's row, the room in full, and the full text of every
decision it cites. That is the floor of the portability promise. Rules files
reach two hosts, MCP reaches several more, and this reaches anything that can
run a command or be pasted into.

The one thing it must never do is summarise. A paraphrased decision is a second
copy of it, written by a different author, free to drift from the first — the
exact failure the decision log exists to prevent. It quotes, or it says nothing.

Stdlib only.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import audit
from .anchor import Layout, slugify


@dataclass(frozen=True)
class Brief:
    """What one re-entry needs. ``room`` is None for a whole-palace brief."""
    home: str
    now: str
    rows: tuple = ()
    room_slug: str = ""
    room_text: str = ""
    row: object = None
    decisions: tuple = ()
    missing: tuple[str, ...] = ()      # ids the room cites that are not logged
    unlisted: tuple[str, ...] = ()     # rooms on disk with no row in the atrium


def build(lay: Layout, slug: str = "") -> Brief:
    """Gather the pack. Raises KeyError naming the rooms that do exist."""
    st = audit.load_state(lay)
    room_map = audit.load_rooms(lay)

    if not slug:
        listed = {slugify(r.room) for r in st.rows}
        return Brief(home=str(lay.home), now=st.now, rows=tuple(st.rows),
                     unlisted=tuple(sorted(s for s in room_map
                                           if s not in listed)))

    key = slugify(slug)
    if key not in room_map:
        raise KeyError(key)

    room = room_map[key]
    by_id = {d.id: d for d in audit.load_decisions(lay)}
    cited = room.decision_ids
    return Brief(
        home=str(lay.home),
        now=st.now,
        room_slug=key,
        room_text=lay.room(key).read_text(encoding="utf-8"),
        row=next((r for r in st.rows if slugify(r.room) == key), None),
        decisions=tuple(by_id[c] for c in cited if c in by_id),
        missing=tuple(c for c in cited if c not in by_id),
    )


def known_rooms(lay: Layout) -> list[str]:
    return sorted(audit.load_rooms(lay))


# ---------------------------------------------------------------- output

def as_text(b: Brief, lay: Layout) -> str:
    """Plain prose, because the reader may be a person or a model and the one
    format both read without being told is the one the palace already uses.

    **Content is the palace's words; structure is the engine's.** The headings
    are English in every dialect on purpose: an agent told to read the
    "Decisions" section of a brief must find that heading whether the palace is
    written in Portuguese or Japanese. The one artefact built to travel between
    hosts cannot need a translation table before it can be read. The palace's
    own name still appears, because that is a fact about the palace and not a
    label on the page.
    """
    p = lay.profile
    out = [f"# {p.bundle.title} — brief", ""]

    if b.now:
        out += ["## Now", "", b.now, ""]

    if not b.room_slug:
        out += ["## Rooms", ""]
        for r in b.rows:
            out.append(f"- **{r.room}** — {r.status} — next: {r.next_step}")
        # a room nobody listed is still a room: the atrium can fall behind, and
        # a brief that omitted it would hide a whole project from the session
        for slug in b.unlisted:
            out.append(f"- **{slug}** — *(no row in the atrium)*")
        if not b.rows and not b.unlisted:
            out.append("*(no rooms yet)*")
        out += ["", f"Palace: `{b.home}`",
                "Open one project with `palace brief <room>`.", ""]
        return "\n".join(out)

    # every section appears, every time: a reader that has to branch on whether
    # a heading exists will eventually branch wrong, and "none" is a fact
    out += ["## In the atrium", ""]
    if b.row:
        out += [f"- state: {b.row.status}",
                f"- next step: {b.row.next_step}", ""]
    else:
        out += ["*(no row for this room)*", ""]

    out += [f"## Room `{b.room_slug}`", "", b.room_text.rstrip("\n"), ""]

    out += ["## Decisions this room cites", ""]
    for d in b.decisions:
        out.append(f"- **{d.id}** ({d.date}) — {d.what}")
        out.append(f"  - why: {d.why}")
        out.append(f"  - source: {d.source}")
        if d.superseded_by:
            out.append(f"  - superseded by {d.superseded_by}")
        if d.supersedes:
            out.append(f"  - supersedes {d.supersedes}")
    for mid in b.missing:
        out.append(f"- **{mid}** — cited here, absent from the log")
    if not b.decisions and not b.missing:
        out.append("*(none)*")
    out.append("")

    out += _warnings(b) + [f"Palace: `{b.home}`", ""]
    return "\n".join(out)


def _warnings(b: Brief) -> list[str]:
    """Say when the pack came back thinner than it should have.

    A palace whose declared dialect does not match its files parses to an empty
    atrium. The brief would then hand an agent a confident-looking pack with
    the "where am I" quietly missing — and the agent is about to act on it. A
    brief that is thin has to say it is thin.
    """
    thin = []
    if not b.now:
        thin.append("the atrium's opening block")
    if b.room_slug and b.row is None:
        thin.append("this room's row in the atrium")
    if not thin:
        return []
    return ["> **Incomplete brief.** Could not read " + " or ".join(thin) +
            ". Run `palace check` — a palace whose profile does not match its "
            "files reads as empty rather than as broken.", ""]


def as_dict(b: Brief) -> dict:
    """The same facts as fields, for a caller that is a program."""
    return {
        "home": b.home,
        "atrium": {"now": b.now},
        "rooms": [{"room": r.room, "status": r.status, "next_step": r.next_step}
                  for r in b.rows],
        "unlisted_rooms": list(b.unlisted),
        "room": None if not b.room_slug else {
            "slug": b.room_slug, "text": b.room_text},
        "row": None if b.row is None else {
            "room": b.row.room, "status": b.row.status,
            "next_step": b.row.next_step},
        "decisions": [{"id": d.id, "date": d.date, "project": d.project,
                       "what": d.what, "why": d.why, "source": d.source,
                       "supersedes": d.supersedes,
                       "superseded_by": d.superseded_by}
                      for d in b.decisions],
        "missing_decisions": list(b.missing),
    }
