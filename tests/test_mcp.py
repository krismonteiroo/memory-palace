"""The MCP server: one door, every agent.

A rules file reaches the hosts someone wrote an adapter for. MCP reaches every
host that speaks it — and costs one registration instead of one adapter per
vendor. That is the whole argument for building it, so the thing that matters
here is conformance to somebody else's spec, not to our taste.

Two decisions are worth stating because the tests pin them:

**Dual-era.** Revision 2026-07-28 is stateless: every request carries its own
version and capabilities, and there is no handshake. Revisions up to 2025-11-25
open with `initialize`. Real hosts today are a mix, so the server answers both —
which costs almost nothing, because re-reading the markdown on every call made
it stateless already.

**stdout belongs to the protocol.** Every byte on stdout is a JSON-RPC message.
The CLI prints "wrote <path>" when a command writes; if that reached stdout
during a tool call, it would corrupt the stream and the host would see a parse
error rather than a result. There is a test for exactly that.
"""
import io
import json

import pytest

from palacelib import anchor, mcp

from test_cli import build_home, snapshot

MODERN = mcp.PROTOCOL_VERSION
META = {"io.modelcontextprotocol/protocolVersion": MODERN,
        "io.modelcontextprotocol/clientCapabilities": {}}


@pytest.fixture
def home(tmp_path, prof):
    return build_home(tmp_path, prof)


@pytest.fixture
def server(home, prof):
    return mcp.Server(anchor.Layout(home, prof))


def request(method, params=None, rid=1, modern=True):
    p = dict(params or {})
    if modern:
        p["_meta"] = dict(META)
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": p}


def call(server, name, arguments=None, **kw):
    return server.handle(request("tools/call",
                                 {"name": name, "arguments": arguments or {}},
                                 **kw))


def text_of(reply):
    return "".join(c["text"] for c in reply["result"]["content"]
                   if c["type"] == "text")


# --- discovery ----------------------------------------------------------

def test_discover_declares_tools_and_identifies_the_server(server):
    r = server.handle(request("server/discover"))
    assert r["result"]["resultType"] == "complete"
    assert "tools" in r["result"]["capabilities"]
    assert r["result"]["serverInfo"]["name"]
    assert r["result"]["serverInfo"]["version"]


def test_discover_lists_every_version_the_server_answers(server):
    r = server.handle(request("server/discover"))
    supported = r["result"]["protocolVersions"]
    assert MODERN in supported
    assert any(v < MODERN for v in supported), "no legacy version offered"


# --- the legacy handshake ----------------------------------------------

def test_a_legacy_initialize_is_answered_not_refused(server):
    """Hosts in the field still open with `initialize`. Refusing it would make
    the server unreachable from the very places it exists to reach."""
    r = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-11-25",
                                  "capabilities": {},
                                  "clientInfo": {"name": "x", "version": "1"}}})
    assert r["result"]["protocolVersion"] == "2025-11-25"
    assert "tools" in r["result"]["capabilities"]
    assert r["result"]["serverInfo"]["name"]


def test_an_unknown_legacy_version_is_answered_with_one_we_speak(server):
    r = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "1999-01-01",
                                  "capabilities": {}}})
    assert r["result"]["protocolVersion"] in mcp.SUPPORTED_VERSIONS


def test_the_initialized_notification_gets_no_reply(server):
    assert server.handle({"jsonrpc": "2.0",
                          "method": "notifications/initialized"}) is None


def test_a_legacy_request_without_meta_is_served_not_rejected(server):
    """A dual-era server reads the client's era from how it opens. Demanding
    modern `_meta` from a legacy client would reject every host that has not
    upgraded yet."""
    r = server.handle(request("tools/list", modern=False))
    assert "result" in r and r["result"]["tools"]


# --- listing ------------------------------------------------------------

def test_tools_list_returns_the_palace_tools(server):
    r = server.handle(request("tools/list"))
    names = [t["name"] for t in r["result"]["tools"]]
    assert "palace_brief" in names
    assert "palace_search" in names
    assert "palace_room" in names
    assert "palace_decide" in names


def test_every_tool_declares_a_usable_schema(server):
    for t in server.handle(request("tools/list"))["result"]["tools"]:
        assert t["name"] and t["description"]
        schema = t["inputSchema"]
        assert schema["type"] == "object"       # MUST be a schema object
        assert isinstance(schema.get("properties", {}), dict)


def test_the_tool_order_is_deterministic(server):
    """The spec asks for it so clients can cache the list and prompt caches
    keep hitting."""
    first = [t["name"] for t in server.handle(request("tools/list"))["result"]["tools"]]
    second = [t["name"] for t in server.handle(request("tools/list"))["result"]["tools"]]
    assert first == second


def test_tool_names_are_within_the_spec_character_set(server):
    import re
    for t in server.handle(request("tools/list"))["result"]["tools"]:
        assert re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", t["name"]), t["name"]


# --- calling ------------------------------------------------------------

def test_brief_comes_back_as_text_content(server):
    r = call(server, "palace_brief", {"room": "orchard"})
    assert r["result"]["resultType"] == "complete"
    assert r["result"]["content"][0]["type"] == "text"
    assert "orchard" in text_of(r)


def test_brief_with_no_room_is_the_atrium(server):
    assert "orchard" in text_of(call(server, "palace_brief"))


def test_room_returns_the_file_verbatim(server, home, prof):
    raw = (home / "palace" / "rooms" / "orchard.md").read_text(encoding="utf-8")
    assert raw.strip() in text_of(call(server, "palace_room", {"room": "orchard"}))


def test_search_finds_a_phrase_and_says_where(server):
    out = text_of(call(server, "palace_search", {"query": "drip over sprinkler"}))
    assert "decisions.md" in out and "drip over sprinkler" in out


def test_search_that_finds_nothing_says_so_rather_than_returning_empty(server):
    out = text_of(call(server, "palace_search", {"query": "zzz-not-here"}))
    assert out.strip()


def test_decide_records_a_decision_and_returns_its_id(server, home, prof):
    r = call(server, "palace_decide", {"project": "orchard", "what": "use mulch",
                                       "why": "keeps the soil wet",
                                       "source": "field trial"})
    assert not r["result"].get("isError")
    assert "D-002" in text_of(r)
    assert "use mulch" in (home / "palace" / "decisions.md").read_text(encoding="utf-8")


# --- errors the model can act on vs errors the protocol owns ------------

def test_an_unknown_tool_is_a_protocol_error(server):
    r = call(server, "palace_nope")
    assert r["error"]["code"] == -32602
    assert "palace_nope" in r["error"]["message"]


def test_an_unknown_method_is_a_protocol_error(server):
    r = server.handle(request("palace/teleport"))
    assert r["error"]["code"] == -32601


def test_a_bad_argument_is_a_tool_error_the_model_can_fix(server):
    """Unknown room is not a malformed request — it is something the model can
    correct on the next call, so it comes back as isError, with the list of
    rooms that do exist."""
    r = call(server, "palace_brief", {"room": "no-such-room"})
    assert r["result"]["isError"] is True
    assert "orchard" in text_of(r)


def test_a_missing_required_argument_is_a_tool_error(server):
    r = call(server, "palace_decide", {"project": "orchard"})
    assert r["result"]["isError"] is True
    assert "why" in text_of(r).lower()


def test_an_internal_failure_does_not_escape_as_a_traceback(server, monkeypatch):
    monkeypatch.setattr("palacelib.brief.build",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    r = call(server, "palace_brief", {"room": "orchard"})
    contained = ("error" in r and r["error"]["code"] == -32603) or                 r.get("result", {}).get("isError") is True
    assert contained, "a traceback escaped to the client"
    assert "Traceback" not in json.dumps(r.get("result", {}))


# --- read-only mode -----------------------------------------------------

def test_a_read_only_server_offers_no_writing_tools(home, prof):
    s = mcp.Server(anchor.Layout(home, prof), read_only=True)
    names = [t["name"] for t in s.handle(request("tools/list"))["result"]["tools"]]
    assert "palace_decide" not in names
    assert "palace_brief" in names


def test_a_read_only_server_refuses_to_write_even_if_asked(home, prof):
    s = mcp.Server(anchor.Layout(home, prof), read_only=True)
    before = snapshot(home)
    r = call(s, "palace_decide", {"project": "p", "what": "w", "why": "y",
                                  "source": "s"})
    refused = ("error" in r and r["error"]["code"] == -32602) or               r.get("result", {}).get("isError") is True
    assert refused, "a read-only server accepted a write"
    assert snapshot(home) == before


# --- framing ------------------------------------------------------------

def drive(server, lines: list[str]) -> list[dict]:
    out = io.StringIO()
    mcp.serve(server, io.StringIO("".join(l + "\n" for l in lines)), out)
    return [json.loads(l) for l in out.getvalue().splitlines() if l.strip()]


def test_one_message_per_line_in_and_out(server):
    replies = drive(server, [json.dumps(request("tools/list", rid=1)),
                             json.dumps(request("server/discover", rid=2))])
    assert [r["id"] for r in replies] == [1, 2]


def test_a_reply_never_contains_a_raw_newline(server):
    """The framing is the line. A result holding a room full of newlines must
    still be exactly one line on the wire."""
    out = io.StringIO()
    mcp.serve(server,
              io.StringIO(json.dumps(call_request("palace_room", {"room": "orchard"}))
                          + "\n"), out)
    assert len(out.getvalue().strip().splitlines()) == 1


def call_request(name, arguments=None, rid=1):
    return request("tools/call", {"name": name, "arguments": arguments or {}}, rid)


def test_malformed_json_is_reported_and_the_server_keeps_going(server):
    replies = drive(server, ["{not json at all",
                             json.dumps(request("tools/list", rid=7))])
    assert replies[0]["error"]["code"] == -32700
    assert replies[1]["id"] == 7, "the server stopped after one bad line"


def test_a_notification_produces_no_line_at_all(server):
    assert drive(server, [json.dumps({"jsonrpc": "2.0",
                                      "method": "notifications/initialized"})]) == []


def test_a_writing_tool_does_not_leak_console_output_into_the_stream(server):
    """The CLI prints "wrote <path>" when it writes. On this transport stdout
    is the protocol: one stray line and the host sees a parse error instead of
    a result."""
    replies = drive(server, [json.dumps(call_request(
        "palace_decide", {"project": "orchard", "what": "w", "why": "y",
                          "source": "s"}))])
    assert len(replies) == 1 and "result" in replies[0]


def test_every_reply_is_valid_utf8_json_with_accents(server, home, prof):
    """A palace holds µ, ″ and every accent its owner types; the wire is UTF-8
    and must carry them without escaping into mojibake."""
    (home / "palace" / "rooms" / "orchard.md").write_text(
        (home / "palace" / "rooms" / "orchard.md").read_text(encoding="utf-8")
        .replace("## Now", "## Now\nFluxo ≈ 2 L/min num 8″ de 30 µm."),
        encoding="utf-8")
    out = text_of(call(server, "palace_room", {"room": "orchard"}))
    assert "≈" in out and "µm" in out


# --- the CLI wiring -----------------------------------------------------

def test_serve_without_mcp_asks_for_the_web_view(home, monkeypatch):
    """One `serve`, two transports. The web path must not fall through into
    the MCP loop, and vice versa."""
    from palacelib import cli, web
    called = {}
    monkeypatch.setattr(web, "run", lambda lay, *a, **k: called.setdefault("web", lay) and 0 or 0)
    cli.main(["--palace", str(home), "serve", "--no-open"])
    assert "web" in called


def test_serve_mcp_never_lets_a_command_print_onto_the_wire(home, monkeypatch):
    """`cmd_serve` points sys.stdout at stderr for the duration, so that any
    print() anywhere in the engine cannot land in the protocol stream."""
    from palacelib import cli
    import sys as _sys
    seen = {}

    def fake_serve(server, stdin, stdout):
        seen["stdout_is_not_sys"] = stdout is not _sys.stdout
        print("a stray line from somewhere in the engine")

    monkeypatch.setattr(mcp, "serve", fake_serve)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    cli.main(["--palace", str(home), "serve", "--mcp"])
    assert seen["stdout_is_not_sys"]
