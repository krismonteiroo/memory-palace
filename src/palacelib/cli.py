"""``palace`` — the only door into the palace.

    palace setup                      the window: where it lives, which agents
    palace init [--home <path>]       the same thing, in the terminal
    palace install [--target T]       wire this machine's agents to it
    palace uninstall [--target T]     take that wiring back out
    palace doctor                     where the palace is, what is wired
    palace where [--path P]           which room owns this folder
    palace ignore --path P            this folder is not a project; stop asking
    palace new <slug> [--repo P]      open a room (+ STATE row + birth decision)
    palace archive <slug>             close a room without deleting it
    palace state --room R --status S --next N
    palace now "<text>"               rewrite the atrium's opening block
    palace decide --project P --what W --why Y --source S [--supersedes D-NNN]
    palace brief [room] [--json]      the context pack a new session needs
    palace sweep [--json]             what has stopped moving, and with whom
    palace ingest [session|--from F]  file proposals into the inbox
    palace inbox / accept / discard   read and judge them
    palace serve [--mcp]              MCP on stdio, or the web view
    palace check [--okf]              validate everything; exit 1 if broken

The words this tool writes — section names, statuses, table headers — come from
the palace's own ``profile.toml``, never from here. A command that hardcoded one
would write a file its own parser could not read back in a palace that spells it
differently.

Every mutating command takes ``--dry-run`` and prints what it *would* do. That
is tested across all of them at once, so a command added later that forgets it
fails the suite instead of your files.

Commands that touch more than one file stage every write first and commit them
together: a `new` that created the room but not the STATE row would leave a
room nothing points at, which is worse than no room.

Stdlib only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import (anchor, audit, brief as brief_mod, decisions, mcp as mcp_mod,
               hooks as hooks_mod, ingest as ingest_mod, okf,
               gui as gui_mod, profile as profile_mod, rooms,
               setup as setup_mod, state,
               sweep as sweep_mod, targets)
from .anchor import Layout, PalaceNotFound


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


class Staged:
    """Collect writes, then apply them together — or not at all."""

    def __init__(self, dry_run: bool):
        self.dry_run = dry_run
        self.writes: list[tuple[Path, str]] = []

    def add(self, path: Path, text: str) -> None:
        self.writes.append((Path(path), text))

    def commit(self) -> None:
        if self.dry_run:
            for p, _ in self.writes:
                print(f"would write {p}")
            return
        done: list[tuple[Path, bytes | None]] = []
        try:
            for p, text in self.writes:
                done.append((p, p.read_bytes() if p.exists() else None))
                _write(p, text)
        except Exception:
            for p, old in reversed(done):      # put everything back
                if old is None:
                    p.unlink(missing_ok=True)
                else:
                    p.write_bytes(old)
            raise
        for p, _ in self.writes:
            print(f"wrote {p}")


def _today() -> str:
    return dt.date.today().isoformat()


def _config_of(args):
    """Where to record the home: the subcommand's own flag wins over the
    global one, so `palace init --config X` reads the way it looks."""
    return getattr(args, "sub_config", None) or args.config


def _decisions_head(prof) -> str:
    """What an empty decision log looks like in this palace's dialect."""
    return f"# {prof.decisions.title}" + chr(10)


# Reading the palace is not a CLI concern — it lives in `audit`, so that the
# web view and the CLI read through exactly one implementation.
_read = audit.read
_load_rooms = audit.load_rooms
_state = audit.load_state


# ---------------------------------------------------------------- commands

def _ask(prompt: str, default: str = "") -> str:
    shown = f"{prompt} [{default}]: " if default else f"{prompt}: "
    return input(shown)


def cmd_setup(args) -> int:
    """The window. Falls back to the terminal menu where there is no screen."""
    found = setup_mod.likely_homes(Path.cwd())
    default = found[0] if found else setup_mod.default_home_for(Path.cwd())
    if not gui_mod.available():
        print("no window can be opened here; using the terminal instead",
              file=sys.stderr)
        return cmd_init(argparse.Namespace(
            home="", profile=profile_mod.DEFAULT_PROFILE, dry_run=False,
            config=args.config, sub_config=None))
    report = gui_mod.run(default_home=default, found=found)
    if report is None:
        print("cancelled; nothing was written", file=sys.stderr)
        return 1
    for line in report.done:
        print(line)
    for line in report.problems:
        print(line, file=sys.stderr)
    return 0 if report.ok else 1


def cmd_init(args) -> int:
    """Make a palace where there was none, or point this machine at one.

    With `--home` it does exactly that and asks nothing — scripts and second
    machines want a flag. With nothing, it runs the menu, because the first
    time through, nobody knows yet where their memory should live.
    """
    if not args.home:
        try:
            plan = setup_mod.plan_init(
                _ask, found=setup_mod.likely_homes(Path.cwd()),
                default_home=setup_mod.default_home_for(Path.cwd()))
        except (KeyboardInterrupt, EOFError):
            print("\ncancelled; nothing was written", file=sys.stderr)
            return 1
        if plan.action == "cancel":
            print("cancelled; nothing was written", file=sys.stderr)
            return 1

        if plan.action == "adopt":
            cfg = anchor.write_config(plan.home, config_path=_config_of(args))
            print(f"using the palace at {plan.home}")
            print(f"home recorded in {cfg}")
            print("next: `palace install` to wire the agents on this machine")
            return 0

        if plan.action == "move":
            try:
                setup_mod.move_palace(plan.move_from, plan.home)
            except (setup_mod.SetupError, OSError) as e:
                print(f"init: {e}", file=sys.stderr)
                return 1
            cfg = anchor.write_config(plan.home, config_path=_config_of(args))
            print(f"palace moved to {plan.home}")
            print(f"home recorded in {cfg}")
            print("next: `palace check`, then `palace install`")
            return 0

        args.home, args.profile = str(plan.home), plan.profile

    home = Path(args.home).expanduser().resolve()
    if anchor.is_palace(home):
        print(f"{home} already holds a palace; init will not write over it. "
              f"Use `palace install --home {home}` to point this machine at it.",
              file=sys.stderr)
        return 1
    try:
        prof = profile_mod.builtin(args.profile)
    except profile_mod.ProfileError as e:
        print(str(e), file=sys.stderr)
        return 1

    lay = Layout(home, prof)
    staged = Staged(args.dry_run)
    staged.add(lay.profile_file,
               (profile_mod.BUILTIN_DIR / f"{args.profile}.toml")
               .read_text(encoding="utf-8"))
    staged.add(lay.state, state.render(state.new(prof)))
    staged.add(lay.decisions, okf.migrate_decisions(
        _decisions_head(prof) + chr(10) + prof.decisions.table.header + chr(10)
        + prof.decisions.table.rule + chr(10), prof))
    staged.add(lay.index, okf.render_index(lay, {}, 0, ""))
    staged.commit()
    if args.dry_run:
        print(f"would also create {lay.rooms_dir}")
        print(f"would record the home in "
              f"{_config_of(args) or anchor.DEFAULT_CONFIG}")
        return 0

    lay.rooms_dir.mkdir(parents=True, exist_ok=True)
    cfg = anchor.write_config(home, config_path=_config_of(args))
    print(f"palace created at {home}")
    print(f"home recorded in {cfg}")
    print("next: `palace install` to wire the agents on this machine")
    return 0


def _chosen_targets(args) -> list:
    if args.target in (None, "", "all"):
        return targets.all_targets()
    return [targets.get(args.target)]


def cmd_install(args, lay: Layout) -> int:
    """Wire the hosts on this machine to the palace we just resolved."""
    try:
        chosen = _chosen_targets(args)
    except KeyError as e:
        print(str(e).strip("\""), file=sys.stderr)
        return 1

    wired = 0
    for t in chosen:
        if not t.detect():
            print(f"{t.name}: not found on this machine — skipped")
            continue
        try:
            written = t.install(lay, dry_run=args.dry_run)
        except targets.TargetError as e:
            print(f"{t.name}: {e}", file=sys.stderr)
            return 1
        wired += 1
        verb = "would write" if args.dry_run else "wrote"
        for path in written:
            print(f"{t.name}: {verb} {path}")
    if not wired:
        print("no supported agent found on this machine; "
              "`palace brief` works anywhere in the meantime")
    return 0


def cmd_uninstall(args, lay: Layout) -> int:
    try:
        chosen = _chosen_targets(args)
    except KeyError as e:
        print(str(e).strip("\""), file=sys.stderr)
        return 1
    for t in chosen:
        touched = t.uninstall(lay, dry_run=args.dry_run)
        verb = "would remove" if args.dry_run else "removed"
        for path in touched:
            print(f"{t.name}: {verb} {path}")
        if not touched:
            print(f"{t.name}: nothing to remove")
    return 0


def cmd_hook(args, lay: Layout) -> int:
    """What a host's lifecycle hook runs. Always exits 0.

    A non-zero exit from a Stop hook is how a host decides the turn failed, and
    an unreadable payload is a thing that happens when a host changes its
    schema. Neither may be able to stop someone working, so everything here
    fails open and the reason goes to stderr.
    """
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except (ValueError, OSError) as e:
        print(f"palace hook: unreadable payload ({e})", file=sys.stderr)
        print("{}")
        return 0

    host = args.host
    try:
        if args.event == "session-start":
            reply = hooks_mod.on_session_start(lay, payload, host=host)
        else:
            reply = hooks_mod.on_stop(
                lay, payload,
                evidence=hooks_mod.evidence_for(hooks_mod.cwd_of(payload)),
                autoclose=lay.profile.autoclose, host=host)
    except Exception as e:                      # noqa: BLE001 — fail open
        print(f"palace hook: {type(e).__name__}: {e}", file=sys.stderr)
        reply = {}

    print(json.dumps(reply or {}, ensure_ascii=False))
    return 0


def cmd_doctor(args, lay: Layout) -> int:
    """Answer "is any of this working?" and change nothing while doing it.

    Whoever runs this is usually already suspecting something is wrong, so it
    reports plainly and exits non-zero when the palace itself does not check
    out.
    """
    print(f"palace:  {lay.home}")
    print(f"profile: {lay.profile.language} ({lay.profile_file.name}"
          f"{'' if lay.profile_file.exists() else ' — absent, using the default'})")
    rooms_found = len(list(lay.rooms_dir.glob('*.md'))) if lay.rooms_dir.exists() else 0
    print(f"rooms:   {rooms_found}")

    print("agents:")
    for t in targets.all_targets():
        st = t.status(lay)
        if not st.present:
            note = "host not found on this machine"
        elif st.installed:
            note = f"installed → {st.where}"
        else:
            note = "host found, not installed — run `palace install`"
        print(f"  {t.name}: {note}")

    if not any(t.status(lay).installed for t in targets.all_targets()):
        print("  nothing is wired on this machine — `palace brief` still works, "
              "and `palace install` sets the rest up")

    problems = audit.problems(lay)
    if problems:
        print(f"palace check: {len(problems)} problem(s)")
        for p in problems:
            print(f"  {p}")
        return 1
    print("palace check: ok")
    return 0


def cmd_where(args, lay: Layout) -> int:
    target = Path(args.path or Path.cwd()).resolve()
    ignored = {l.strip() for l in _read(lay.ignored).splitlines() if l.strip()}
    if str(target) in ignored:
        print(f"{target}: ignored — you already said this is not a project")
        return 0
    for slug, room in _load_rooms(lay).items():
        if room.repo and Path(room.repo).resolve() == target:
            print(f"{target}: room '{slug}' (status {room.status or '?'})")
            return 0
    print(f"{target}: no room. `palace new <slug> --repo {target}` to open one, "
          f"or `palace ignore --path {target}` to stop being asked.")
    return 0


def cmd_ignore(args, lay: Layout) -> int:
    target = str(Path(args.path or Path.cwd()).resolve())
    current = _read(lay.ignored)
    if target in current.splitlines():
        print(f"{target} was already ignored")
        return 0
    st = Staged(args.dry_run)
    st.add(lay.ignored, current + ("" if current.endswith("\n") or not current else "\n")
           + target + "\n")
    st.commit()
    return 0


def cmd_new(args, lay: Layout) -> int:
    slug = anchor.slugify(args.slug)
    room_path = lay.room(slug)
    if room_path.exists():
        print(f"room '{slug}' already exists at {room_path}", file=sys.stderr)
        return 1

    prof = lay.profile
    room = rooms.new(slug, updated=_today(), profile=prof,
                     status=args.status or prof.statuses.active,
                     repo=args.repo or "")
    st = state.upsert(_state(lay), slug, args.status or prof.statuses.active,
                      args.next or prof.phrases.default_next)
    dec_text, dec_id = decisions.add(
        _read(lay.decisions, _decisions_head(prof)), prof, date=_today(),
        project=slug,
        what=prof.phrases.birth_what.format(slug=slug),
        why=args.why or prof.phrases.birth_why.format(
            origin=args.origin or prof.phrases.origins[-1]),
        source=args.source or prof.phrases.birth_source)
    room = rooms.set_section(room, prof.floor_plan.decisions, f"- {dec_id}")

    staged = Staged(args.dry_run)
    staged.add(room_path, rooms.render(room))
    staged.add(lay.state, state.render(st))
    staged.add(lay.decisions, dec_text)
    staged.commit()
    if not args.dry_run:
        print(f"room '{slug}' opened; birth decision {dec_id}")
    return 0


def cmd_archive(args, lay: Layout) -> int:
    slug = anchor.slugify(args.slug)
    path = lay.room(slug)
    if not path.exists():
        print(f"no room '{slug}' to archive", file=sys.stderr)
        return 1
    room = rooms.parse(path.read_text(encoding="utf-8"), lay.profile.floor_plan)
    room = rooms.touch(room, _today())
    room = rooms.replace_status(room,
                                args.status or lay.profile.statuses.closed,
                                lay.profile)
    staged = Staged(args.dry_run)
    staged.add(path, rooms.render(room))
    staged.add(lay.state, state.render(state.remove(_state(lay), slug)))
    staged.commit()
    return 0


def cmd_state(args, lay: Layout) -> int:
    st = state.upsert(_state(lay), anchor.slugify(args.room), args.status, args.next)
    staged = Staged(args.dry_run)
    staged.add(lay.state, state.render(st))
    staged.commit()
    return 0


def cmd_now(args, lay: Layout) -> int:
    staged = Staged(args.dry_run)
    staged.add(lay.state, state.render(state.set_now(_state(lay), args.text)))
    staged.commit()
    return 0


def cmd_decide(args, lay: Layout) -> int:
    current = _read(lay.decisions, _decisions_head(lay.profile))
    if args.supersedes:
        # the old row is never erased: both stay, linked, so why something
        # changed stays readable beside what is true now
        text, new_id = decisions.supersede(
            current, lay.profile, args.supersedes, date=args.date or _today(),
            project=args.project, what=args.what, why=args.why,
            source=args.source)
    else:
        text, new_id = decisions.add(
            current, lay.profile, date=args.date or _today(),
            project=args.project, what=args.what, why=args.why,
            source=args.source)
    staged = Staged(args.dry_run)
    staged.add(lay.decisions, text)
    staged.commit()
    if not args.dry_run:
        print(new_id)
    return 0


def cmd_brief(args, lay: Layout) -> int:
    """The context pack, for a session that is starting rather than ending."""
    try:
        pack = brief_mod.build(lay, args.room or "")
    except KeyError:
        known = brief_mod.known_rooms(lay)
        print(f"no room {args.room!r}. Rooms here: {', '.join(known) or '(none)'}",
              file=sys.stderr)
        return 1
    if args.json:
        import json
        print(json.dumps(brief_mod.as_dict(pack), ensure_ascii=False, indent=2))
    else:
        print(brief_mod.as_text(pack, lay))
    return 0


def cmd_serve(args, lay: Layout) -> int:
    """Serve the palace — over MCP to agents, or over HTTP to a browser."""
    if not args.mcp:
        from . import web
        return web.run(lay, args.host, args.port, open_browser=not args.no_open)

    # stdout is the protocol from here on: nothing else may write to it
    server = mcp_mod.Server(lay, read_only=args.read_only)
    real_stdout, sys.stdout = sys.stdout, sys.stderr
    try:
        mcp_mod.serve(server, sys.stdin, real_stdout)
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout = real_stdout
    return 0


def cmd_ingest(args, lay: Layout) -> int:
    """File proposals. Writes only into the inbox, where nothing is true yet."""
    try:
        if args.source == "session":
            found = ingest_mod.from_session(lay, dt.date.today())
        elif args.from_file:
            found = ingest_mod.from_file(lay, Path(args.from_file))
        else:
            print("say where from: `--from <file.json>` or the `session` source",
                  file=sys.stderr)
            return 1
    except ingest_mod.IngestError as e:
        print(str(e), file=sys.stderr)
        return 1

    existing = {p.id for p in ingest_mod.pending(lay)}
    staged = Staged(args.dry_run)
    filed = 0
    for p in found:
        if p.id in existing:
            continue              # a feeder on a schedule re-runs; that is fine
        staged.add(ingest_mod.path_of(lay, p.id),
                   json.dumps(ingest_mod.file_proposal(p, dt.date.today()),
                              ensure_ascii=False, indent=2) + chr(10))
        filed += 1
    staged.commit()
    if not args.dry_run:
        print(f"{filed} proposal(s) filed; `palace inbox` to read them"
              if filed else "nothing new to propose")
    return 0


def cmd_inbox(args, lay: Layout) -> int:
    waiting = ingest_mod.pending(lay)
    if args.show:
        for p in waiting:
            if p.id == args.show:
                print(json.dumps(ingest_mod.file_proposal(p, dt.date.today()),
                                 ensure_ascii=False, indent=2))
                return 0
        print(f"no proposal {args.show!r}", file=sys.stderr)
        return 1
    if not waiting:
        print("nothing waiting in the inbox")
        return 0
    for p in waiting:
        print(f"{p.id}  {p.kind:<10} {p.room or '-':<16} {p.source:<10} "
              f"{p.summary()}")
        if p.evidence:
            print(f"{'':<14}from: {p.evidence}")
    print("\n`palace accept <id>` to apply one, "
          "`palace discard <id>` to drop it")
    return 0


def cmd_accept(args, lay: Layout) -> int:
    waiting = {p.id: p for p in ingest_mod.pending(lay)}
    p = waiting.get(args.id)
    if p is None:
        print(f"no proposal {args.id!r}. Waiting: "
              f"{', '.join(sorted(waiting)) or '(none)'}", file=sys.stderr)
        return 1
    try:
        writes, said = ingest_mod.apply(lay, p, dt.date.today())
    except (KeyError, ValueError) as e:
        print(f"accept: {e}", file=sys.stderr)
        return 1

    staged = Staged(args.dry_run)
    for path, text in writes:
        staged.add(path, text)
    staged.commit()
    if args.dry_run:
        print(f"would accept {p.id}: {said}")
        return 0
    # only once the writes landed: a proposal that vanished with its work
    # half-applied is one nobody can retry
    ingest_mod.path_of(lay, p.id).unlink(missing_ok=True)
    print(f"accepted {p.id}: {said}")
    return 0


def cmd_discard(args, lay: Layout) -> int:
    path = ingest_mod.path_of(lay, args.id)
    if not path.exists():
        print(f"no proposal {args.id!r}", file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"would discard {args.id}")
        return 0
    path.unlink()
    print(f"discarded {args.id}")
    return 0


def cmd_sweep(args, lay: Layout) -> int:
    """What has stopped moving. Reads everything, writes nothing."""
    found = sweep_mod.run(lay)
    if args.json:
        print(json.dumps(sweep_mod.as_dict(found), ensure_ascii=False, indent=2))
    else:
        print(sweep_mod.as_text(found, lay))
    return 0


def cmd_check(args, lay: Layout) -> int:
    found = audit.problems(lay)
    if getattr(args, "okf", False):
        found += audit.okf_problems(lay)
    for p in found:
        print(p)
    print(f"{len(found)} problem(s)" if found else "palace ok")
    return 1 if found else 0


def cmd_index(args, lay: Layout) -> int:
    """Rewrite the OKF bundle index from the rooms as they are now."""
    staged = Staged(args.dry_run)
    staged.add(lay.index, audit.expected_index(lay))
    staged.commit()
    return 0


def cmd_migrate(args, lay: Layout) -> int:
    """Bring a palace up to OKF without touching a word anyone wrote.

    Everything is staged and committed together: a half-migrated bundle, some
    rooms with `timestamp` and some with `updated`, is harder to reason about
    than one that was never migrated at all.
    """
    plan = lay.profile.floor_plan
    staged = Staged(args.dry_run)
    touched: list[str] = []

    for slug, room in sorted(_load_rooms(lay).items()):
        after = okf.migrate_room(room, plan)
        if rooms.render(after) != rooms.render(room):
            staged.add(lay.room(slug), rooms.render(after))
            touched.append(slug)

    current = _read(lay.decisions)
    if current.strip():
        upgraded = okf.migrate_decisions(current, lay.profile)
        if upgraded != current:
            staged.add(lay.decisions, upgraded)
            touched.append("decisions.md")

    if not staged.writes and _read(lay.index) == audit.expected_index(lay):
        print("already conformant with OKF " + okf.OKF_VERSION)
        return 0

    # the index is rebuilt from the migrated rooms, not the ones on disk
    staged.add(lay.index, _index_after(lay, staged))
    staged.commit()
    if not args.dry_run:
        print(f"OKF {okf.OKF_VERSION}: "
              f"{len(touched)} file(s) migrated; index rewritten")
    return 0


def _index_after(lay: Layout, staged: "Staged") -> str:
    """The index as it will read once the staged writes land.

    Generating it from the files still on disk would describe a palace that is
    about to stop existing — and `palace check` would then call the brand-new
    index stale.
    """
    pending = {p: text for p, text in staged.writes}
    room_map = dict(_load_rooms(lay))
    for path, text in pending.items():
        if path.parent == lay.rooms_dir:
            room_map[path.stem] = rooms.parse(text, lay.profile.floor_plan)
    dec_text = pending.get(lay.decisions, _read(lay.decisions))
    rows = decisions.parse(dec_text, lay.profile)
    return okf.render_index(lay, room_map, len(rows), rows[-1].id if rows else "")


# ---------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="palace")
    ap.add_argument("--palace", help="palace home (overrides every other source)")
    ap.add_argument("--demo", action="store_true",
                    help="use the example palace that ships with the engine")
    ap.add_argument("--config", help="path to palace.json")
    sub = ap.add_subparsers(dest="command", required=True)

    def mutating(p):
        p.add_argument("--dry-run", action="store_true",
                       help="print what would change; write nothing")
        return p

    p = sub.add_parser("setup")
    p.set_defaults(func=cmd_setup, needs_palace=False)

    p = mutating(sub.add_parser("init"))
    p.add_argument("--home",
                   help="where this palace's content will live; omit to be asked")
    p.add_argument("--profile", default=profile_mod.DEFAULT_PROFILE,
                   help="the dialect it will speak (default: "
                        f"{profile_mod.DEFAULT_PROFILE})")
    p.add_argument("--config", dest="sub_config",
                   help="where to record the home (default ~/.claude/palace.json)")
    p.set_defaults(func=cmd_init, needs_palace=False)

    p = mutating(sub.add_parser("install"))
    p.add_argument("--target", help="one agent, or all of them (default)")
    p.set_defaults(func=cmd_install)

    p = mutating(sub.add_parser("uninstall"))
    p.add_argument("--target")
    p.set_defaults(func=cmd_uninstall)

    p = sub.add_parser("hook")
    p.add_argument("event", choices=["stop", "session-start"])
    p.add_argument("--host", default="claude", choices=["claude", "antigravity"])
    p.set_defaults(func=cmd_hook)

    p = sub.add_parser("doctor")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("where")
    p.add_argument("--path")
    p.set_defaults(func=cmd_where)

    p = mutating(sub.add_parser("ignore"))
    p.add_argument("--path")
    p.set_defaults(func=cmd_ignore)

    p = mutating(sub.add_parser("new"))
    p.add_argument("slug")
    p.add_argument("--repo")
    # no `choices=` here: the vocabulary lives in the palace being written to,
    # and the parser is built before any palace has been resolved. An unknown
    # status is refused by rooms.new against the real profile instead.
    p.add_argument("--status", default="",
                   help="default: the profile's active status")
    p.add_argument("--next")
    p.add_argument("--why")
    p.add_argument("--source")
    p.add_argument("--origin", default="",
                   help="where the room came from, in the profile's words")
    p.set_defaults(func=cmd_new)

    p = mutating(sub.add_parser("archive"))
    p.add_argument("slug")
    p.add_argument("--status", default="",
                   help="default: the profile's closed status")
    p.set_defaults(func=cmd_archive)

    p = mutating(sub.add_parser("state"))
    p.add_argument("--room", required=True)
    p.add_argument("--status", required=True)
    p.add_argument("--next", required=True)
    p.set_defaults(func=cmd_state)

    p = mutating(sub.add_parser("now"))
    p.add_argument("text")
    p.set_defaults(func=cmd_now)

    p = mutating(sub.add_parser("decide"))
    p.add_argument("--project", required=True)
    p.add_argument("--what", required=True)
    p.add_argument("--why", required=True)
    p.add_argument("--source", required=True)
    p.add_argument("--date")
    p.add_argument("--supersedes", metavar="D-NNN",
                   help="replace an earlier decision; both rows stay, linked")
    p.set_defaults(func=cmd_decide)

    p = sub.add_parser("serve")
    p.add_argument("--mcp", action="store_true",
                   help="speak MCP on stdin/stdout instead of serving a page")
    p.add_argument("--read-only", action="store_true",
                   help="offer only the tools that cannot write")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8777)
    p.add_argument("--no-open", action="store_true")
    p.set_defaults(func=cmd_serve)

    p = mutating(sub.add_parser("ingest"))
    p.add_argument("source", nargs="?", default="",
                   help="a built-in source (`session`), or omit and use --from")
    p.add_argument("--from", dest="from_file",
                   help="a feed file in the documented proposal shape")
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("inbox")
    p.add_argument("--show", help="print one proposal in full")
    p.set_defaults(func=cmd_inbox)

    p = mutating(sub.add_parser("accept"))
    p.add_argument("id")
    p.set_defaults(func=cmd_accept)

    p = mutating(sub.add_parser("discard"))
    p.add_argument("id")
    p.set_defaults(func=cmd_discard)

    p = sub.add_parser("sweep")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_sweep)

    p = sub.add_parser("brief")
    p.add_argument("room", nargs="?",
                   help="a room slug; omit for the atrium")
    p.add_argument("--json", action="store_true",
                   help="the same facts as fields, for a program")
    p.set_defaults(func=cmd_brief)

    p = mutating(sub.add_parser("check"))
    p.add_argument("--okf", action="store_true",
                   help="also check OKF conformance, as a stranger's reader "
                        "would see it")
    p.set_defaults(func=cmd_check)

    p = mutating(sub.add_parser("index"))
    p.set_defaults(func=cmd_index)

    p = mutating(sub.add_parser("migrate"))
    p.set_defaults(func=cmd_migrate)
    return ap


def _utf8_output() -> None:
    """Say what the palace holds, whatever the console was set to.

    A Windows console arrives as cp1252, and a palace holds µ, ″, ≈ and every
    accent its owner types. Printing one of those killed `palace brief`
    outright — not garbled it, killed it, because UnicodeEncodeError is raised
    by the write. A command whose whole job is to be piped into another tool
    cannot be stopped by a character the terminal happens not to draw.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):       # a stream that cannot be retuned
            pass


#: a palace that travels with the code, so a fresh clone has something to open
EXAMPLE_PALACE = Path(__file__).resolve().parents[2] / "examples" / "demo-palace"


def main(argv=None) -> int:
    _utf8_output()
    args = build_parser().parse_args(argv)
    if getattr(args, "demo", False):
        # before resolution, so --demo behaves exactly like pointing --palace
        # at the example: one code path, not a second kind of palace
        args.palace = str(EXAMPLE_PALACE)
    if not getattr(args, "dry_run", False):
        args.dry_run = getattr(args, "dry_run", False)
    if getattr(args, "needs_palace", True) is False:
        # `install` resolves nothing itself, but it still validates what it was
        # handed — and a bad --home has to read as a refusal, not a traceback
        try:
            return args.func(args)
        except PalaceNotFound as e:
            print(str(e), file=sys.stderr)
            return 2
    try:
        home = anchor.resolve(explicit=args.palace, config_path=args.config)
    except PalaceNotFound as e:
        print(str(e), file=sys.stderr)
        return 2
    try:
        return args.func(args, Layout(home))
    except (OSError, ValueError, KeyError) as e:
        # a staged commit already rolled itself back; report and fail cleanly
        print(f"{args.command}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
