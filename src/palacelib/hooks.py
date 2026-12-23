"""The part that writes without being asked.

Everything else in this project waits to be told. This does not, which makes it
the most dangerous module here — so it is built the other way round from the
rest: the restrictions came first and the behaviour had to fit them.

**Automation is graded by how much judgement it needs.**

*Tier 1, the journal.* On every turn that changed something, one line of
observable fact: when, which host, which folder, which room owns it, how much
moved. No prose, no summary, nothing a model wrote. It cannot be wrong about
what happened because it never says what happened — only what changed.

*Tier 2, the nudge.* At session start, text is fed into the session **only when
something is actually due**: work recorded in the journal that the room has not
caught up with. This is the line that replaces a person remembering.

*Tier 3, the close.* At the end of a turn, the agent can be asked to keep going
and record the session itself. Off by default, `nudge` out of the box, and
`block` only once its owner has watched it behave.

Four rules hold the whole thing down, and each is a test:

* fires once per session, never twice
* never when the session changed nothing
* respects ``autoclose = off``
* **fails open** — an internal error returns nothing and lets the agent carry
  on. A broken hook that blocks the agent is worse than no hook: it makes the
  machine unusable and does not say why.

Stdlib only.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

from . import audit
from .anchor import Layout

#: what the owner lets the close do
OFF, NUDGE, BLOCK = "off", "nudge", "block"

#: permission modes in which a session changes nothing by definition
READ_ONLY_MODES = {"plan"}

_HOSTS = ("claude", "antigravity")


# ---------------------------------------------------------------- payloads

def _get(payload: dict, *names, default=""):
    """Read the first field a host actually sent.

    Hosts spell the same fact differently and change their minds between
    versions. A missing field reads as "unknown" — never as an exception, in
    code that runs on every turn.
    """
    for n in names:
        value = payload.get(n)
        if value not in (None, ""):
            return value
    return default


def session_of(payload: dict) -> str:
    return str(_get(payload, "session_id", "conversationId", default=""))


def cwd_of(payload: dict) -> str:
    return str(_get(payload, "cwd", default=""))


def is_read_only(payload: dict) -> bool:
    return str(_get(payload, "permission_mode", default="")) in READ_ONLY_MODES


def already_continuing(payload: dict) -> bool:
    """True when the agent is already doing what a Stop hook asked for.

    Antigravity says so outright. Asking again at that point is how a loop
    starts, and a loop here costs someone their whole session.
    """
    return bool(payload.get("continuationActive"))


# ---------------------------------------------------------------- journal

def journal_path(lay: Layout, when: dt.date) -> Path:
    return lay.journal_dir / f"{when:%Y-%m}.jsonl"


def read_journal(lay: Layout, when: dt.date) -> list[dict]:
    path = journal_path(lay, when)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue          # one unreadable line is not a dead journal
    return rows


def _append_journal(lay: Layout, row: dict, when: dt.date) -> None:
    """One row per session, updated in place — never one per turn.

    Written per turn, a single day of ordinary work produced 234 rows for 14
    sessions, and the nudge counts rows and calls them "session(s)". The one
    line meant to replace someone remembering was off by an order of
    magnitude. A session is the unit a person thinks in, so it is the unit
    here.

    The month is rewritten rather than appended to. A journal of one row per
    session stays small, and rewriting keeps it a plain list anyone can read
    instead of a log that needs compacting later.
    """
    path = journal_path(lay, when)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = read_journal(lay, when)

    for i, existing in enumerate(rows):
        if (existing.get("session") == row["session"]
                and existing.get("cwd") == row["cwd"]):
            rows[i] = {
                **existing,
                # the high-water mark: what this session touched, not what the
                # last turn happened to leave uncommitted
                "files_changed": max(int(existing.get("files_changed") or 0),
                                     row["files_changed"]),
                "lines_changed": max(int(existing.get("lines_changed") or 0),
                                     row["lines_changed"]),
                "turns": int(existing.get("turns") or 1) + 1,
                "room": row["room"] or existing.get("room", ""),
                "last": row["date"],
                "at": row.get("at") or existing.get("at", ""),
            }
            break
    else:
        rows.append({**row, "turns": 1, "last": row["date"]})

    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8", newline="")


def unclaimed_folders(lay: Layout, when: dt.date) -> list[dict]:
    """Folders that keep coming back and that no room owns.

    This is the birth threshold talking: "the work came back in a second
    session" is the first of its four conditions, and nothing counted it until
    now. Most-recorded first, so the top of the list is the folder most likely
    to deserve a room.
    """
    counts: dict[str, dict] = {}
    for row in read_journal(lay, when):
        if row.get("room"):
            continue
        cwd = row.get("cwd") or ""
        if not cwd:
            continue
        seen = counts.setdefault(cwd, {"cwd": cwd, "sessions": 0, "files": 0})
        seen["sessions"] += 1
        seen["files"] += int(row.get("files_changed") or 0)
    return sorted(counts.values(), key=lambda c: -c["sessions"])


def is_unanchored(repo: str) -> bool:
    """True for a path that means a different place depending on where you
    stand. ``~/projects/thing`` is anchored at the home directory and is fine;
    ``projects/thing`` is not."""
    text = str(repo).strip()
    if not text:
        return False
    return not (text.startswith("~") or Path(text).is_absolute())


def room_for(lay: Layout, cwd: str) -> str:
    """Which room owns this folder, by the repo it declares. "" when none."""
    if not cwd:
        return ""
    try:
        target = Path(cwd).resolve()
    except OSError:
        return ""
    for slug, room in audit.load_rooms(lay).items():
        if not room.repo or is_unanchored(room.repo):
            # an unanchored `repo:` resolves against whatever directory the
            # hook happens to run in: it would match almost nothing, and the
            # once it matched it would be the wrong folder. `check` says so.
            continue
        try:
            if Path(room.repo).expanduser().resolve() == target:
                return slug
        except OSError:
            continue
    return ""


# ---------------------------------------------------------------- evidence

#: a repository the size of a monorepo should not make every turn slow
_GIT_TIMEOUT = 5


def evidence_for(cwd: str) -> dict:
    """What actually changed in this folder, as git sees it.

    Observed, never claimed. The alternative — asking the agent what it did —
    is exactly the summary-written-by-a-model that the automatic path must not
    contain. Untracked files count: a whole new module is the normal shape of
    new work, and a diff of tracked files alone would call it nothing.

    A folder that is not a repository, or a git that is missing or slow, comes
    back as no evidence. Silence is the safe answer here: it means the hook
    says nothing, which is what it does most of the time anyway.
    """
    empty = {"files_changed": 0, "lines_changed": 0}
    if not cwd or not Path(cwd).is_dir():
        return empty
    try:
        status = subprocess.run(
            ["git", "status", "--porcelain=v1", "--untracked-files=all"],
            cwd=cwd, capture_output=True, text=True, timeout=_GIT_TIMEOUT)
        if status.returncode != 0:
            return empty
        files = len([l for l in status.stdout.splitlines() if l.strip()])
        if not files:
            return empty
        stat = subprocess.run(["git", "diff", "--numstat"], cwd=cwd,
                              capture_output=True, text=True,
                              timeout=_GIT_TIMEOUT)
        lines = 0
        for row in stat.stdout.splitlines():
            parts = row.split("	")
            if len(parts) >= 2:
                lines += sum(int(n) for n in parts[:2] if n.isdigit())
        return {"files_changed": files, "lines_changed": lines}
    except (OSError, ValueError, subprocess.SubprocessError):
        return empty


# ---------------------------------------------------------------- what is due

def unrecorded(lay: Layout, slug: str, when: dt.date) -> list[dict]:
    """Journal rows for this room that the room has not caught up with.

    "Caught up with" is **when the room file was last written**, not what date
    it claims. Comparing dates was off by up to a day in the worst direction:
    a room checkpointed in the morning read as having been told about the
    afternoon, so the nudge went quiet for the rest of the day. The acceptance
    run caught it; the unit suite never could, because both dates were "today".

    The file's modification time is observable fact, which is the only kind
    this module deals in — and it needs no cooperation from whoever edits the
    room, by hand or by command.
    """
    path = lay.room(slug)
    try:
        recorded_at = path.stat().st_mtime if path.exists() else 0.0
    except OSError:
        recorded_at = 0.0

    out = []
    for row in read_journal(lay, when):
        if row.get("room") != slug:
            continue
        if _moment_of(row) <= recorded_at:
            continue
        out.append(row)
    return out


def _moment_of(row: dict) -> float:
    """When this session last touched anything, as a timestamp.

    A row written before this field existed falls back to the end of its day,
    which keeps an old journal readable without pretending to a precision it
    never had.
    """
    stamp = row.get("at") or ""
    if stamp:
        try:
            return dt.datetime.fromisoformat(stamp).timestamp()
        except ValueError:
            pass
    try:
        day = dt.date.fromisoformat(row.get("date", ""))
    except ValueError:
        return 0.0
    return dt.datetime.combine(day, dt.time.max).timestamp()


# ---------------------------------------------------------------- the texts

def _close_text(lay: Layout, slug: str, rows: list[dict]) -> str:
    where = f"room `{slug}`" if slug else "this folder"
    files = sum(int(r.get("files_changed") or 0) for r in rows) or "some"
    return (f"This session changed {files} file(s) in {where} and nothing was "
            f"recorded in the palace. Before stopping, run the checkpoint "
            f"skill for {where} — or say why it should not be recorded.")


def orientation(lay: Layout, slug: str, today: dt.date) -> str:
    """What a session opening in this project needs before it does anything.

    The hook used to speak only when work had gone unrecorded, which made it a
    chaser and not a guide: a clean room that had sat for two months said
    nothing, the agent started blind, and someone had to type "resume X" — the
    one thing this exists to make unnecessary.

    Deliberately short. It is injected into *every* session opened in the
    folder, so it carries the state, the next step, who is holding what, and
    the name of the tool that brings the rest. Pasting a real brief here would
    be twenty-five thousand characters of tax on every session.
    """
    from . import sweep as sweep_mod

    room = audit.load_rooms(lay).get(slug)
    if room is None:
        return ""
    st = audit.load_state(lay)
    row = next((r for r in st.rows if r.room == slug), None)

    age = audit.days_since(room.updated, today)
    when = f"last written {age} days ago" if age > 0 else "written today"
    out = [f"You are in the project `{slug}` ({when}, status "
           f"{room.status or 'unstated'})."]
    if row:
        out.append(f"The atrium says: {row.status} — next: {row.next_step}")
    elif room.description:
        out.append(room.description)

    waiting = [w for w in sweep_mod.run(lay, today).stale if w.room == slug]
    if waiting:
        who = "; ".join(f"{w.ball} on \"{w.title}\" ({w.age})"
                        for w in waiting[:3])
        out.append(f"Waiting on someone else: {who}.")

    if age > lay.profile.limits.stale_days:
        out.append("It has not been updated in a while, so check what it says "
                   "is still true before acting on it.")
    out.append(f"`palace_brief {slug}` (or `palace brief {slug}`) gives the "
               f"room in full with the text of every decision it cites.")
    # one fact per line: run together, the atrium's next step ran straight
    # into the sentence after it
    return chr(10).join(out)


def _nudge_text(lay: Layout, slug: str, rows: list[dict]) -> str:
    since = min((r.get("date", "") for r in rows), default="")
    files = sum(int(r.get("files_changed") or 0) for r in rows)
    where = f"Room `{slug}`" if slug else "This folder"
    return (f"{where}: {len(rows)} session(s) and {files} changed file(s) since "
            f"{since or 'the last record'}, with nothing written to the palace. "
            f"Run the checkpoint skill, or `palace brief {slug}` first to see "
            f"what it currently says.")


# ---------------------------------------------------------------- host shapes

def _claude_context(event: str, text: str, keep_going: bool = False) -> dict:
    out = {"hookSpecificOutput": {"hookEventName": event,
                                  "additionalContext": text}}
    if keep_going:
        out["continue"] = True
    return out


def _antigravity_inject(text: str) -> dict:
    return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]}


def _antigravity_continue(text: str) -> dict:
    return {"decision": "continue", "reason": text}


def asks_to_continue(reply: dict, host: str = "claude") -> bool:
    """True when this reply holds the turn open. Used by the tests, and by
    anyone reasoning about whether a change made the hook louder."""
    if not reply:
        return False
    if host == "antigravity":
        return reply.get("decision") == "continue"
    return reply.get("continue") is True


def injected_text(reply: dict, host: str = "claude") -> str:
    if not reply:
        return ""
    if host == "antigravity":
        steps = reply.get("injectSteps") or []
        return "".join(s.get("systemMessage", {}).get("systemMessage", "")
                       for s in steps) + str(reply.get("reason", ""))
    return str(reply.get("hookSpecificOutput", {}).get("additionalContext", ""))


# ---------------------------------------------------------------- the hooks

def _fail_open(fn):
    """Return nothing and keep quiet on stdout; say why on stderr.

    The agent carries on either way. A hook that can stop someone working is
    not a feature, and this one runs on every single turn.
    """
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:                       # noqa: BLE001 — on purpose
            print(f"palace hook: {type(e).__name__}: {e}", file=sys.stderr)
            return {}
    return wrapper


@_fail_open
def on_stop(lay: Layout, payload: dict, evidence: dict,
            autoclose: str = NUDGE, today: dt.date | None = None,
            host: str = "claude") -> dict:
    """End of a turn: record what changed, and decide whether to say anything."""
    today = today or audit.today()
    session = session_of(payload)
    cwd = cwd_of(payload)

    files = int(evidence.get("files_changed") or 0)
    if not session or not files:
        return {}                     # nothing happened, or nothing to key on
    if is_read_only(payload):
        return {}                     # a session that cannot have changed anything

    slug = room_for(lay, cwd)
    _append_journal(lay, {
        "date": today.isoformat(), # full precision on purpose: truncating to the second made a turn
        # look older than a room file written in the same second
        "at": dt.datetime.now().isoformat(),
        "host": host, "session": session,
        "cwd": cwd, "room": slug,
        "files_changed": files,
        "lines_changed": int(evidence.get("lines_changed") or 0),
    }, today)

    if autoclose == OFF:
        return {}
    if already_continuing(payload):
        return {}
    if _already_asked(lay, session, today):
        return {}

    rows = [r for r in read_journal(lay, today) if r.get("session") == session]
    text = _close_text(lay, slug, rows)

    if autoclose != BLOCK:
        # the default: say it, let the turn end. The owner watches it behave
        # before it is allowed to hold the turn open.
        return (_claude_context("Stop", text) if host == "claude"
                else _antigravity_inject(text))

    _mark_asked(lay, session, today)
    return (_claude_context("Stop", text, keep_going=True) if host == "claude"
            else _antigravity_continue(text))


@_fail_open
def on_session_start(lay: Layout, payload: dict, today: dt.date | None = None,
                     host: str = "claude") -> dict:
    """Start of a session: say what is due, or say nothing at all."""
    today = today or audit.today()
    slug = room_for(lay, cwd_of(payload))
    if not slug:
        # orientation is for a project that exists. Speaking in every folder
        # would be noise, and would push someone towards a room per errand.
        return {}

    parts = [orientation(lay, slug, today)]
    rows = unrecorded(lay, slug, today)
    if rows:
        parts.append(_nudge_text(lay, slug, rows))
    text = chr(10).join(p for p in parts if p).strip()
    if not text:
        return {}
    return (_claude_context("SessionStart", text) if host == "claude"
            else _antigravity_inject(text))


# ---------------------------------------------------------------- once only

def _asked_path(lay: Layout, today: dt.date) -> Path:
    return lay.journal_dir / f"asked-{today:%Y-%m}.txt"


def _already_asked(lay: Layout, session: str, today: dt.date) -> bool:
    path = _asked_path(lay, today)
    return path.exists() and session in path.read_text(
        encoding="utf-8").splitlines()


def _mark_asked(lay: Layout, session: str, today: dt.date) -> None:
    path = _asked_path(lay, today)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as fh:
        fh.write(session + "\n")
