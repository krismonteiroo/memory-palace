"""Finding the palace from anywhere on the machine.

The v2 requirement in one module: a session opened in any folder — a project
repo, a scratch directory, a different machine — must reach the same palace.
So the content root is never derived from "where the code lives"; it is
resolved, in this order:

1. an explicit ``--palace <path>``
2. the ``PALACE_HOME`` environment variable
3. ``~/.claude/palace.json``, written by ``palace install``
4. walking up from the current directory for a folder containing ``palace/``

and if none of those produce a real palace, it raises instead of guessing.
That last part is the lesson from the mail engine: when a path silently fell
through to a different root, the system rebuilt a whole parallel state and
nobody noticed for hours. A palace that quietly picks the wrong home would
split the memory in two the same way.

Stdlib only, by design: this module has to import on a bare machine, before
anything is installed.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import profile as profile_mod

ENV_VAR = "PALACE_HOME"
DEFAULT_CONFIG = Path.home() / ".claude" / "palace.json"

#: a directory is a palace when it holds this
MARKER = "palace"


class PalaceNotFound(Exception):
    """Raised instead of guessing. Carries how to fix it."""


def is_palace(path: Path) -> bool:
    """True when ``path`` looks like a palace content root."""
    return (path / MARKER).is_dir()


def _checked(path: Path, source: str) -> Path:
    p = Path(path).expanduser().resolve()
    if not p.exists():
        raise PalaceNotFound(
            f"{source} points at {p}, which does not exist. "
            f"Fix it or re-run `palace install --home <path>`.")
    if not is_palace(p):
        raise PalaceNotFound(
            f"{source} points at {p}, which has no '{MARKER}/' directory. "
            f"Run `palace install --home <path>` to point at the right root.")
    return p


def _walk_up(start: Path) -> Path | None:
    cur = Path(start).resolve()
    for candidate in (cur, *cur.parents):
        if is_palace(candidate):
            return candidate
    return None


def resolve(explicit: str | Path | None = None,
            config_path: str | Path | None = None,
            cwd: str | Path | None = None) -> Path:
    """The palace content root. Raises PalaceNotFound rather than guessing."""
    if explicit:
        return _checked(Path(explicit), "the --palace argument")

    env = os.environ.get(ENV_VAR)
    if env:
        return _checked(Path(env), f"${ENV_VAR}")

    cfg = Path(config_path) if config_path else DEFAULT_CONFIG
    if cfg.exists():
        try:
            home = json.loads(cfg.read_text(encoding="utf-8")).get("home")
        except (ValueError, OSError) as exc:
            raise PalaceNotFound(f"{cfg} is unreadable ({exc}). "
                                 f"Re-run `palace install --home <path>`.") from None
        if home:
            return _checked(Path(home), f"{cfg}")

    found = _walk_up(Path(cwd) if cwd else Path.cwd())
    if found:
        return found

    raise PalaceNotFound(
        "no palace found: no --palace argument, no $" + ENV_VAR + f", nothing in {cfg}, "
        f"and no '{MARKER}/' directory above " + str(Path(cwd) if cwd else Path.cwd()) +
        ". Run `palace install --home <path-to-your-hub>` once per machine.")


def validated_home(home: str | Path) -> Path:
    """The home, resolved and checked — or PalaceNotFound saying why not.

    Public because a rehearsal has to fail for the same reasons the real run
    would. A `--dry-run` that accepts a path the real command would reject is
    worse than no rehearsal at all.
    """
    return _checked(Path(home), "the --home argument")


def write_config(home: str | Path, config_path: str | Path | None = None) -> Path:
    """Record the palace home so later sessions find it without arguments."""
    p = validated_home(home)
    cfg = Path(config_path) if config_path else DEFAULT_CONFIG
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(json.dumps({"home": str(p)}, indent=2) + "\n", encoding="utf-8")
    return cfg


def to_lf(text: str) -> tuple[str, str]:
    """``(text with LF endings, the ending it actually used)``.

    Every parser in the palace works in LF and every renderer puts back what it
    found. Without this, a palace cloned on Windows with ``core.autocrlf=true``
    comes back with CRLF files whose frontmatter no longer matches — the room
    parses, loses ``updated``/``status``/``repo``, and nothing says why. Hand
    edits in an editor that writes CRLF do the same.
    """
    return (text.replace("\r\n", "\n"), "\r\n") if "\r\n" in text else (text, "\n")


def from_lf(text: str, newline: str) -> str:
    """Inverse of :func:`to_lf` — restores the file's own line ending."""
    return text.replace("\n", newline) if newline != "\n" else text


def slugify(name: str) -> str:
    """Room names are files, so they get one spelling and only one."""
    s = re.sub(r"\s+", "-", str(name).strip().lower())
    return re.sub(r"[^a-z0-9._-]", "", s)


@dataclass(frozen=True)
class Layout:
    """Every path the palace uses, derived from one root — and the dialect it
    speaks, read from that same root.

    Nothing outside this class may join palace paths by hand — that is how the
    mail engine ended up with two spellings of the same directory. The profile
    travels with the layout for the same reason: a module that reached for the
    vocabulary on its own would be free to reach for a different one.
    """
    home: Path
    profile: profile_mod.Profile | None = None

    def __post_init__(self):
        if self.profile is None:
            object.__setattr__(self, "profile",
                               profile_mod.for_palace(self.home / MARKER))

    @property
    def palace_dir(self) -> Path:
        return self.home / MARKER

    @property
    def rooms_dir(self) -> Path:
        return self.palace_dir / "rooms"

    @property
    def decisions(self) -> Path:
        return self.palace_dir / "decisions.md"

    @property
    def ignored(self) -> Path:
        return self.palace_dir / "ignored.txt"

    @property
    def index(self) -> Path:
        """OKF's reserved bundle index. Generated by `palace index`."""
        return self.palace_dir / "index.md"

    @property
    def journal_dir(self) -> Path:
        """Where the automatic record lives — beside the curated files, never
        mixed in with them."""
        return self.palace_dir / "journal"

    @property
    def inbox_dir(self) -> Path:
        """Proposals waiting to be judged. Nothing in here is true yet."""
        return self.palace_dir / "inbox"

    @property
    def profile_file(self) -> Path:
        return self.palace_dir / profile_mod.PROFILE_FILE

    @property
    def state(self) -> Path:
        return self.home / "STATE.md"

    def room(self, slug: str) -> Path:
        return self.rooms_dir / f"{slugify(slug)}.md"
