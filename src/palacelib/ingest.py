"""Proposals: how anything outside a session gets a say.

Most of what a palace should know does not happen inside an AI session. It
arrives by email, in a meeting, from a supplier who finally answered after
three weeks. The palace cannot watch any of that. The tools that already do —
a mail triage, a task ledger, a calendar — can hand it over, and this is where
they hand it.

**The dependency points outwards.** The engine defines the shape of a proposal
and knows nothing else. It does not parse a triage brief or a task ledger:
those live in private repositories, change on their own schedule, and an engine
that parsed them would be broken by every change it did not make. A feeder
emits the documented shape; ``palace ingest --from <file>`` files it. The one
feeder built in is ``session``, because the journal it reads is the palace's
own.

**Nothing in the inbox is true yet.** A proposal changes no room, no decision
and no atrium line until someone runs ``accept``, and ``accept`` applies
exactly one. That is what makes the automatic path safe to have: the machine
proposes, and the judgement stays where it was.

A checkpoint proposal is the clearest case. Accepting it does **not** write the
room — it hands the work to whoever is reading, with the observed facts
attached. Writing the room needs judgement, and judgement is the one thing the
automatic path never has.

Stdlib only.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from . import audit, decisions as dec_mod, hooks, state
from .anchor import Layout

#: what a proposal may ask for. Anything else is refused rather than guessed.
KINDS = ("decision", "state", "now", "checkpoint")


class IngestError(Exception):
    """A feed we will not act on. Carries what is wrong with it."""


@dataclass(frozen=True)
class Proposal:
    id: str
    source: str
    room: str
    kind: str
    payload: dict
    evidence: str = ""
    created: str = ""

    def summary(self) -> str:
        p = self.payload
        if self.kind == "decision":
            return p.get("what", "")
        if self.kind == "state":
            return f"{p.get('status', '')} — next: {p.get('next', '')}"
        if self.kind == "checkpoint":
            return (f"{p.get('sessions', 0)} session(s), "
                    f"{p.get('files_changed', 0)} changed file(s) unrecorded")
        return str(p.get("text", ""))[:120]


# ---------------------------------------------------------------- filing

def _fingerprint(raw: dict) -> str:
    """Identity from content, so a feeder that runs on a schedule can re-run.

    If re-running doubled the inbox, nobody would put a feeder on a schedule —
    and a feeder nobody schedules is a feeder that does not help.
    """
    blob = json.dumps({k: raw.get(k) for k in
                       ("source", "room", "kind", "payload", "evidence")},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def validate(lay: Layout, raw: dict) -> Proposal:
    if not isinstance(raw, dict):
        raise IngestError("a proposal must be an object")
    kind = str(raw.get("kind", ""))
    if kind not in KINDS:
        raise IngestError(f"unknown kind {kind!r}; known kinds: "
                          f"{', '.join(KINDS)}")
    room = str(raw.get("room", ""))
    known = audit.load_rooms(lay)
    if room and room not in known:
        raise IngestError(f"no room {room!r} in this palace; rooms here: "
                          f"{', '.join(sorted(known)) or '(none)'}")
    payload = raw.get("payload")
    if not isinstance(payload, dict):
        raise IngestError("a proposal needs a 'payload' object")
    if kind == "decision":
        for field in ("what", "why", "source"):
            if not str(payload.get(field, "")).strip():
                raise IngestError(f"a decision proposal needs {field!r}")
    return Proposal(id=f"p-{_fingerprint(raw)}", source=str(raw.get("source", "?")),
                    room=room, kind=kind, payload=payload,
                    evidence=str(raw.get("evidence", "")),
                    created=str(raw.get("created", "")))


def path_of(lay: Layout, pid: str) -> Path:
    return lay.inbox_dir / f"{pid}.json"


def pending(lay: Layout) -> list[Proposal]:
    out = []
    if not lay.inbox_dir.exists():
        return out
    for f in sorted(lay.inbox_dir.glob("p-*.json")):
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue              # an unreadable proposal is not a dead inbox
        out.append(Proposal(id=f.stem, source=raw.get("source", "?"),
                            room=raw.get("room", ""), kind=raw.get("kind", ""),
                            payload=raw.get("payload") or {},
                            evidence=raw.get("evidence", ""),
                            created=raw.get("created", "")))
    return out


def file_proposal(p: Proposal, today: dt.date) -> dict:
    return {"source": p.source, "room": p.room, "kind": p.kind,
            "payload": p.payload, "evidence": p.evidence,
            "created": p.created or today.isoformat()}


# ---------------------------------------------------------------- feeders

def from_file(lay: Layout, path: Path) -> list[Proposal]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        raise IngestError(f"{path} is not a readable feed ({e})") from None
    items = raw if isinstance(raw, list) else [raw]
    return [validate(lay, item) for item in items]


def from_session(lay: Layout, today: dt.date) -> list[Proposal]:
    """Turn what the hooks recorded into something waiting to be accepted.

    This is the other half of never having to remember: the journal noticed,
    and now there is a thing on a list rather than a thought someone has to
    have.
    """
    out = []
    for slug in sorted(audit.load_rooms(lay)):
        rows = hooks.unrecorded(lay, slug, today)
        if not rows:
            continue
        out.append(validate(lay, {
            "source": "session", "room": slug, "kind": "checkpoint",
            "evidence": f"journal {today:%Y-%m}",
            "payload": {
                "sessions": len(rows),
                "files_changed": sum(int(r.get("files_changed") or 0)
                                     for r in rows),
                "since": min(r.get("date", "") for r in rows),
                "folders": sorted({r.get("cwd", "") for r in rows if r.get("cwd")}),
            }}))
    return out


# ---------------------------------------------------------------- applying

def apply(lay: Layout, p: Proposal, today: dt.date) -> tuple[list, str]:
    """``(writes, what to tell the reader)`` for accepting this proposal.

    Returns the writes rather than performing them, so the caller stages them
    with everything else it is doing — a proposal that half-applied would be
    gone from the inbox with nothing to retry.
    """
    prof = lay.profile
    if p.kind == "decision":
        text, new_id = dec_mod.add(
            audit.read(lay.decisions, f"# {prof.decisions.title}\n"), prof,
            date=p.payload.get("date") or today.isoformat(),
            project=p.room or p.payload.get("project", ""),
            what=p.payload["what"], why=p.payload["why"],
            source=p.payload["source"])
        return ([(lay.decisions, text)],
                f"recorded {new_id}; add it to the room's decisions section")

    if p.kind == "state":
        st = state.upsert(audit.load_state(lay), p.room,
                          p.payload.get("status", ""), p.payload.get("next", ""))
        return [(lay.state, state.render(st))], f"atrium row for {p.room} updated"

    if p.kind == "now":
        st = state.set_now(audit.load_state(lay), p.payload.get("text", ""))
        return [(lay.state, state.render(st))], "atrium opening block rewritten"

    # checkpoint: there is nothing to write. The proposal exists to put the
    # work in front of someone with the facts attached; the room itself needs
    # judgement, which is what accepting it hands over.
    return [], (f"run the checkpoint skill for `{p.room}` — "
                f"{p.summary()}. `palace brief {p.room}` first.")
