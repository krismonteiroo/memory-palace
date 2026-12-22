"""The palace as an MCP server: one door, every agent.

A rules file reaches the hosts someone wrote an adapter for; MCP reaches every
host that speaks it. That is the whole argument — one registration instead of
one adapter per vendor, and nothing new to write the next time a vendor
appears.

**Dual-era, on purpose.** Revision 2026-07-28 is stateless: every request
carries its own protocol version and capabilities in ``_meta``, and there is no
handshake. Revisions up to 2025-11-25 open with ``initialize``. Hosts in the
field are a mix, so this server answers both. It costs almost nothing, because
re-reading the markdown on every call made it stateless long before the spec
asked for it.

**stdout belongs to the protocol.** On stdio the framing *is* the line: one
JSON-RPC message per line, UTF-8, no raw newlines inside. The palace CLI prints
"wrote <path>" when it writes — one such line reaching stdout during a tool
call and the host sees a parse error instead of a result. So the tools here
never route through the CLI's printing, and anything a handler prints is
captured rather than emitted.

**Protocol errors versus tool errors.** A request the model cannot fix (unknown
method, unknown tool) is a JSON-RPC error. Something it *can* fix on the next
call — an unknown room, a missing argument — comes back as a normal result with
``isError``, carrying what it needs to correct itself. The spec draws that line
and it is a good one: the second kind is feedback, not failure.

Stdlib only.
"""
from __future__ import annotations

import contextlib
import io
import json
import traceback
from dataclasses import dataclass
from typing import Callable

from . import audit, brief as brief_mod, decisions as dec_mod
from .anchor import Layout

#: the revision this server implements statelessly
PROTOCOL_VERSION = "2026-07-28"

#: every revision it will answer, newest first. The older ones are handshake
#: based; they are here because that is what today's hosts actually send.
SUPPORTED_VERSIONS = ("2026-07-28", "2025-11-25", "2025-06-18")

SERVER_NAME = "memory-palace"
SERVER_VERSION = "0.2.0"

# JSON-RPC, as MCP partitions it
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

_META_VERSION = "io.modelcontextprotocol/protocolVersion"
_NO_ARGS = {"type": "object", "additionalProperties": False}


def _schema(**properties) -> dict:
    required = [k for k, v in properties.items() if v.pop("required", False)]
    out = {"type": "object", "properties": properties}
    if required:
        out["required"] = required
    return out


@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    schema: dict
    run: Callable
    writes: bool = False

    def listing(self) -> dict:
        return {"name": self.name, "title": self.title,
                "description": self.description, "inputSchema": self.schema}


class ToolError(Exception):
    """Something the model can fix on the next call. Comes back as isError."""


class Server:
    """Stateless by construction: every call re-reads the palace from disk."""

    def __init__(self, lay: Layout, read_only: bool = False):
        self.lay = lay
        self.read_only = read_only
        self._tools = {t.name: t for t in self._build_tools()
                       if not (read_only and t.writes)}

    # ------------------------------------------------------------ tools

    def _build_tools(self) -> list[Tool]:
        return [
            Tool("palace_brief", "Brief",
                 "The context pack for re-entering a project: the atrium's "
                 "opening block, the room's row, the room in full, and the "
                 "text of every decision it cites. Omit `room` for the atrium.",
                 _schema(room={"type": "string",
                               "description": "room slug; omit for the atrium"}),
                 self._brief),
            Tool("palace_decide", "Record a decision",
                 "Record a choice together with its reason, so a later session "
                 "does not have to re-derive it. Returns the allocated D-NNN. "
                 "Use `supersedes` to replace an earlier decision; the old row "
                 "is never erased.",
                 _schema(project={"type": "string", "required": True},
                         what={"type": "string", "required": True,
                               "description": "the choice that was made"},
                         why={"type": "string", "required": True,
                              "description": "the reason, in one sentence"},
                         source={"type": "string", "required": True,
                                 "description": "who decided, and when"},
                         supersedes={"type": "string",
                                     "description": "a D-NNN this replaces"}),
                 self._decide, writes=True),
            Tool("palace_room", "Read a room",
                 "One room's file, verbatim. Prefer palace_brief unless you "
                 "specifically need the raw text.",
                 _schema(room={"type": "string", "required": True}),
                 self._room),
            Tool("palace_search", "Search the palace",
                 "Plain substring search across every room and the decision "
                 "log. Returns the matching lines with the file they came from.",
                 _schema(query={"type": "string", "required": True}),
                 self._search),
        ]

    def tools(self) -> list[Tool]:
        # sorted: the spec asks for a deterministic order so clients can cache
        return [self._tools[n] for n in sorted(self._tools)]

    # ------------------------------------------------------- tool bodies

    def _brief(self, args: dict) -> str:
        slug = (args.get("room") or "").strip()
        try:
            pack = brief_mod.build(self.lay, slug)
        except KeyError:
            known = ", ".join(brief_mod.known_rooms(self.lay)) or "(none)"
            raise ToolError(f"No room {slug!r}. Rooms in this palace: {known}")
        return brief_mod.as_text(pack, self.lay)

    def _room(self, args: dict) -> str:
        slug = _required(args, "room")
        path = self.lay.room(slug)
        if not path.exists():
            known = ", ".join(brief_mod.known_rooms(self.lay)) or "(none)"
            raise ToolError(f"No room {slug!r}. Rooms in this palace: {known}")
        return path.read_text(encoding="utf-8")

    def _search(self, args: dict) -> str:
        needle = _required(args, "query").lower()
        hits: list[str] = []
        files = sorted(self.lay.rooms_dir.glob("*.md")) if \
            self.lay.rooms_dir.exists() else []
        for path in [*files, self.lay.decisions, self.lay.state]:
            if not path.exists():
                continue
            rel = path.name
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if needle in line.lower():
                    hits.append(f"{rel}:{n}: {line.strip()}")
        if not hits:
            return (f"No match for {args['query']!r} in {len(files)} room(s), "
                    f"the decision log or the atrium.")
        return "\n".join(hits[:200])

    def _decide(self, args: dict) -> str:
        if self.read_only:
            raise ToolError("This palace is served read-only; nothing was written.")
        _require_all(args, "project", "what", "why", "source")
        prof = self.lay.profile
        current = audit.read(self.lay.decisions, f"# {prof.decisions.title}\n")
        today = audit.today().isoformat()
        try:
            if args.get("supersedes"):
                text, new_id = dec_mod.supersede(
                    current, prof, args["supersedes"], date=today,
                    project=args["project"], what=args["what"],
                    why=args["why"], source=args["source"])
            else:
                text, new_id = dec_mod.add(
                    current, prof, date=today, project=args["project"],
                    what=args["what"], why=args["why"], source=args["source"])
        except (KeyError, ValueError) as e:
            raise ToolError(str(e)) from None
        self.lay.decisions.parent.mkdir(parents=True, exist_ok=True)
        self.lay.decisions.write_text(text, encoding="utf-8", newline="")
        return (f"Recorded {new_id}. Add it to the room's decision section so "
                f"the room points at it.")

    # ---------------------------------------------------------- dispatch

    def handle(self, message: dict) -> dict | None:
        """One message in, one reply out — or None for a notification."""
        if not isinstance(message, dict):
            return _error(None, INVALID_REQUEST, "message is not an object")
        rid = message.get("id")
        method = message.get("method")
        if rid is None:
            return None                       # a notification; never answered
        if not isinstance(method, str):
            return _error(rid, INVALID_REQUEST, "no method")

        params = message.get("params") or {}
        try:
            if method == "server/discover":
                return _result(rid, self._discover())
            if method == "initialize":
                return {"jsonrpc": "2.0", "id": rid,
                        "result": self._initialize(params)}
            if method == "tools/list":
                return _result(rid, {"tools": [t.listing() for t in self.tools()]})
            if method == "tools/call":
                return self._call(rid, params)
            if method == "ping":
                return _result(rid, {})
            return _error(rid, METHOD_NOT_FOUND, f"unknown method: {method}")
        except Exception:                      # never let a traceback escape
            return _error(rid, INTERNAL_ERROR, "internal error",
                          data={"trace": traceback.format_exc(limit=3)})

    def _discover(self) -> dict:
        return {"protocolVersions": list(SUPPORTED_VERSIONS),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}}

    def _initialize(self, params: dict) -> dict:
        """The legacy handshake. Echo the client's version when we speak it,
        otherwise name one we do — a legacy client has no way to fall
        forward, so the reply is the only thing it can act on."""
        asked = params.get("protocolVersion")
        version = asked if asked in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[1]
        return {"protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}}

    def _call(self, rid, params: dict) -> dict:
        name = params.get("name")
        tool = self._tools.get(name)
        if tool is None:
            return _error(rid, INVALID_PARAMS, f"unknown tool: {name}")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _error(rid, INVALID_PARAMS, "arguments must be an object")
        try:
            # anything a handler prints belongs to us, not to the wire
            with contextlib.redirect_stdout(io.StringIO()):
                text = tool.run(args)
        except ToolError as e:
            return _result(rid, _content(str(e), is_error=True))
        except Exception as e:
            return _result(rid, _content(f"{type(e).__name__}: {e}",
                                         is_error=True))
        return _result(rid, _content(text))


def _require_all(args: dict, *fields: str) -> None:
    """Name every missing argument in one go.

    Reporting them one at a time costs the model a round trip per field, and
    it has the whole call in front of it already.
    """
    missing = [f for f in fields
               if not (isinstance(args.get(f), str) and args[f].strip())]
    if missing:
        raise ToolError("Missing required argument(s): " +
                        ", ".join(repr(m) for m in missing) + ".")


def _required(args: dict, field: str) -> str:
    value = (args.get(field) or "").strip() if isinstance(
        args.get(field), str) else args.get(field)
    if not value:
        raise ToolError(f"Missing required argument {field!r}.")
    return value


def _content(text: str, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _result(rid, payload: dict) -> dict:
    # `resultType` is required from 2026-07-28 and ignored by older clients,
    # so it is always sent rather than negotiated
    return {"jsonrpc": "2.0", "id": rid,
            "result": {"resultType": "complete", **payload}}


def _error(rid, code: int, message: str, data=None) -> dict:
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": err}


# ---------------------------------------------------------------- transport

def serve(server: Server, stdin, stdout) -> None:
    """Newline-delimited JSON-RPC over a byte stream, until the stream ends.

    A line that will not parse is reported and the loop continues: one bad
    message must not take the server down, or a host that sends a stray byte
    loses every later call too.
    """
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError as e:
            _emit(stdout, _error(None, PARSE_ERROR, f"invalid JSON: {e}"))
            continue
        reply = server.handle(message)
        if reply is not None:
            _emit(stdout, reply)


def _emit(stdout, message: dict) -> None:
    # ensure_ascii=False keeps µ and ″ as themselves on a UTF-8 wire; the
    # separators keep the message to exactly one line, which is the framing
    stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    stdout.flush()
