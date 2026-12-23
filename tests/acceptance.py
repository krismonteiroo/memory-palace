"""End-to-end acceptance run — `python tests/acceptance.py`.

Not the unit suite, and not a replacement for it. This drives the installed
`palace` command the way a person and an agent actually drive it: a palace made
from nothing, a project lived through, a host wired and unwired, an MCP client
talking over a pipe, a lifecycle hook fed the payload its host really sends.

It earns its keep by finding what unit tests structurally cannot. On its first
run it caught the nudge going silent for a whole day after a checkpoint,
because the room's date and the journal row's date were both "today" — no unit
test could see that, since each value was correct in isolation and only their
comparison was wrong.

Everything that writes happens in a throwaway home with a throwaway
`USERPROFILE`, so the machine running it is never touched. Set `PALACE_GOLDEN`
to a real, lived-in palace and the last section reads it — only reads it, and
asserts afterwards that not one modification time changed.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

#: A real, lived-in palace to read — never to write. Optional: a fixture is
#: written by whoever wrote the test and so contains the cases they thought of.
#: A palace that has been used for months contains the other ones.
REAL = Path(os.environ["PALACE_GOLDEN"]) if os.environ.get("PALACE_GOLDEN") \
    else None
ENGINE = Path(__file__).resolve().parents[1]
PY = sys.executable

# the console here is cp1252 — the same thing that killed `palace brief`
for _s in (sys.stdout, sys.stderr):
    getattr(_s, 'reconfigure', lambda **k: None)(encoding='utf-8',
                                                 errors='replace')

results: list[tuple[str, bool, str]] = []
SECTION = []


def section(name: str) -> None:
    SECTION.append(name)
    print(f"\n── {name} " + "─" * max(0, 58 - len(name)))


def check(label: str, ok: bool, detail: str = "") -> bool:
    results.append((f"{SECTION[-1]} · {label}", bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}" + (f"  — {detail}" if detail else ""))
    return bool(ok)


def palace(*args, home: Path | None = None, cwd: Path | None = None,
           stdin: str = "", env_extra: dict | None = None):
    cmd = [PY, "-m", "palacelib"]
    if home is not None:
        cmd += ["--palace", str(home)]
    cmd += list(args)
    env = {**os.environ, "PYTHONPATH": str(ENGINE / "src")}
    if env_extra:
        env.update(env_extra)
    return subprocess.run(cmd, cwd=str(cwd or ENGINE), input=stdin,
                          capture_output=True, text=True, encoding="utf-8",
                          env=env, timeout=120)


def main() -> int:
    sandbox = Path(tempfile.mkdtemp(prefix="palace-accept-"))
    fake_home = sandbox / "home"
    (fake_home / ".claude").mkdir(parents=True)
    (fake_home / ".gemini" / "config").mkdir(parents=True)
    hostenv = {"USERPROFILE": str(fake_home), "HOME": str(fake_home)}
    home = sandbox / "memory"

    # ================================================= 1. making a palace
    section("Making a palace")
    r = palace("init", "--home", str(home), "--profile", "pt-BR",
               "--config", str(sandbox / "palace.json"))
    check("palace init exits 0", r.returncode == 0, r.stderr.strip()[:70])
    check("the atrium exists", (home / "STATE.md").exists())
    check("the bundle index exists", (home / "palace" / "index.md").exists())
    check("it speaks the dialect asked for",
          'language = "pt-BR"' in (home / "palace" / "profile.toml")
          .read_text(encoding="utf-8"))
    r = palace("check", "--okf", home=home)
    check("a brand-new palace is OKF-conformant", r.returncode == 0,
          r.stdout.strip()[:70])

    # ================================================= 2. a project's life
    section("A project, from birth to archive")
    work = sandbox / "work"
    work.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=work, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=work,
                   capture_output=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=work,
                   capture_output=True)
    (work / "a.txt").write_text("one\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=work, capture_output=True)
    subprocess.run(["git", "commit", "-qm", "first"], cwd=work,
                   capture_output=True)

    r = palace("new", "bancada", "--repo", str(work), home=home)
    check("palace new opens a room", r.returncode == 0, r.stderr.strip()[:70])
    check("the room files its own birth decision", "D-001" in r.stdout)

    r = palace("where", "--path", str(work), home=home)
    check("the folder now answers to the room", "bancada" in r.stdout)

    r = palace("decide", "--project", "bancada",
               "--what", "fresa de 3 mm em vez de 2 mm",
               "--why", "a de 2 mm quebrou nas duas primeiras passadas",
               "--source", "bancada, 23/12", home=home)
    check("a decision is recorded with its reason", r.returncode == 0,
          r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "")

    # write a snapshot with a declared ball, as a person would
    room_file = home / "palace" / "rooms" / "bancada.md"
    text = room_file.read_text(encoding="utf-8")
    text = text.replace(
        "## Agora\n\n",
        "## Agora\n\n### Track 1 · Usinagem\n\n"
        "**Fresa**: trocada para 3 mm; µm de folga medido em 8″ "
        "`ball:Ana since:2026-11-01`\n\n"
        "**Acabamento**: esperando a amostra `ball:eu`\n\n")
    text = text.replace("- D-001", "- D-001\n- D-002")
    room_file.write_text(text, encoding="utf-8")
    r = palace("check", home=home)
    check("a hand-edited room still checks out", r.returncode == 0,
          r.stdout.strip()[:70])

    r = palace("state", "--room", "bancada", "--status", "fresa trocada",
               "--next", "cobrar a amostra da Ana", home=home)
    check("the atrium row is written", r.returncode == 0)

    # ================================================= 3. the brief
    section("The context pack")
    r = palace("brief", "bancada", home=home)
    out = r.stdout
    check("brief exits 0", r.returncode == 0, r.stderr.strip()[:70])
    for needed in ("## Now", "## In the atrium", "## Room", "## Decisions"):
        check(f"it carries {needed!r}", needed in out)
    check("it quotes the decision's reason",
          "quebrou nas duas primeiras passadas" in out)
    check("it survives µ and 8″ on this console", "µm" in out and "8″" in out)
    r = palace("brief", "bancada", "--json", home=home)
    try:
        data = json.loads(r.stdout)
        check("the JSON form parses", True)
        check("it names the cited decisions",
              [d["id"] for d in data["decisions"]] == ["D-001", "D-002"])
    except ValueError as e:
        check("the JSON form parses", False, str(e)[:60])

    r = palace("brief", "nao-existe", home=home)
    check("an unknown room fails and lists the real ones",
          r.returncode != 0 and "bancada" in r.stderr)

    # ================================================= 4. the sweep
    section("What has stopped moving")
    r = palace("sweep", "--json", home=home)
    data = json.loads(r.stdout)
    check("the declared ball is chased",
          any(w["ball"] == "Ana" and w["declared"] for w in data["stale"]),
          f"{len(data['stale'])} stale")
    check("my own ball is on a different list",
          any(w["title"] == "Acabamento" for w in data["mine"]))
    r = palace("sweep", home=home)
    check("the text form names the person", "Ana" in r.stdout)

    # ================================================= 5. MCP
    section("MCP, as a host speaks it")
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-11-25", "capabilities": {}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "server/discover",
         "params": {"_meta": {"io.modelcontextprotocol/protocolVersion":
                              "2026-07-28",
                              "io.modelcontextprotocol/clientCapabilities": {}}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "palace_search", "arguments": {"query": "fresa"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
         "params": {"name": "palace_decide",
                    "arguments": {"project": "bancada", "what": "via MCP",
                                  "why": "porque sim", "source": "teste"}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
         "params": {"name": "palace_brief", "arguments": {"room": "fantasma"}}},
        "{ not json at all",
        {"jsonrpc": "2.0", "id": 7, "method": "palace/teleport", "params": {}},
    ]
    payload = "".join((r if isinstance(r, str) else json.dumps(r)) + "\n"
                      for r in reqs)
    r = palace("serve", "--mcp", home=home, stdin=payload)
    lines = [l for l in r.stdout.splitlines() if l.strip()]
    by_id = {}
    parse_errors = []
    for line in lines:
        m = json.loads(line)
        (parse_errors if m.get("id") is None else by_id).__setitem__(
            m.get("id", len(parse_errors)), m) if m.get("id") is not None \
            else parse_errors.append(m)
    check("the legacy handshake is answered",
          by_id.get(1, {}).get("result", {}).get("protocolVersion") == "2025-11-25")
    check("the notification produced no line", 2 in by_id and len(lines) == 8,
          f"{len(lines)} lines")
    check("server/discover lists the versions",
          "2026-07-28" in by_id.get(2, {}).get("result", {})
          .get("protocolVersions", []))
    names = [t["name"] for t in by_id.get(3, {}).get("result", {}).get("tools", [])]
    check("four tools are offered", len(names) == 4, ", ".join(names))
    check("search finds the room's text",
          "fresa" in by_id.get(4, {}).get("result", {})
          .get("content", [{}])[0].get("text", "").lower())
    check("a write through MCP lands",
          "D-00" in by_id.get(5, {}).get("result", {})
          .get("content", [{}])[0].get("text", ""))
    check("an unknown room is a tool error, not a protocol one",
          by_id.get(6, {}).get("result", {}).get("isError") is True)
    check("malformed JSON is reported and the server lives",
          any(m.get("error", {}).get("code") == -32700 for m in parse_errors)
          and 7 in by_id)
    check("an unknown method is -32601",
          by_id.get(7, {}).get("error", {}).get("code") == -32601)
    check("nothing but JSON reached stdout",
          all(l.startswith("{") for l in lines))

    # ================================================= 6. the hooks
    section("Memory that keeps itself")
    (work / "b.txt").write_text("changed\n", encoding="utf-8")

    stop_claude = json.dumps({"session_id": "accept-1", "cwd": str(work),
                              "hook_event_name": "Stop",
                              "permission_mode": "default"})
    r = palace("hook", "stop", home=home, stdin=stop_claude)
    check("the Stop hook exits 0", r.returncode == 0, r.stderr.strip()[:60])
    reply = json.loads(r.stdout or "{}")
    check("it nudges about the unrecorded work",
          "checkpoint" in json.dumps(reply).lower())
    check("it does not hold the turn open on `nudge`",
          reply.get("continue") is not True)

    journal = list((home / "palace" / "journal").glob("*.jsonl"))
    rows = [json.loads(l) for l in journal[0].read_text(encoding="utf-8")
            .splitlines() if l.strip()] if journal else []
    check("the journal recorded one row", len(rows) == 1, f"{len(rows)} rows")
    check("the row holds only observable fact",
          rows and rows[0]["room"] == "bancada" and "summary" not in rows[0])

    palace("hook", "stop", home=home, stdin=stop_claude)
    palace("hook", "stop", home=home, stdin=stop_claude)
    rows = [json.loads(l) for l in journal[0].read_text(encoding="utf-8")
            .splitlines() if l.strip()]
    check("three turns are still one row", len(rows) == 1, f"{len(rows)} rows")
    check("the turn count went up", rows[0].get("turns") == 3,
          str(rows[0].get("turns")))

    start = json.dumps({"session_id": "accept-2", "cwd": str(work),
                        "hook_event_name": "SessionStart"})
    r = palace("hook", "session-start", home=home, stdin=start)
    nudge = json.loads(r.stdout or "{}")
    text = nudge.get("hookSpecificOutput", {}).get("additionalContext", "")
    check("the next session is told what is unrecorded", "bancada" in text)
    check("it counts one session, not three turns", "1 session" in text, text[:60])

    r = palace("hook", "session-start", home=home, stdin=json.dumps(
        {"session_id": "x", "cwd": str(sandbox), "hook_event_name": "SessionStart"}))
    check("a folder no room claims gets no nudge",
          (r.stdout or "{}").strip() in ("{}", ""))

    r = palace("hook", "stop", home=home, stdin="{ not a payload")
    check("an unreadable payload still exits 0", r.returncode == 0)

    # antigravity shape
    r = palace("hook", "stop", "--host", "antigravity", home=home,
               stdin=json.dumps({"conversationId": "ag-1", "cwd": str(work),
                                 "hookEventName": "Stop",
                                 "continuationActive": False}))
    ag = json.loads(r.stdout or "{}")
    check("antigravity gets its own shape",
          "injectSteps" in ag or ag.get("decision") == "continue",
          json.dumps(ag)[:60])

    # ================================================= 7. the inbox
    section("Proposals, and the judgement that stays yours")
    feed = sandbox / "feed.json"
    feed.write_text(json.dumps([{
        "source": "mailflow", "room": "bancada", "kind": "decision",
        "evidence": "mail 12, 23/12",
        "payload": {"what": "pedir a amostra por escrito",
                    "why": "a combinação verbal se perdeu duas vezes",
                    "source": "Ana, 23/12"}}]), encoding="utf-8")
    before = (home / "palace" / "decisions.md").read_text(encoding="utf-8")
    r = palace("ingest", "--from", str(feed), home=home)
    check("a proposal is filed", r.returncode == 0, r.stdout.strip()[:60])
    check("it changed no decision yet",
          (home / "palace" / "decisions.md").read_text(encoding="utf-8") == before)
    r = palace("inbox", home=home)
    pid = next((w.split()[0] for w in r.stdout.splitlines()
                if w.startswith("p-")), "")
    check("the inbox lists it with its source", "mailflow" in r.stdout and pid)
    r = palace("ingest", "--from", str(feed), home=home)
    r2 = palace("inbox", home=home)
    check("re-running the feeder does not duplicate it",
          r2.stdout.count("p-") == 1)
    r = palace("accept", pid, home=home)
    check("accepting records the decision", r.returncode == 0,
          r.stdout.strip()[:60])
    check("the decision is now in the log",
          "pedir a amostra por escrito" in
          (home / "palace" / "decisions.md").read_text(encoding="utf-8"))

    # ================================================= 8. install round trip
    section("Wiring a machine, and unwiring it")
    env = dict(hostenv)
    before_tree = {p.relative_to(fake_home).as_posix(): p.read_bytes()
                   for p in fake_home.rglob("*") if p.is_file()}
    r = palace("install", home=home, env_extra=env)
    check("install wires what it finds", r.returncode == 0, r.stdout.strip()[:60])
    after = {p.relative_to(fake_home).as_posix() for p in fake_home.rglob("*")
             if p.is_file()}
    check("the Claude anchor was written", ".claude/CLAUDE.md" in after)
    check("the skill was placed", ".claude/skills/checkpoint/SKILL.md" in after)
    check("the hooks were registered", ".claude/settings.json" in after)
    check("the Antigravity plugin was built",
          ".gemini/config/plugins/memory-palace/plugin.json" in after)
    r = palace("doctor", home=home, env_extra=env)
    check("doctor reports both wired",
          r.stdout.count("installed →") == 2, r.stdout.strip()[-60:])
    r = palace("uninstall", home=home, env_extra=env)
    now_tree = {p.relative_to(fake_home).as_posix(): p.read_bytes()
                for p in fake_home.rglob("*") if p.is_file()}
    check("uninstall restores the host byte for byte", now_tree == before_tree,
          f"{len(set(now_tree) ^ set(before_tree))} files differ")

    # ================================================= 9. the web view
    section("Reading it in a browser")
    proc = subprocess.Popen(
        [PY, "-m", "palacelib", "--palace", str(home), "serve",
         "--port", "8891", "--no-open"],
        cwd=str(ENGINE), env={**os.environ, "PYTHONPATH": str(ENGINE / "src")},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        page = ""
        for _ in range(60):
            try:
                page = urllib.request.urlopen(
                    "http://127.0.0.1:8891/", timeout=1).read().decode("utf-8")
                break
            except Exception:
                pass
        check("the atrium page renders", "bancada" in page)
        room_page = urllib.request.urlopen(
            "http://127.0.0.1:8891/room/bancada", timeout=2).read().decode("utf-8")
        check("the room page shows the declared owner", "with Ana" in room_page)
        check("the raw marker is not printed twice",
              "ball:Ana" not in room_page)
        check("the document declares the palace's language",
              'lang="pt-BR"' in room_page)
        code = 0
        try:
            urllib.request.urlopen("http://127.0.0.1:8891/room/../../STATE",
                                   timeout=2)
        except urllib.error.HTTPError as e:
            code = e.code
        check("a slug is never a path", code == 404, str(code))
    finally:
        proc.terminate()

    # ================================================= 10. the real palace
    if REAL is None or not (REAL / "palace").is_dir():
        section("A lived-in palace")
        print("  SKIP  set PALACE_GOLDEN=<path> to read one")
        shutil.rmtree(sandbox, ignore_errors=True)
        return _verdict()
    section("The real palace, read only")
    mtimes = {p: p.stat().st_mtime_ns for p in REAL.rglob("*") if p.is_file()}
    r = palace("check", home=REAL)
    check("palace check is clean", r.returncode == 0, r.stdout.strip()[:70])
    r = palace("brief", "primo", home=REAL)
    check("a brief of a real room is substantial", len(r.stdout) > 10_000,
          f"{len(r.stdout)} chars")
    check("it is not an incomplete brief", "Incomplete brief" not in r.stdout)
    r = palace("sweep", "--json", home=REAL)
    data = json.loads(r.stdout)
    check("the sweep names people who owe a reply",
          len(data["stale"]) >= 3,
          ", ".join(sorted({w["ball"] for w in data["stale"]})))
    after_m = {p: p.stat().st_mtime_ns for p in REAL.rglob("*") if p.is_file()}
    check("reading it changed nothing", after_m == mtimes)

    shutil.rmtree(sandbox, ignore_errors=True)
    return _verdict()


def _verdict() -> int:
    bad = [name for name, ok, _ in results if not ok]
    print("\n" + "═" * 64)
    print(f"  {len(results) - len(bad)}/{len(results)} passed")
    for name in bad:
        print(f"  FAILED  {name}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
