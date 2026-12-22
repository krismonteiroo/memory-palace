"""What has stopped moving — the one report nobody can cheaply produce by hand.

A memory system that only answers "what did I decide?" is a filing cabinet. The
question its owner actually has on a Monday is the other one: *what is sitting
with someone else, and for how long?* Four threads that have not moved in three
weeks, with the names attached, is a morning's work rescued — and it is not
something you get by reading twelve rooms, because the thing you are looking
for is an **absence**.

Three lists come back, and keeping them apart is the point:

* **stale** — with someone else, past the threshold. The chase list.
* **mine** — waiting on the palace's owner. A different day's work entirely;
  merging the two makes both useless.
* **ownerless** — nobody was named. Not a defect, but usually a forgotten
  next move, and worth seeing.

Nothing here guesses. A thread that declares no owner is reported as declaring
no owner, never assigned to the last name that happened to appear nearby. The
sweep is only worth trusting if it is silent where the rooms are.

Stdlib only.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from . import audit, threads as threads_mod
from .anchor import Layout


@dataclass(frozen=True)
class Waiting:
    room: str
    title: str
    ball: str
    days: int                  # -1 when nothing datable was found
    blocked: bool = False
    since: str = ""
    declared: bool = False

    @property
    def age(self) -> str:
        return f"{self.days} days" if self.days >= 0 else "no date"


@dataclass(frozen=True)
class StaleRoom:
    slug: str
    days: int
    updated: str


@dataclass(frozen=True)
class Sweep:
    stale: list = field(default_factory=list)
    mine: list = field(default_factory=list)
    ownerless: list = field(default_factory=list)
    blocked: list = field(default_factory=list)
    stale_rooms: list = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.stale or self.blocked or self.stale_rooms)


def _age_of(t, today: dt.date) -> int:
    """How long this thread has been sitting, in days.

    A declared ``since`` is taken as written. Otherwise the most recent date in
    the prose, which is what the room gave us. Neither present means we do not
    know, and -1 says so rather than defaulting to zero — a thread reported as
    "0 days old" because nobody dated it is a thread that quietly never
    appears on the chase list.
    """
    stamp = t.since or t.last_move
    if not stamp:
        return -1
    try:
        if len(stamp) == 10:                      # 2026-11-30
            when = dt.date.fromisoformat(stamp)
        else:                                     # 30/11
            day, month = (int(p) for p in stamp.split("/")[:2])
            when = dt.date(today.year, month, day)
            if (when - today).days > 1:
                when = when.replace(year=today.year - 1)
    except (ValueError, TypeError):
        return -1
    return (today - when).days


def _room_is_stale(room, slug: str, today: dt.date, ceiling: int) -> StaleRoom | None:
    """A room past its freshness window.

    ``stale_after`` is OKF's own field and the room's own call: something meant
    to sit still for a quarter should not be nagged about every month.
    """
    declared = room.stale_after
    if declared:
        try:
            if dt.date.fromisoformat(declared) >= today:
                return None
        except ValueError:
            pass
    age = audit.days_since(room.updated, today)
    if age < 0 or age <= ceiling:
        return None
    return StaleRoom(slug=slug, days=age, updated=room.updated)


def run(lay: Layout, today: dt.date | None = None) -> Sweep:
    """Read every room and report what has stopped moving. Writes nothing."""
    today = today or audit.today()
    limits = lay.profile.limits
    out = Sweep()

    for slug, room in sorted(audit.load_rooms(lay).items()):
        stale_room = _room_is_stale(room, slug, today, limits.stale_days)
        if stale_room:
            out.stale_rooms.append(stale_room)

        groups = threads_mod.parse_now(room.now, lay.profile.ball, today)
        for group in groups:
            for t in group.threads:
                item = Waiting(room=slug, title=t.title, ball=t.ball,
                               days=_age_of(t, today), blocked=t.blocked,
                               since=t.since, declared=t.declared)
                if t.ownerless:
                    out.ownerless.append(item)
                elif t.mine:
                    out.mine.append(item)
                else:
                    if t.blocked:
                        out.blocked.append(item)
                    if item.days >= limits.ball_stale_days:
                        out.stale.append(item)

    out.stale.sort(key=lambda w: -w.days)
    return out


# ---------------------------------------------------------------- output

def as_text(s: Sweep, lay: Layout) -> str:
    label = lay.profile.ball.self_label
    out = ["# What has stopped moving", ""]

    if s.empty:
        out += ["Nothing is overdue. Every ball with someone else has moved "
                "inside the window, and no room is past its date.", ""]
    if s.stale:
        out += [f"## With someone else, past "
                f"{lay.profile.limits.ball_stale_days} days", ""]
        for w in s.stale:
            mark = " · blocked" if w.blocked else ""
            out.append(f"- **{w.ball}** — {w.title} ({w.room}) — {w.age}{mark}")
        out.append("")
    if s.blocked:
        out += ["## Declared blocked", ""]
        out += [f"- **{w.ball}** — {w.title} ({w.room})" for w in s.blocked]
        out.append("")
    if s.stale_rooms:
        out += ["## Rooms past their date", ""]
        out += [f"- {r.slug} — last said {r.updated} ({r.days} days)"
                for r in s.stale_rooms]
        out.append("")
    if s.mine:
        out += [f"## Waiting on {label}", ""]
        out += [f"- {w.title} ({w.room}) — {w.age}" for w in s.mine]
        out.append("")
    if s.ownerless:
        out += ["## No next move named", ""]
        out += [f"- {w.title} ({w.room})" for w in s.ownerless]
        out.append("")
    return "\n".join(out)


def as_dict(s: Sweep) -> dict:
    def rows(items):
        return [{"room": w.room, "title": w.title, "ball": w.ball,
                 "days": w.days, "blocked": w.blocked, "since": w.since,
                 "declared": w.declared} for w in items]
    return {"stale": rows(s.stale), "blocked": rows(s.blocked),
            "mine": rows(s.mine), "ownerless": rows(s.ownerless),
            "stale_rooms": [{"room": r.slug, "days": r.days,
                             "updated": r.updated} for r in s.stale_rooms]}
