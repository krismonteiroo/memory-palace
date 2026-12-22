"""Installing the palace into a host — and getting back out cleanly.

This is the only code in the project that writes to files it does not own. A
room belongs to the palace; ``~/.claude/CLAUDE.md`` belongs to the person whose
every session loads it, and a mistake there does not break the palace, it
breaks their machine.

Three rules follow from that, and all three are tested:

**Uninstall restores byte for byte.** Not "near enough" — the same bytes,
trailing newlines included. Reversible is what makes a thing safe to try.

**A target owns a region, not a file.** Claude Code's CLAUDE.md gets exactly one
delimited block and nothing outside it is touched. The Antigravity plugin is a
whole directory of ours, so there uninstall is a delete.

**Registration merges.** An ``mcpServers`` map already holds servers someone
depends on; replacing it would unplug them without a word. A config file we
cannot parse is left alone and the install refuses, because overwriting
something unreadable is worse than doing nothing.

The anchor text itself lives in one template and is rendered for each host. It
names no vendor: it is read by whoever is running, and an anchor that said
"Claude" would be wrong half the time — and would quietly teach the other half
that it is not being addressed.

Stdlib only.
"""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import globalmd
from .anchor import Layout

ANCHOR_TEMPLATE = Path(__file__).resolve().parent / "anchors" / "ANCHOR.md.tmpl"

#: the name the plugin, the MCP server and the skill all share
PALACE = "memory-palace"
SKILLS_SRC = Path(__file__).resolve().parents[2] / "skills"


class TargetError(Exception):
    """Something about the host we will not guess our way past."""


@dataclass(frozen=True)
class Status:
    name: str
    present: bool          # the host itself is on this machine
    installed: bool
    where: str = ""


def home_str(lay: Layout) -> str:
    """The palace home as the anchor writes it.

    Forward slashes on every platform: the anchor is read by an agent that
    will paste the path into a command, and a Windows backslash is an escape
    character in half the places it would land.
    """
    return str(lay.home).replace(chr(92), "/")


def anchor_text(lay: Layout) -> str:
    """The one anchor, with this palace's paths in it."""
    return ANCHOR_TEMPLATE.read_text(encoding="utf-8").format(home=home_str(lay))


def mcp_entry(lay: Layout) -> dict:
    """How a host should launch this palace's MCP server."""
    import sys
    return {"command": sys.executable,
            "args": ["-m", "palacelib", "--palace", str(lay.home),
                     "serve", "--mcp"]}


def hook_command(lay: Layout, event: str, host: str) -> str:
    """The command a host runs on a lifecycle event.

    It names the palace explicitly rather than letting the hook resolve one:
    a hook fires in whatever folder the session happens to be in, and a
    resolver walking up from there could find a different palace than the one
    this install was for.
    """
    import sys
    return (f'"{sys.executable}" -m palacelib --palace "{lay.home}" '
            f'hook {event} --host {host}')


#: the two events the palace listens for, and what it calls them here
HOOK_EVENTS = (("SessionStart", "session-start"), ("Stop", "stop"))


def _skill_files() -> list[tuple[str, str]]:
    """(relative path, text) for every skill this repo ships."""
    out: list[tuple[str, str]] = []
    if not SKILLS_SRC.is_dir():
        return out
    for skill in sorted(p for p in SKILLS_SRC.iterdir() if p.is_dir()):
        for f in sorted(skill.rglob("*")):
            if f.is_file():
                rel = f"{skill.name}/{f.relative_to(skill).as_posix()}"
                out.append((rel, f.read_text(encoding="utf-8")))
    return out


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def _merge_json(path: Path, key: str, name: str, value: dict | None) -> str:
    """Put ``value`` under ``data[key][name]``, keeping everything else.

    ``value=None`` removes it. Raises rather than overwriting a file that does
    not parse: we cannot restore what we never understood.
    """
    data: dict = {}
    if path.exists() and path.read_text(encoding="utf-8").strip():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as e:
            raise TargetError(
                f"{path} is not readable JSON ({e}); refusing to overwrite it. "
                f"Fix or move the file and try again.") from None
        if not isinstance(data, dict):
            raise TargetError(f"{path} is JSON but not an object; left alone.")
    section = dict(data.get(key) or {})
    if value is None:
        section.pop(name, None)
    else:
        section[name] = value
    data[key] = section
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


class Target:
    """One host. Subclasses say where it lives and what it reads."""

    name = ""

    def host_dir(self) -> Path:
        raise NotImplementedError

    def detect(self) -> bool:
        return self.host_dir().is_dir()

    def plan(self, lay: Layout) -> list[tuple[Path, str]]:
        """Every (path, text) this install would write. Nothing is written."""
        raise NotImplementedError

    def install(self, lay: Layout, dry_run: bool = False) -> list[Path]:
        writes = self.plan(lay)
        if dry_run:
            return [p for p, _ in writes]
        for path, text in writes:
            _write(path, text)
        return [p for p, _ in writes]

    def uninstall(self, lay: Layout, dry_run: bool = False) -> list[Path]:
        raise NotImplementedError

    def status(self, lay: Layout) -> Status:
        raise NotImplementedError


class ClaudeCode(Target):
    """Owns one delimited block in CLAUDE.md, a skill folder, and one entry in
    the MCP registry. Everything else in those files is someone else's."""

    name = "claude"

    def host_dir(self) -> Path:
        return Path.home() / ".claude"

    def anchor_file(self) -> Path:
        return self.host_dir() / "CLAUDE.md"

    def skills_dir(self) -> Path:
        return self.host_dir() / "skills"

    def mcp_config_path(self) -> Path:
        # user scope lives beside the home directory, not inside it
        return Path.home() / ".claude.json"

    def settings_path(self) -> Path:
        return self.host_dir() / "settings.json"

    def _hooks_json(self, lay: Layout, install: bool) -> str:
        """Merge our handlers into the host's hooks map, or take them out.

        settings.json is where someone's own automation lives. Replacing the
        map would switch all of it off without a word, so every group that is
        not ours is copied through untouched.
        """
        path = self.settings_path()
        data: dict = {}
        if path.exists() and path.read_text(encoding="utf-8").strip():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as e:
                raise TargetError(
                    f"{path} is not readable JSON ({e}); refusing to overwrite "
                    f"it.") from None
        hooks_map = dict(data.get("hooks") or {})
        for event, verb in HOOK_EVENTS:
            ours = hook_command(lay, verb, self.name)
            groups = [g for g in (hooks_map.get(event) or [])
                      if not _is_ours(g)]
            if install:
                groups.append({"hooks": [{"type": "command", "command": ours}]})
            if groups:
                hooks_map[event] = groups
            else:
                hooks_map.pop(event, None)
        if hooks_map:
            data["hooks"] = hooks_map
        else:
            data.pop("hooks", None)
        return json.dumps(data, indent=2, ensure_ascii=False) + chr(10)

    def plan(self, lay: Layout) -> list[tuple[Path, str]]:
        md = self.anchor_file()
        current = md.read_text(encoding="utf-8") if md.exists() else ""
        writes = [(md, globalmd.install(current, anchor_text(lay)))]
        for rel, text in _skill_files():
            writes.append((self.skills_dir() / rel, text))
        writes.append((self.mcp_config_path(),
                       _merge_json(self.mcp_config_path(), "mcpServers",
                                   PALACE, mcp_entry(lay))))
        writes.append((self.settings_path(), self._hooks_json(lay, True)))
        return writes

    def uninstall(self, lay: Layout, dry_run: bool = False) -> list[Path]:
        touched: list[Path] = []
        md = self.anchor_file()
        if md.exists():
            restored = globalmd.remove(md.read_text(encoding="utf-8"))
            touched.append(md)
            if not dry_run:
                if restored.strip():
                    _write(md, restored)
                else:
                    md.unlink()           # we created it; take it away again
        for rel, _ in _skill_files():
            f = self.skills_dir() / rel
            if f.exists():
                touched.append(f)
                if not dry_run:
                    f.unlink()
                    _prune(f.parent, self.skills_dir())
        settings = self.settings_path()
        if settings.exists():
            text = self._hooks_json(lay, False)
            touched.append(settings)
            if not dry_run:
                if json.loads(text) == {}:
                    settings.unlink()
                else:
                    _write(settings, text)

        cfg = self.mcp_config_path()
        if cfg.exists():
            text = _merge_json(cfg, "mcpServers", PALACE, None)
            touched.append(cfg)
            if not dry_run:
                if json.loads(text) == {"mcpServers": {}}:
                    cfg.unlink()          # nothing of anyone else's in it
                else:
                    _write(cfg, text)
        return touched

    def status(self, lay: Layout) -> Status:
        md = self.anchor_file()
        installed = md.exists() and globalmd.has_block(
            md.read_text(encoding="utf-8"))
        return Status(self.name, self.detect(), installed, str(md))


class Antigravity(Target):
    """Owns one plugin directory, so uninstall is a delete.

    Verified against the host's own customization docs: a discovered plugin is
    enabled by default, `hooks.json` is read from the plugin root (a `hooks/`
    subdirectory is only staged for imported extensions), and a SKILL.md here
    is the same format Claude Code reads — so the skill is one file shipped to
    two places, not two files.
    """

    name = "antigravity"

    def host_dir(self) -> Path:
        return Path.home() / ".gemini" / "config"

    def plugin_dir(self) -> Path:
        return self.host_dir() / "plugins" / PALACE

    def plan(self, lay: Layout) -> list[tuple[Path, str]]:
        root = self.plugin_dir()
        manifest = {"name": PALACE,
                    "displayName": lay.profile.bundle.title,
                    "version": "0.2.0",
                    "description": "Curated, portable memory for this machine's "
                                   "projects."}
        writes = [
            (root / "plugin.json",
             json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"),
            (root / "rules" / "AGENTS.md", anchor_text(lay)),
            (root / "mcp_config.json",
             json.dumps({"mcpServers": {PALACE: mcp_entry(lay)}},
                        indent=2, ensure_ascii=False) + "\n"),
        ]
        hooks_json = {PALACE: {
            event: [{"type": "command",
                     "command": hook_command(lay, verb, self.name)}]
            for event, verb in HOOK_EVENTS}}
        # the plugin root, not a hooks/ subdirectory: runtime discovery only
        # stages that path for imported extensions, never for a native plugin
        writes.append((root / "hooks.json",
                       json.dumps(hooks_json, indent=2, ensure_ascii=False)
                       + chr(10)))
        for rel, text in _skill_files():
            writes.append((root / "skills" / rel, text))
        return writes

    def uninstall(self, lay: Layout, dry_run: bool = False) -> list[Path]:
        root = self.plugin_dir()
        if not root.exists():
            return []
        touched = [p for p in sorted(root.rglob("*")) if p.is_file()]
        if not dry_run:
            shutil.rmtree(root)
            _prune(root.parent, self.host_dir())
        return touched

    def status(self, lay: Layout) -> Status:
        root = self.plugin_dir()
        return Status(self.name, self.detect(),
                      (root / "plugin.json").exists(), str(root))


def _is_ours(group: dict) -> bool:
    """A hook group this install wrote. Matched on the module it runs, so a
    palace whose home has moved still recognises its own old entry."""
    for h in group.get("hooks") or []:
        if "palacelib" in str(h.get("command", "")):
            return True
    return False


def _prune(leaf: Path, stop: Path) -> None:
    """Remove directories we created and emptied, never one we did not."""
    cur = leaf
    while cur != stop and cur.is_dir() and not any(cur.iterdir()):
        cur.rmdir()
        cur = cur.parent


_REGISTRY = {t.name: t for t in (ClaudeCode(), Antigravity())}


def names() -> list[str]:
    return sorted(_REGISTRY)


def get(name: str) -> Target:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(f"no target {name!r}; known targets: "
                       f"{', '.join(names())}") from None


def all_targets() -> list[Target]:
    return [_REGISTRY[n] for n in names()]
