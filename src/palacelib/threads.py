"""The room's snapshot read as threads, grouped the way the room declares them.

A project's snapshot grows into a wall — one real room reached 6,118 characters
in five lines, technically inside the "3–5 lines" rule and unreadable. The text
was never shapeless, though: it already writes one thread per lead
(``**Die attach 8″**: …``) and already names who owes the next move. This module
reads that shape; it does not invent one.

The hard rule here is **declared, never guessed**. Groups come from ``###``
headings the room writes, a title comes from the bold lead, the owner comes from
the sentence that names one. A thread that mentions no group belongs to no
group — a parser that classified by keyword would file it confidently in the
wrong place, which is worse than not filing it. So anything not declared comes
back empty and the page shows nothing rather than a plausible lie.

How a room says "who owes the next move" is dialect, not machinery, so the
sentence pattern and the names that mean *you* arrive from the palace's profile.
A profile with no pattern switches the prose reading off entirely, and only a
declared owner counts — which is the honest default for a palace that has not
told us how it writes.

Everything the format does not understand survives as prose. A room with no
``###`` and no bold leads parses to one group of plain paragraphs, which is how
rooms that never declared a shape keep reading exactly as they did.

Stdlib only.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from .profile import Ball

_GROUP = re.compile(r"^###\s+(.+?)\s*$")

# a lead opens a thread: **Title**: …  /  **Title** — …  /  **Title**, …
# the bold must be followed by punctuation, so a bold word mid-sentence that
# happens to start a line does not silently become a new thread
_LEAD = re.compile(r"^\*\*(.+?)\*\*\s*([:—–]|-\s)\s*(.*)$")

# dd/mm, but never a slice of dd/mm/yyyy and never "track 2/101"
_DATE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])")

# A declaration: a code span that opens with `ball:`. Rooms are full of code
# spans — paths, commands, conversation ids — so only that opening counts.
# The marker is the same four letters in every dialect: the prose around it
# belongs to the palace, this does not.
_DECL = re.compile(r"`ball:([^`]*)`")

# inside it, space-separated: `ball:<name> since:<date> blocked waiting:<name>`
# a value runs until the next key, so a name may have spaces in it
_DECL_KEY = re.compile(r"(?:^|\s)(since|waiting):", re.I)


@dataclass(frozen=True)
class Thread:
    """One thread: what it is, whose move it is, when it last moved."""
    title: str
    body: str
    ball: str = ""          # the self label, a name, or "" when unstated
    blocked: bool = False
    last_move: str = ""     # "dd/mm", or "" when no date can be trusted
    self_label: str = ""    # what this palace calls its reader
    declared: bool = False  # the owner was stated, not read out of the prose
    since: str = ""         # when it started sitting there, if declared
    waiting_on: str = ""    # what it is waiting for, if declared

    @property
    def mine(self) -> bool:
        return bool(self.ball) and self.ball == self.self_label

    @property
    def ownerless(self) -> bool:
        return not self.ball


@dataclass(frozen=True)
class Group:
    """One declared block of the snapshot — a track, a phase, whatever the room
    called it. ``title`` is empty for text written before any ``###``."""
    title: str
    threads: tuple[Thread, ...] = ()
    prose: tuple[str, ...] = ()

    @property
    def count(self) -> int:
        return len(self.threads)


def _declaration(text: str) -> dict | None:
    """The declared owner, or None when the thread declares nothing.

    Declared beats inferred: both present means someone wrote one on purpose
    and the other is a sentence that happens to match a pattern.
    """
    m = _DECL.search(text)
    if not m:
        return None
    body = m.group(1).strip()
    if not body:
        return None

    out = {"blocked": False, "since": "", "waiting_on": ""}
    parts = _DECL_KEY.split(body)
    name = parts[0].strip()
    for key, value in zip(parts[1::2], parts[2::2]):
        value = value.strip()
        if key.lower() == "since":
            out["since"] = value.split()[0] if value else ""
        else:
            out["waiting_on"] = value

    if name.lower().endswith(" blocked"):
        out["blocked"] = True
        name = name[:-len(" blocked")].strip()
    elif name.lower() == "blocked":
        out["blocked"], name = True, ""
    if out["since"].lower().endswith(" blocked"):
        out["blocked"] = True
        out["since"] = out["since"][:-len(" blocked")].strip()
    if "blocked" in body.lower().split():
        out["blocked"] = True

    out["ball"] = name
    return out if name else None


def _ball_of(text: str, ball: Ball) -> tuple[str, bool]:
    """The last owner named in the text. Last, because a thread that passed
    through two hands names them in order and the current one is the latest.

    No pattern in the profile means this palace never writes the sentence, so
    nothing is read rather than something being guessed.
    """
    if not ball.pattern:
        return "", False
    found = list(re.finditer(ball.pattern, text, re.UNICODE))
    if not found:
        return "", False
    m = found[-1]
    name = (m.group(2) or "").strip().rstrip(".")
    blocked = bool(m.group(1))
    if not name:
        return "", blocked
    if name.split()[0].lower() in ball.self_names:
        return ball.self_label, blocked
    return name, blocked


def _last_move(text: str, today: dt.date | None = None) -> str:
    """The most recent dd/mm in the text, with the year inferred.

    A date that would land in the future belongs to the year before — rooms
    talk about what happened, and "18/03" in a delivery promise is not a move.
    """
    today = today or dt.date.today()
    best: dt.date | None = None
    for d, m in _DATE.findall(text):
        try:
            when = dt.date(today.year, int(m), int(d))
        except ValueError:
            continue
        if (when - today).days > 1:
            try:
                when = when.replace(year=today.year - 1)
            except ValueError:
                continue
        if best is None or when > best:
            best = when
    return f"{best.day:02d}/{best.month:02d}" if best else ""


def _thread(title: str, body: str, today: dt.date | None, ball: Ball) -> Thread:
    text = body.strip()
    decl = _declaration(text)
    if decl:
        owner = decl["ball"]
        if owner.split()[0].lower() in ball.self_names:
            owner = ball.self_label
        return Thread(title=title.strip(), body=text, ball=owner,
                      blocked=decl["blocked"],
                      last_move=_last_move(text, today),
                      self_label=ball.self_label, declared=True,
                      since=decl["since"], waiting_on=decl["waiting_on"])
    owner, blocked = _ball_of(text, ball)
    return Thread(title=title.strip(), body=text, ball=owner, blocked=blocked,
                  last_move=_last_move(text, today), self_label=ball.self_label)


def parse_now(body: str, ball: Ball, today: dt.date | None = None) -> list[Group]:
    """The snapshot as the room declared it. Never empty: a room with no shape
    comes back as one untitled group holding its paragraphs."""
    groups: list[Group] = []
    title = ""
    threads: list[Thread] = []
    prose: list[str] = []
    open_title = ""
    open_body: list[str] = []

    def close_thread():
        nonlocal open_title, open_body
        if open_title:
            threads.append(_thread(open_title, "\n".join(open_body), today, ball))
        elif open_body and "\n".join(open_body).strip():
            prose.append("\n".join(open_body).strip())
        open_title, open_body = "", []

    def close_group():
        nonlocal title, threads, prose
        close_thread()
        if title or threads or prose:
            groups.append(Group(title=title, threads=tuple(threads),
                                prose=tuple(prose)))
        threads, prose = [], []

    for line in str(body).splitlines():
        g = _GROUP.match(line)
        if g:
            close_group()
            title = g.group(1).strip()
            continue
        lead = _LEAD.match(line)
        if lead:
            close_thread()
            open_title, open_body = lead.group(1), [lead.group(3)]
            continue
        if not line.strip():
            close_thread()                 # a blank line ends a thread
            continue
        open_body.append(line)

    close_group()
    return groups


def tally(groups: list[Group]) -> dict[str, int]:
    """The scoreboard the page puts above the cards.

    Keys are the engine's, not the palace's: the page labels them from the
    profile, so a dialect change never renames a dictionary key someone reads.
    """
    all_threads = [t for g in groups for t in g.threads]
    return {
        "threads": len(all_threads),
        "mine": len([t for t in all_threads if t.mine]),
        "theirs": len([t for t in all_threads if t.ball and not t.mine]),
        "ownerless": len([t for t in all_threads if t.ownerless]),
        "blocked": len([t for t in all_threads if t.blocked]),
    }


def is_structured(groups: list[Group]) -> bool:
    """True when the room actually declared a shape — a named group or a
    titled thread. Checks and summaries stay quiet for rooms that did not."""
    return any(g.title or g.threads for g in groups)
